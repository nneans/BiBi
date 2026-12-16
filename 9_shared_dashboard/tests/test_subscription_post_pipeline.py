"""Model-first subscription routing and cache behavior without external calls."""

import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from test_hybrid_worker_hook import indexed_upload
from test_production_hybrid_hook import EarlyBackend
from test_pipeline import WORKER, pipeline


POST = {'BIBI_HYBRID_MODE': 'claude-subscription-post', 'BIBI_HYBRID_EPOCH': 'post-fixture'}


class PostBackend(EarlyBackend):
    def __init__(self, repo, cache):
        super().__init__(repo, cache, lambda *args: None)
        self.waiting = False
        self.requested = []

    def _child(self, runtime, phase, *args):
        if phase != 'post-review':
            return super()._child(runtime, phase, *args)
        self.phases.append(phase)
        ready = pipeline.read_json(runtime / 'hybrid-ready.json')
        if ready:
            target = runtime / '6_analysis/results/daily/p'
            if not (target / 'units.jsonl').is_file():
                raise AssertionError('The real pipeline must finish product results before post-review')
            self.requested.append(ready)
        pipeline.write_json(runtime / pipeline.SUBSCRIPTION_POST_STATE, {'waiting': bool(ready) and self.waiting})


class PostSubscriptionTests(unittest.TestCase):
    def test_overlapping_local_labels_share_packet_unit_without_losing_any_negative_candidate(self):
        duplicate=dict(start=0,end=4,aspect_sentiments={'quality':'NEG'})
        remainder=dict(start=0,end=4,aspect_sentiments={'packaging':'NEG'})
        # supplied_units retains the last result row on an exact boundary.
        self.assertEqual(pipeline._post_model_units([remainder],[duplicate,remainder]),
                         [dict(id=1,aspects={'quality':'NEG','packaging':'NEG'})])

    def test_wait_is_after_inference_and_accepted_reply_reuses_product_cache(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            cache = root / 'pipeline'
            adapter = PostBackend(root / 'repo', cache)
            old = indexed_upload('historic', 'Earlier purchase')
            new = indexed_upload('new', 'New purchase after opt-in')
            with patch.dict(os.environ, POST | {'BIBI_SUBSCRIPTION_LOCAL_ONLY': ''}):
                adapter.run([old], 0, root / 'enrollment')
                adapter.analysis_calls = 0
                index = cache / 'runtime/input-index.json'
                prepare = adapter._child

                def new_revision(runtime, phase, *args):
                    prepare(runtime, phase, *args)
                    if phase == 'prepare':
                        data = pipeline.read_json(index)
                        data['products']['p']['fingerprint'] = 'changed-with-new-upload'
                        pipeline.write_json(index, data)

                with patch.object(adapter, '_child', side_effect=new_revision):
                    adapter.waiting = True
                    adapter.phases.clear()
                    with self.assertRaises(pipeline.ClaudeEvidencePending):
                        adapter.run([old, new], 0, root / 'pending')
                    self.assertEqual(adapter.requested, [{'p': {'new': pipeline.text_digest(new[1]['raw_txt'])}}])
                    self.assertLess(adapter.phases.index('analyze'), adapter.phases.index('post-review'))
                    self.assertNotIn('preprocess', adapter.phases)
                    self.assertNotIn('export', adapter.phases)
                    self.assertEqual(adapter.analysis_calls, 1)
                    self.assertFalse((root / 'pending').exists())
                    adapter.waiting = False
                    adapter.phases.clear()
                    adapter.run([old, new], 0, root / 'returned')
                    self.assertIn('post-review', adapter.phases)
                    self.assertNotIn('analyze', adapter.phases)
                    self.assertEqual(adapter.analysis_calls, 1)
                    self.assertEqual((root / 'enrollment/mdl.json').read_bytes(),
                                     (root / 'returned/mdl.json').read_bytes())

    def test_local_only_never_opens_or_consumes_new_post_batch(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            adapter = PostBackend(root / 'repo', root / 'pipeline')
            old = indexed_upload('old', 'Earlier purchase')
            new = indexed_upload('new', 'New purchase')
            with patch.dict(os.environ, POST | {'BIBI_SUBSCRIPTION_LOCAL_ONLY': ''}):
                adapter.run([old], 0, root / 'seeded')
            adapter.phases.clear()
            adapter.waiting = True
            with patch.dict(os.environ, POST | {'BIBI_SUBSCRIPTION_LOCAL_ONLY': '1'}):
                adapter.run([old, new], 0, root / 'local')
            self.assertFalse(adapter.requested)
            self.assertNotIn('post-review', adapter.phases)
            self.assertTrue((root / 'local/mdl.json').is_file())

    def test_post_scope_excludes_published_review_edits_and_raw_copies(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            cache = root / 'pipeline'
            adapter = PostBackend(root / 'repo', cache)
            old = indexed_upload('old', 'Earlier purchase')
            already = indexed_upload('already', 'Prior published text')
            edited = indexed_upload('already', 'Edited previous publication')
            copied = indexed_upload('copied', 'Prior published text')
            genuine = indexed_upload('fresh', 'Only new purchase')
            with patch.dict(os.environ, POST | {'BIBI_SUBSCRIPTION_LOCAL_ONLY': ''}):
                adapter.run([old], 0, root / 'seeded')
                pipeline.write_json(root / 'daily-success.json', {
                    'revision': 2, 'run_id': '12345678-1234-1234-1234-123456789abc',
                })
                pipeline.write_json(root / 'inputs/2.json', {'revision': 2, 'rows': [old, already]})
                adapter.run([old, edited, copied, genuine], 0, root / 'after')
            self.assertEqual(adapter.requested, [{'p': {'fresh': pipeline.text_digest(genuine[1]['raw_txt'])}}])

    def test_packet_construction_checks_checkpoint_hashes_and_masks_contact(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            runtime = Path(directory) / 'runtime'
            result = runtime / '6_analysis/results/daily/p'
            text = 'Delivery issue; phone 010-1234-5678'
            expected = {'p': {'new': pipeline.text_digest(text)}}
            live = dict(review_id='new', product_id='p', checkpoint_id='f' * 64, analysis_text=text,
                        start=0, end=len(text), unit=text, aspect_sentiments={'delivery': 'NEG'})
            audited = dict(live, end=8, unit=text[:8], aspect_sentiments={'quality': 'NEG'})
            older = dict(live, review_id='historic')
            pipeline.write_json(result / 'report.json', {'joint_model': {'checkpoint_id': 'f' * 64}})
            (result / 'units.jsonl').write_text('\n'.join(map(json.dumps, (live, audited, older))), encoding='utf-8')
            canonical = dict(review_text_raw=text, analysis_text=text, product_name='Title 010-4321-5432', rating=4)
            select = Mock(return_value=1)
            modules = {
                'bibi_reviews.units': SimpleNamespace(units=lambda *args: [(0, len(text))]),
                'kiwipiepy': SimpleNamespace(Kiwi=lambda **kwargs: object()),
                'production_hybrid': SimpleNamespace(_candidate_rows=lambda ready: [('p', 'new', canonical)]),
                'post_review_selection': SimpleNamespace(select_candidate=select),
            }
            with patch.dict(sys.modules, modules):
                items = pipeline._post_review_items(runtime, expected, 'f' * 64)
                self.assertEqual(len(items), 1)
                self.assertEqual(items[0]['rid'], 'new')
                self.assertEqual(items[0]['text_hash'], expected['p']['new'])
                self.assertEqual(items[0]['analysis_hash'], expected['p']['new'])
                self.assertEqual(items[0]['spans'], [[0, len(text)]])
                self.assertNotIn('010-1234-5678', json.dumps(items[0]['payload']))
                self.assertNotIn('010-4321-5432', json.dumps(items[0]['payload']))
                self.assertEqual(select.call_args.args[3], 4)
                self.assertEqual(select.call_args.args[2][0]['aspect_sentiments'], {'delivery': 'NEG'})
                self.assertEqual(items[0]['model_units'], [{'id': 1, 'aspects': {
                    'delivery': 'NEG', 'quality': 'NEG',
                }}])
                with self.assertRaisesRegex(ValueError, 'checkpoint'):
                    pipeline._post_review_items(runtime, expected, 'a' * 64)
                with self.assertRaisesRegex(ValueError, 'hash'):
                    pipeline._post_review_items(runtime, {'p': {'new': 'e' * 64}}, 'f' * 64)

    def test_post_child_receipt_contains_no_packet_or_review_text(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            runtime = root / 'runtime'
            eligible = {'p': {'review': 'd' * 64}}
            pipeline.write_json(runtime / 'hybrid-ready.json', eligible)
            prepare = Mock(return_value=True)
            module = SimpleNamespace(prepare_post_exchange=prepare)
            items = [{'private fixture': 'never save this in status'}]
            with patch.dict(sys.modules, {'post_subscription_exchange': module}), \
                    patch.dict(os.environ, POST | {'BIBI_SUBSCRIPTION_BATCH_SIZE': '5',
                                                   'BIBI_SUBSCRIPTION_EXCHANGE_DIR': '',
                                                   'BIBI_SUBSCRIPTION_LOCAL_ONLY': ''}), \
                    patch.object(pipeline, '_post_review_items', return_value=items) as producer:
                pipeline.child_main('post-review', runtime, root / 'source', 'checkpoint', [])
            producer.assert_called_once_with(runtime, eligible, 'checkpoint')
            prepare.assert_called_once_with(root / 'hybrid/subscription-post', items, max_reviews=5)
            self.assertEqual(pipeline.read_json(runtime / pipeline.SUBSCRIPTION_POST_STATE), {'waiting': True})


if __name__ == '__main__':
    unittest.main()
