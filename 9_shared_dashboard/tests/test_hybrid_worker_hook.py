"""Daily shadow adapter contracts with synthetic inputs and a fake vendor session."""

import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from test_pipeline import LocalBackend, WORKER, pipeline, upload


def indexed_upload(rid, raw='New explicit customer text', **fields):
    return [f'#{rid}', dict(upload()[1], review_id=rid, raw_txt=raw, **fields)]


class ShadowBackend(LocalBackend):
    fail_export = False
    hybrid_calls = 0

    def _child(self, runtime, phase, *args):
        super()._child(runtime, phase, *args)
        if phase == 'prepare' and (runtime / 'hybrid-candidates.json').exists():
            pipeline.write_json(runtime / 'hybrid-ready.json',
                                pipeline.read_json(runtime / 'hybrid-candidates.json'))
        if phase == 'hybrid':
            self.hybrid_calls += 1
            raise RuntimeError('Fake vendor error')


class HybridUploadScopeTests(unittest.TestCase):
    def test_first_opt_in_without_prior_snapshot_seeds_all_existing_uploads(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            cache = Path(directory) / 'pipeline'
            historic = indexed_upload('historic', 'A historical customer comment')
            self.assertEqual(pipeline._shadow_upload_candidates(cache, [historic],
                             pipeline.normalize_uploads([historic])), {})
            changed_historic = indexed_upload('historic', 'changed historical text')
            copied_historic = indexed_upload('copied', 'A historical customer comment')
            display_only = indexed_upload('legacy', None)
            del display_only[1]['raw_txt']
            fresh = indexed_upload('fresh')
            rows = [historic, changed_historic, copied_historic, display_only, fresh]
            actual = pipeline._shadow_upload_candidates(cache, rows, pipeline.normalize_uploads(rows))
            self.assertEqual(actual, {'p': {'fresh': pipeline.text_digest(fresh[1]['raw_txt'])}})
            self.assertNotIn('A historical customer comment', (cache / 'hybrid/upload-baseline.json').read_text())

    def test_first_opt_in_seeds_current_uploads_even_after_an_earlier_publication(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            old = indexed_upload('published', 'The previous revision comment')
            fresh = indexed_upload('fresh')
            pipeline.write_json(root / 'daily-success.json', {'revision': 2})
            pipeline.write_json(root / 'inputs/2.json', {'revision': 2, 'rows': [old]})
            pipeline.write_json(root / 'inputs/3.json', {'revision': 3, 'rows': [old, fresh]})
            current = [old, fresh]
            self.assertEqual(pipeline._shadow_upload_candidates(root / 'pipeline', current,
                             pipeline.normalize_uploads(current)), {})

    def test_new_enrollment_reseeds_existing_uploads_and_then_accepts_new_rows(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            cache = Path(directory) / 'pipeline'
            old = indexed_upload('old', 'Already present')
            first = indexed_upload('first', 'First after enrollment')
            second = indexed_upload('second', 'Second after next enrollment')

            def candidates(rows):
                return pipeline._shadow_upload_candidates(cache, rows, pipeline.normalize_uploads(rows))

            with patch.dict(os.environ, {'BIBI_HYBRID_EPOCH': 'epoch-one'}):
                self.assertEqual(candidates([old]), {})
                self.assertEqual(candidates([old, first]), {'p': {'first': pipeline.text_digest(first[1]['raw_txt'])}})
            with patch.dict(os.environ, {'BIBI_HYBRID_EPOCH': 'epoch-two'}):
                self.assertEqual(candidates([old, first]), {})
                self.assertEqual(candidates([old, first, second]),
                                 {'p': {'second': pipeline.text_digest(second[1]['raw_txt'])}})
            self.assertEqual(pipeline.read_json(cache / 'hybrid/upload-baseline.json')['epoch'], 'epoch-two')

    def test_canonical_scope_excludes_history_links_and_copies_and_checks_actual_hash(self):
        def review(rid, raw, related='', clean=None):
            return dict(review_id=rid, related_review_id=related, product_id='p', review_text_raw=raw,
                        analysis_text=raw if clean is None else clean)
        baseline = [review('old', 'Raw history ', 'older-linked', clean='history')]
        merged = [review('old', 'Updated overwrite'), review('older-linked', 'Changed historical follow-up'),
                  review('new-followup', 'A linked follow-up', 'old'), review('copied', 'Raw history '),
                  review('clean-copied', 'history\n', clean='history'), review('tampered', 'Changed after hashing'),
                  review('unlisted', 'Not listed'), review('new', 'Actually eligible')]
        candidates = {'p': {row['review_id']: pipeline.text_digest(row['review_text_raw'])
                            for row in merged if row['review_id'] != 'unlisted'}}
        candidates['p']['tampered'] = pipeline.text_digest('Originally approved')
        self.assertEqual(pipeline._filter_shadow_candidates(candidates, baseline, merged),
                         {'p': {'new': pipeline.text_digest('Actually eligible')}})


class HybridSnapshotTests(unittest.TestCase):
    def test_shadow_with_cached_product_preserves_snapshot_on_optional_failure(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            adapter = ShadowBackend(root / 'source', root / 'cache' / 'pipeline', lambda *args: None)
            old = indexed_upload('old', 'Already reviewed')
            new = indexed_upload('new')
            with patch.dict(os.environ, {'BIBI_HYBRID_MODE': 'off'}):
                before = adapter.run([old], 0, root / 'first')
            self.assertFalse((adapter.cache / 'hybrid').exists())
            self.assertEqual(adapter.hybrid_calls, 0)
            with patch.dict(os.environ, {'BIBI_HYBRID_MODE': 'claude-shadow'}):
                adapter.run([old], 0, root / 'seeded')
                self.assertEqual(adapter.hybrid_calls, 0)
                after = adapter.run([old, new], 0, root / 'second')
            self.assertEqual(before, after)
            self.assertEqual(adapter.analysis_calls, 1)
            self.assertEqual(adapter.hybrid_calls, 1)
            self.assertEqual(pipeline.read_json(adapter.cache / 'hybrid/last-run.json'),
                             {'status': 'unavailable', 'counters': {}})
            for asset in (root / 'first').rglob('*.json'):
                self.assertEqual(asset.read_bytes(), (root / 'second' / asset.relative_to(root / 'first')).read_bytes())

    def test_child_handles_one_model_with_per_product_whitelist_and_local_metric_counts(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            runtime = Path(directory) / 'runtime'
            hashes = {'p': {'new': pipeline.text_digest('Visible only to the local classifier')},
                      'q': {'other-new': pipeline.text_digest('Another new comment')}}
            pipeline.write_json(runtime / 'hybrid-ready.json', hashes)
            session = Mock()
            session.finish.return_value = {'requests': 1, 'cache_hits': 1, 'leak': 'never write text'}
            factory = Mock(return_value=session)
            model = SimpleNamespace(checkpoint_id='fixture')
            analyzer = SimpleNamespace(JointModel=SimpleNamespace(load=Mock(return_value=model)), JOINT_MODEL='model')
            modules = {'hybrid_preprocess': SimpleNamespace(from_environment=factory), 'torch': SimpleNamespace()}
            with patch.dict(sys.modules, modules), patch.object(pipeline, '_module', return_value=analyzer), \
                    patch.dict(os.environ, {'BIBI_HYBRID_MODE': 'claude-shadow', 'BIBI_DEVICE': 'cpu'}):
                pipeline._child_hybrid(runtime, 'fixture')
            expected_cache = runtime.parent / 'hybrid'
            factory.assert_called_once_with(expected_cache)
            analyzer.JointModel.load.assert_called_once_with('model', device='cpu')
            self.assertEqual(analyzer.RESULTS_ROOT, runtime / '6_analysis/results/daily')
            self.assertEqual([call.args for call in session.inspect_product.call_args_list],
                             [(analyzer, model, 'p', hashes['p']), (analyzer, model, 'q', hashes['q'])])
            self.assertEqual(pipeline.read_json(expected_cache / 'last-run.json'),
                             {'status': 'completed', 'counters': {'requests': 1, 'cache_hits': 1}})

    def test_vendor_key_and_timeout_are_only_passed_to_optional_phase(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            adapter = pipeline.Pipeline(root / 'repo', root / 'cache', lambda *args: None)
            adapter.cache.mkdir()
            adapter.model_id = 'fixture'
            with patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'fixture-secret'}), \
                    patch.object(pipeline.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as spawn:
                adapter._child(root / 'runtime', 'prepare')
                adapter._child(root / 'runtime', 'hybrid')
            standard, shadow = [call.kwargs for call in spawn.call_args_list]
            self.assertNotIn('ANTHROPIC_API_KEY', standard['env'])
            self.assertNotIn('timeout', standard)
            self.assertEqual(shadow['env']['ANTHROPIC_API_KEY'], 'fixture-secret')
            self.assertEqual(shadow['timeout'], pipeline.HYBRID_TIMEOUT_SECONDS)


if __name__ == '__main__':
    unittest.main()
