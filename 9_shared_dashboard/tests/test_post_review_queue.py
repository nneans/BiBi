import json
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_pipeline import export_snapshot, pipeline
from review_insights import add_review_insights
from post_review_queue import model_signature, save_review_report, product_queue


class ClaudePostQueueTests(unittest.TestCase):
    def setUp(self):
        self.product = 'p'
        self.source = {'review_id':'r','product_name':'테스트','review_text_raw':'걱정했어요. 포장이 찢어졌어요.'}
        self.text = self.source['review_text_raw']
        self.units = [dict(review_id='r',start=0,end=6,analysis_text=self.text,aspect_sentiments={'quality':'NEG'})]
        self.sha = pipeline.text_digest(self.text)
        self.item = dict(pid='p',rid='r',text_hash=self.sha,analysis_hash=self.sha,checkpoint_id='a'*64,
                         spans=[[0,6],[7,len(self.text)]],payload={'product':'테스트'},model_signature=model_signature(self.units))
        self.report = dict(schema=3,reviews=[dict(product_id='p',review_id='r',text_hash=self.sha,analysis_hash=self.sha,
                     checkpoint_id='a'*64,model_evidence=[dict(aspect='quality',unit=1)],
                     verdicts=[dict(aspect='quality',decision='rejected',cause='hypothetical_resolved',unit=1,context=[2])],
                     claude_evidence=[dict(aspect='packaging',unit=2,context=[])],different_evidence=[])])

    def test_persistent_current_suggestions_collect_evidence_without_changing_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'queue.json'
            for _ in range(2):
                save_review_report(path,self.report,[self.item])
            save_review_report(path,dict(schema=3,reviews=[]),[])
            records=json.loads(path.read_bytes())['products']['p']
            self.assertNotIn(self.text,path.read_text(encoding='utf-8'))
            out=product_queue(records,[self.source],self.units,{'r'},set(),'a'*64,lambda text:text)
            review, = out.values()
            self.assertEqual(review['model'], ['quality'])
            self.assertEqual(review['verdicts'][0]['context'],[self.text[7:]])
            self.assertEqual(review['findings'],[dict(aspect='packaging',quote=self.text[7:],context=[])])
            self.assertEqual(self.units[0]['aspect_sentiments'],{'quality':'NEG'})
            for sources,units,uploaded,approved,model in [
                ([dict(self.source,review_text_raw='different')],self.units,{'r'},set(),'a'*64),
                ([dict(self.source,product_name='다른 설명')],self.units,{'r'},set(),'a'*64),
                ([self.source],self.units,{'r'},{'r'},'a'*64),
                ([self.source],[],{'r'},set(),'a'*64),
                ([self.source],self.units,{'r'},set(),'b'*64),
                ([self.source],self.units,set(),set(),'a'*64),
            ]:
                self.assertFalse(product_queue(records,sources,units,uploaded,approved,model,lambda text:text))
            self.report['reviews'][0].update(claude_evidence=[dict(aspect='quality',unit=1,context=[])],
                verdicts=[dict(aspect='quality',decision='supported',cause='current_issue',unit=1,context=[])])
            save_review_report(path,self.report,[self.item])
            self.assertFalse(json.loads(path.read_bytes())['products'])

    def test_uncertain_and_full_rejection_survive_without_replacement_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'queue.json'
            for state,cause in [('rejected','neutral_positive'),('uncertain','ambiguous')]:
                self.report['reviews'][0].update(claude_evidence=[],
                    verdicts=[dict(aspect='quality',decision=state,cause=cause,unit=1,context=[])])
                save_review_report(path,self.report,[self.item])
                result=product_queue(json.loads(path.read_bytes())['products']['p'],[self.source],
                                     self.units,{'r'},set(),'a'*64,lambda text:text)
                self.assertEqual(result['r']['verdicts'][0]['decision'],state)
                self.assertFalse(result['r']['findings'])

    @unittest.skipUnless(importlib.util.find_spec('pandas') and importlib.util.find_spec('pyarrow'),
                         'The analysis PC requires pandas and PyArrow for Parquet exports.')
    def test_dual_automatic_reply_to_snapshot_then_confirmed_review_disappears(self):
        import pandas as pd

        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            pre,post,runtime=root/'pre',root/'post',root/'runtime'
            pipeline.write_json(runtime/'post-review-ready.json', {'p':{'r':self.sha}})
            env=dict(BIBI_HYBRID_MODE='claude-subscription',BIBI_SUBSCRIPTION_AUTOMATIC='1',
                     BIBI_SUBSCRIPTION_EXCHANGE_DIR=str(pre),BIBI_SUBSCRIPTION_POST_EXCHANGE_DIR=str(post))
            item=dict(self.item, model_units=[{'id':1,'aspects':{'quality':'NEG'}},{'id':2,'aspects':{}}],
                      payload={'product':'테스트','units':[{'id':1,'text':self.text[:6]},{'id':2,'text':self.text[7:]}]})
            with patch.dict(os.environ,env,clear=True), patch.object(pipeline,'_post_review_items',return_value=[item]):
                pipeline._child_post_review(runtime,'a'*64)
                self.assertTrue(pipeline.read_json(runtime/pipeline.SUBSCRIPTION_POST_STATE)['waiting'])
                self.assertFalse(pre.exists())
                packet=pipeline.read_json(post/'claude-input.json')
                answer=dict(alias=packet['reviews'][0]['alias'],
                    events=[dict(unit=2,context=[],aspect='packaging',scope='own',polarity='negative')],
                    verdicts=[dict(aspect='quality',decision='rejected',cause='hypothetical_resolved',unit=1,context=[2])])
                pipeline.write_json(post/'claude-output.json',dict(schema=3,batch_id=packet['batch_id'],reviews=[answer]))
                pipeline._child_post_review(runtime,'a'*64)
                self.assertFalse(pipeline.read_json(runtime/pipeline.SUBSCRIPTION_POST_STATE)['waiting'])
            pipeline.write_json(runtime/'input-index.json',{'products':{'p':{}}})
            pipeline.write_json(runtime/'uploads.json',[self.source])
            pipeline.write_json(runtime/'provenance.json',{})
            parquet=runtime/pipeline.CANONICAL
            parquet.parent.mkdir(parents=True)
            row=dict(self.source,product_id='p',product_name='테스트',rating=5,created_at='2026-11-24')
            pd.DataFrame([row]).to_parquet(parquet,index=False)
            folder=root/'result/p'
            pipeline.write_json(folder/'report.json',dict(product_id='p',product_name='테스트',buckets={},aspects=[],voices=1,reviews=1))
            pipeline.write_json(folder/'graph.json',dict(nodes=[],links=[],clusters=[],quotes=[],complaint_reviews=0))
            pipeline.write_json(folder/'keywords.json',{})
            (folder/'units.jsonl').write_text(json.dumps(dict(self.units[0],product_id='p',unit=self.text[:6]))+'\n',encoding='utf-8')
            api=SimpleNamespace(catalogue=lambda:{'p':{}}, STAFF_DEFINITIONS={}, MIN_RANKED_OPINIONS=100,
                aspect_profile=lambda:dict(aspects=[dict(code='quality',name='제품 상태'),dict(code='packaging',name='포장')]),
                summary=lambda report:{}, insights=lambda:dict(data_until='2026-11-24',recent_months=[],
                rising_products=[],highest=[],rising_groups=[],rising_aspects=[]))
            mods={'api':api,'bibi_reviews.results':SimpleNamespace(current_results=lambda:{'p':folder}),
                  'bibi_reviews.text_clean':SimpleNamespace(clean_review=lambda text:text)}
            out=root/'out'
            with patch.dict(sys.modules,mods),patch.object(export_snapshot,'_model_product',return_value={}):
                export_snapshot.export_runtime(runtime,out,'a'*64)
                add_review_insights(out,[('#r',dict(upload_id='10000000-1000-1000-1000-100000000000',
                    upload_at='2026-11-24T00:00:00+09:00'))],[row],folder.parent)
                self.assertTrue(export_snapshot.validate_snapshot(out,{'p'}))
                model=pipeline.read_json(out/'mdl.json')
                self.assertEqual(model['operations']['post_review']['items'],[dict(product_id='p',review_id='r',
                    shard=0,text_hash=self.sha)])
                detail=pipeline.read_json(out/'fl/s00.json')['p']['post_review']['r']
                self.assertEqual(detail['findings'][0]['quote'],self.text[7:])
                self.assertEqual(detail['model_evidence'][0]['quote'],self.text[:6])
                self.assertEqual(model['high_rating_complaints']['products']['p'][0][3],['quality'])
                pipeline.write_json(runtime/'reviewer-requests.json',[{'review_id':'r'}])
                export_snapshot.export_runtime(runtime,out,'a'*64)
                self.assertTrue(export_snapshot.validate_snapshot(out,{'p'}))
                self.assertNotIn('post_review',pipeline.read_json(out/'fl/s00.json')['p'])


if __name__=='__main__':
    unittest.main()
