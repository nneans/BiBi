import hashlib
from importlib import import_module
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'analysis-worker'))
sys.path.insert(0, str(ROOT / 'scripts'))
from high_rating_complaints import index_product, product_complaints

builder = import_module('build-high-rating-complaints')


def original(rid, rating, text='  합성 원문\n그대로  ', pid='p'):
    return dict(product_id=pid, review_id=rid, rating=rating, created_at='2026-01-01T19:00:00+00:00', review_text_raw=text)


def unit(rid, decisions, text='합성 문장', pid='p', **extra):
    return dict(product_id=pid, review_id=rid, unit=text, aspect_sentiments=decisions, **extra)


class HighRatingEvidence(unittest.TestCase):
    def test_source_identity_mixed_ratings_and_distinct_reasons(self):
        source = [original('one',4),original('followup',5),original('low',3),original('positive',5)]
        units = [unit('one',{'delivery':'NEG','overall_satisfaction':'NEG'},voice='same'),
                 unit('one',{'delivery':'NEG'},voice='same'),
                 unit('one',{'quality':'NEG'},text='다른 문장',voice='same'),
                 unit('followup',{'overall_satisfaction':'NEG'},voice='same'),
                 unit('low',{'quality':'NEG'}), unit('positive',{'quality':'POS','delivery':'REVIEW'})]
        rows = product_complaints('p',source,units,{'quality','overall_satisfaction','delivery'})
        found = {v['id']:v for v in rows}
        self.assertEqual(set(found),{'one','followup'})
        self.assertEqual(found['one']['reasons'],{'delivery':['합성 문장'],'quality':['다른 문장']})
        self.assertEqual(found['followup']['reasons'],{'overall_satisfaction':['합성 문장']})
        self.assertEqual(found['one']['text'],source[0]['review_text_raw'])
        self.assertEqual(found['one']['date'],'2026-01-02')
        index=index_product(rows,{'followup'})
        self.assertEqual(index,[['one','2026-01-02',4,['delivery','quality'],[],False],
                                ['followup','2026-01-02',5,['overall_satisfaction'],[],True]])

    def test_verified_subtypes_preserve_single_parent_and_do_not_invent_evidence(self):
        rows=product_complaints('p',[original('x',5)],[
            unit('x',{'quantity':'NEG'},'근거1',quantity_subreasons=['size','weight']),
            unit('x',{'quantity':'NEG'},'근거2',quantity_subreasons=['weight']),
        ],{'quantity'})
        self.assertEqual(rows[0]['reasons'],{'quantity':['근거1','근거2']})
        self.assertEqual(rows[0]['subreasons'],{'size':['근거1'],'weight':['근거1','근거2']})

    def test_invalid_provenance_fails_closed(self):
        for source,units in [([original('a',4)],[unit('b',{'quality':'NEG'})]),
                             ([original('a',4),original('a',5)],[]),
                             ([original('a',4)],[unit('a',{'quality':'NEG'},pid='other')]),
                             ([original('a',4,text='')],[unit('a',{'quality':'NEG'})]),
                             ([original('a',4)],[unit('a',{'new_code':'NEG'})])]:
            with self.subTest(source_count=len(source)), self.assertRaises(ValueError):
                product_complaints('p',source,units,{'quality'})

    def test_final_policy_overlay_expiry_does_not_inherit_original_negative(self):
        row=unit('a',{'quality':'NEG'},unit_id='unit')
        overlay=dict(row,model_aspect_sentiments={'quality':'NEG'},aspect_sentiments={'quality':'NEUTRAL'},opinions=[])
        content=(json.dumps(row)+'\n').encode()
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'units.jsonl'
            path.write_bytes(content)
            corrected=list(builder.final_units(path,hashlib.sha256(content).hexdigest(),'p',{'unit':overlay},
                                                {'units':1},builder.Counter()))
            self.assertEqual(product_complaints('p',[original('a',4)],corrected,{'quality'}),[])

    def test_upload_only_product_survives_merge_without_changing_existing_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            assets=Path(tmp); (assets/'fl').mkdir()
            source,uploaded=assets/'base.json',assets/'upload.json'
            pid, known = next(iter(builder.read_json(ROOT/'analysis-worker/catalogue.json')['products'].items()))
            builder.write_json(assets/'mdl.json',{'p':{pid:{}},'model_id':'kept'})
            builder.write_json(assets/'asp.json',{'p':{pid:{'full':known['name'],'c':None}},'shard':{pid:0}})
            builder.write_json(assets/'fl/s00.json',{pid:{'u':['intact']}})
            base=product_complaints(pid,[original('1',4,pid=pid)],[unit('1',{'taste':'NEG'},pid=pid)],{'taste'})
            extra=product_complaints('q',[original('2',5,pid='q')],[unit('2',{'quality':'NEG'},pid='q')],{'quality'})
            builder.write_json(source,dict(analyzed=5,rows=base))
            builder.write_json(uploaded,dict(analyzed=2,rows=extra,products={'q':['새 상품 새우','새우']}))
            builder.assemble(assets,source,uploaded,12)
            report=builder.read_json(assets/'mdl.json')
            meta=report['high_rating_complaints']
            flow=builder.read_json(assets/'fl/s00.json')
            self.assertEqual(meta['analyzed'],7)
            self.assertEqual(meta['uploadRevision'],12)
            self.assertEqual(meta['catalogue'][pid],[known['name'],known['cat'],0])
            self.assertEqual(meta['catalogue']['q'],['새 상품 새우','새우',0])
            self.assertTrue(meta['products']['q'][0][-1])
            self.assertTrue('q' not in report['p'])
            self.assertEqual(flow['q']['high_rating_complaints'],extra)
            self.assertEqual(flow[pid]['u'],['intact'])


if __name__=='__main__':
    unittest.main()
