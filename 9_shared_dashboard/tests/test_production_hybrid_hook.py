"""Production early-context plumbing with synthetic reviews and no network."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from test_hybrid_worker_hook import indexed_upload
from test_pipeline import LocalBackend, WORKER, pipeline


PRODUCTION = {'BIBI_HYBRID_MODE': 'claude-production', 'BIBI_HYBRID_EPOCH': 'fixture'}
BASE = 'stable-content-and-links'
POLICY = 'fixture-policy-v1'


def preprocess_record(raw):
    digest = pipeline.text_digest(raw)
    return dict(text_hash=digest, analysis_hash=digest, spans=[[0, len(raw)]],
                events=[{'unit': 1, 'context': [], 'scope': 'own', 'polarity': 'negative'}],
                provider_model='fixture-model')


class EarlyBackend(LocalBackend):
    fail_export = False

    def __init__(self, repo_path, cache_dir, progress):
        super().__init__(repo_path, cache_dir, progress)
        self.phases = []
        self.plans = []
        self.preprocessed = {}
        self.corrections = {}
        self.provider_fault = False
        self.local_context_fault = False

    def _child(self, runtime, phase, *args):
        self.phases.append(phase)
        if phase == 'prepare':
            super()._child(runtime, phase, *args)
            candidates = runtime / 'hybrid-candidates.json'
            if candidates.exists():
                pipeline.write_json(runtime / 'hybrid-ready.json', pipeline.read_json(candidates))
            if self.corrections:
                pipeline.write_json(runtime / pipeline.PRODUCTION_CORRECTIONS, self.corrections)
            return
        if phase == 'preprocess':
            if self.provider_fault:
                raise subprocess.TimeoutExpired('provider phase', 1)
            pipeline.write_json(runtime / pipeline.PRODUCTION_PREPROCESSED, self.preprocessed)
            return
        if phase == 'analyze':
            pid = args[0]
            info = pipeline.read_json(runtime / 'input-index.json')['products'][pid]
            plan = None
            if info.get('analysis_policy'):
                self.assert_changed(info)
                plan = pipeline.read_json(runtime / pipeline.PRODUCT_ANALYSIS_PLAN)['plan']
            self.plans.append((info['fingerprint'], plan))
            if self.local_context_fault and plan and plan['preprocessed']:
                partial = runtime / '6_analysis/results/daily' / pid / 'part.json'
                pipeline.write_json(partial, {'partial': True})
                raise RuntimeError('fake local context failure')
        return super()._child(runtime, phase, *args)

    @staticmethod
    def assert_changed(info):
        if info['unchanged'] or info['base_fingerprint'] != BASE:
            raise AssertionError('Situated analysis should bypass the upstream unchanged shortcut')


class ProductionWorkerTests(unittest.TestCase):
    def test_early_preprocess_before_analysis_and_before_reusing_enhanced_cache(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            adapter = EarlyBackend(root / 'repo', root / 'cache', lambda *args: None)
            old, new = indexed_upload('old', 'Already present'), indexed_upload('new')
            adapter.preprocessed = {'p': {'new': preprocess_record(new[1]['raw_txt'])}}
            module = SimpleNamespace(policy_version=lambda: POLICY)
            with patch.dict(sys.modules, {'production_hybrid': module}), patch.dict(os.environ, PRODUCTION):
                adapter.run([old], 0, root / 'enrollment')
                self.assertEqual(adapter.plans, [(BASE, None)])
                self.assertNotIn('preprocess', adapter.phases)
                adapter.phases.clear()
                adapter.run([old, new], 0, root / 'first')
                self.assertLess(adapter.phases.index('preprocess'), adapter.phases.index('analyze'))
                effective, plan = adapter.plans[-1]
                self.assertNotEqual(effective, BASE)
                self.assertEqual(plan['preprocessed'], adapter.preprocessed['p'])
                self.assertEqual(pipeline.read_json(adapter.cache / 'runtime/provenance.json')['p']['input_sha256'], effective)
                adapter.phases.clear()
                adapter.run([old, new], 0, root / 'retry')
                self.assertIn('preprocess', adapter.phases)
                self.assertNotIn('analyze', adapter.phases)
                self.assertEqual(len(adapter.plans), 2)

    def test_provider_failure_keeps_audited_corrections_and_normal_snapshot(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            adapter = EarlyBackend(root / 'repo', root / 'cache', lambda *args: None)
            old, new = indexed_upload('old', 'Site archive'), indexed_upload('new')
            module = SimpleNamespace(policy_version=lambda: POLICY)
            with patch.dict(sys.modules, {'production_hybrid': module}), patch.dict(os.environ, PRODUCTION):
                adapter.run([old], 0, root / 'enroll')
                adapter.corrections = {'p': {'approved': {'analysis_hash': 'a' * 64, 'evidence': []}}}
                adapter.provider_fault = True
                meta = adapter.run([old, new], 0, root / 'after')
            self.assertEqual(meta['products'], 1)
            self.assertEqual(adapter.plans[-1][1], {'policy': POLICY, 'preprocessed': {},
                                                    'corrections': adapter.corrections['p']})
            self.assertEqual((root / 'enroll/mdl.json').read_bytes(), (root / 'after/mdl.json').read_bytes())

    def test_faulty_context_never_caches_partial_output_as_hybrid(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            adapter = EarlyBackend(root / 'repo', root / 'cache', lambda *args: None)
            old, new = indexed_upload('old', 'Site archive'), indexed_upload('new')
            module = SimpleNamespace(policy_version=lambda: POLICY)
            with patch.dict(sys.modules, {'production_hybrid': module}), patch.dict(os.environ, PRODUCTION):
                adapter.run([old], 0, root / 'enroll')
                adapter.corrections = {'p': {'approved': {'analysis_hash': 'a' * 64, 'evidence': []}}}
                adapter.preprocessed = {'p': {'new': preprocess_record(new[1]['raw_txt'])}}
                adapter.local_context_fault = True
                adapter.run([old, new], 0, root / 'fallback')
            failed_key, attempted = adapter.plans[-2]
            applied_key, applied = adapter.plans[-1]
            self.assertIn('new', attempted['preprocessed'])
            self.assertEqual(applied['preprocessed'], {})
            self.assertEqual(applied['corrections'], adapter.corrections['p'])
            product_cache = pipeline.ProductCache(adapter.cache / 'products')
            self.assertIsNone(product_cache.get('p', failed_key))
            self.assertIsNotNone(product_cache.get('p', applied_key))
            self.assertFalse((adapter.cache / 'runtime/6_analysis/results/daily/p/part.json').exists())

    def test_only_exact_current_rows_match_published_corrections(self):
        def key(pid, rid, text):
            return pipeline.text_digest(json.dumps([pid, rid, text], ensure_ascii=False))

        approved = {'analysis_hash': pipeline.text_digest('current'), 'evidence': []}
        corrections = {key('p', 'good', 'current'): approved,
                       key('p', 'changed', 'before'): approved,
                       key('p', 'different-hash', 'current'): {'analysis_hash': 'a' * 64, 'evidence': []}}
        rows = {'p': [{'review_id': rid, 'analysis_text': 'current'}
                      for rid in ('good', 'changed', 'different-hash')], 'q': [{'review_id': 'good', 'analysis_text': 'current'}]}
        self.assertEqual(pipeline._matching_corrections(rows, lambda pid: corrections if pid == 'p' else {}, key),
                         {'p': {key('p', 'good', 'current'): approved}})

    def test_preprocess_child_writes_only_exact_hash_whitelisted_events(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            runtime = Path(directory) / 'runtime'
            good = preprocess_record('exactly approved')
            stale = preprocess_record('old content')
            hashes = {'p': {'allowed': good['text_hash'], 'changed': pipeline.text_digest('new content')}}
            pipeline.write_json(runtime / 'hybrid-ready.json', hashes)
            build = Mock(return_value={'p': {'allowed': dict(good, unexpected='discard'), 'changed': stale,
                                           'outside': good}, 'q': {'ineligible': good}})
            module = SimpleNamespace(build_preprocessed=build)
            with patch.dict(os.environ, PRODUCTION), patch.dict(sys.modules, {'production_hybrid': module}):
                pipeline._child_preprocess(runtime)
            build.assert_called_once_with(runtime, runtime.parent / 'hybrid', hashes)
            self.assertEqual(pipeline.read_json(runtime / pipeline.PRODUCTION_PREPROCESSED), {'p': {'allowed': good}})

    def test_analyze_child_installs_bound_policy_before_local_model_analysis(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            runtime = Path(directory)
            plan = {'policy': POLICY, 'preprocessed': {'new': preprocess_record('new text')}, 'corrections': {}}
            info = {'unchanged': False, 'analysis_policy': POLICY, 'base_fingerprint': BASE,
                    'fingerprint': pipeline._analysis_fingerprint(BASE, plan)}
            pipeline.write_json(runtime / 'input-index.json', {'products': {'p': info}})
            pipeline.write_json(runtime / pipeline.PRODUCT_ANALYSIS_PLAN, {'product_id': 'p', 'plan': plan})
            order = []
            model = SimpleNamespace(checkpoint_id='fixture')
            analyzer = SimpleNamespace(JointModel=SimpleNamespace(load=lambda *args, **kwargs: model), JOINT_MODEL='fixture',
                                       SentenceTransformer=lambda *args, **kwargs: 'embedding', KURE_V1='fixture-kure',
                                       main=lambda *args: order.append('main'))
            module = SimpleNamespace(policy_version=lambda: POLICY,
                                     install_annotation_hook=lambda *args: order.append('hook'))
            arrow = ModuleType('pyarrow')
            arrow.parquet = SimpleNamespace(read_table=lambda *args, **kwargs: SimpleNamespace(to_pylist=list))
            bibi = ModuleType('bibi_reviews')
            bibi.paths = SimpleNamespace(ANALYSIS_TEXT='fixture')
            modules = {'pyarrow': arrow, 'pyarrow.parquet': arrow.parquet, 'bibi_reviews': bibi,
                       'bibi_reviews.paths': bibi.paths, 'production_hybrid': module, 'torch': SimpleNamespace()}
            with patch.dict(sys.modules, modules), patch.dict(os.environ, {'BIBI_DEVICE': 'cpu'}), \
                    patch.object(pipeline, '_module', return_value=analyzer), patch.object(pipeline, '_validate_result'):
                pipeline._child_analyze(runtime, runtime, 'fixture', 'p')
            self.assertEqual(order, ['hook', 'main'])


if __name__ == '__main__':
    unittest.main()
