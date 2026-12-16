"""Manual Claude waiting, claim release, and same-revision continuation."""

from datetime import datetime, timezone
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from test_daily_runner import FakeApi, FakePipeline, runner
from test_production_hybrid_hook import EarlyBackend, POLICY, WORKER, indexed_upload, pipeline, preprocess_record
from test_subscription_exchange import NEGATIVE, request_at, response_to, review, write_response
from subscription_exchange import operator_wait_reason, prepare_exchange


SUBSCRIPTION = {'BIBI_HYBRID_MODE': 'claude-subscription', 'BIBI_HYBRID_EPOCH': 'subscription-fixture'}


class SubscriptionBackend(EarlyBackend):
    awaiting = True

    def _child(self, runtime, phase, *args):
        if phase != 'preprocess':
            return super()._child(runtime, phase, *args)
        self.phases.append(phase)
        if self.awaiting is not None:
            pipeline.write_json(runtime / pipeline.SUBSCRIPTION_PREPROCESS_STATE, {'waiting': self.awaiting})
        if self.awaiting is False:
            pipeline.write_json(runtime / pipeline.PRODUCTION_PREPROCESSED, self.preprocessed)


class SubscriptionPipelineTests(unittest.TestCase):
    def test_wait_stops_before_inference_and_resumes_with_received_evidence(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            root = Path(tmp)
            adapter = SubscriptionBackend(root / 'repo', root / 'cache', lambda *args: None)
            old, new = indexed_upload('old', 'Old'), indexed_upload('new', 'New')
            module = SimpleNamespace(policy_version=lambda: POLICY)
            with patch.dict(os.environ, SUBSCRIPTION), patch.dict(sys.modules, {'production_hybrid': module}):
                adapter.run([old], 0, root / 'published')
                prior = adapter.cache / 'runtime/6_analysis/results/daily/p/report.json'
                prior_bytes = prior.read_bytes()
                adapter.phases.clear()
                with self.assertRaises(pipeline.ClaudeEvidencePending):
                    adapter.run([old, new], 0, root / 'pending')
                self.assertEqual(adapter.phases, ['prepare', 'preprocess'])
                self.assertEqual(prior_bytes, prior.read_bytes())
                self.assertFalse((root / 'pending').exists())
                adapter.awaiting = False
                adapter.preprocessed = {'p': {'new': preprocess_record('New')}}
                adapter.run([old, new], 0, root / 'returned')
                self.assertEqual(adapter.plans[-1][1]['preprocessed'], adapter.preprocessed['p'])
            self.assertTrue((root / 'published/mdl.json').is_file())
            self.assertTrue((root / 'returned/mdl.json').is_file())

    def test_missing_subscription_confirmation_never_silently_runs_local(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            root = Path(tmp)
            adapter = SubscriptionBackend(root / 'repo', root / 'cache', lambda *args: None)
            old, new = indexed_upload('old', 'Old'), indexed_upload('new', 'New')
            with patch.dict(os.environ, SUBSCRIPTION):
                adapter.run([old], 0, root / 'baseline')
                adapter.awaiting = None
                adapter.phases.clear()
                with self.assertRaisesRegex(RuntimeError, 'did not confirm'):
                    adapter.run([old, new], 0, root / 'incomplete')
                self.assertEqual(adapter.phases, ['prepare', 'preprocess'])

    def test_subscription_process_has_no_api_key_and_ready_child_accepts_empty_evidence(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            root = Path(tmp)
            runtime = root / 'runtime'
            ready = {'p': {'new': pipeline.text_digest('eligible')}}
            pipeline.write_json(runtime / 'hybrid-ready.json', ready)
            builder = Mock(return_value=({}, False))
            adapter = pipeline.Pipeline(root / 'repo', root / 'cache', lambda *args: None)
            adapter.cache.mkdir()
            adapter.model_id = 'fixture'
            with patch.dict(os.environ, SUBSCRIPTION | {'ANTHROPIC_API_KEY': 'fixture',
                                                        'BIBI_SUBSCRIPTION_LOCAL_ONLY': '1'}), \
                    patch.object(pipeline.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as spawn:
                adapter._child(runtime, 'preprocess')
                self.assertNotIn('ANTHROPIC_API_KEY', spawn.call_args.kwargs['env'])
                self.assertEqual(spawn.call_args.kwargs['env']['BIBI_SUBSCRIPTION_LOCAL_ONLY'], '1')
                with patch.dict(sys.modules, {'production_hybrid': SimpleNamespace(build_subscription_preprocessed=builder)}):
                    pipeline._child_preprocess(runtime)
            builder.assert_called_once_with(runtime, runtime.parent / 'hybrid', ready)
            self.assertEqual(pipeline.read_json(runtime / pipeline.SUBSCRIPTION_PREPROCESS_STATE), {'waiting': False})
            self.assertEqual(pipeline.read_json(runtime / pipeline.PRODUCTION_PREPROCESSED), {})


class SubscriptionRunnerTests(unittest.TestCase):
    def test_returns_local_rejection_code_without_sending_details_to_worker_service(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            root = Path(tmp)
            exchange = root / 'local-claude'
            items = [review(1)]
            prepare_exchange(exchange, items)
            self.assertEqual(operator_wait_reason(exchange), 'missing_response')
            request = request_at(exchange)
            reply = response_to(request, [[NEGATIVE]])
            write_response(exchange, dict(reply, batch_id='private-unrelated-batch'))
            self.assertTrue(prepare_exchange(exchange, items)[1])
            self.assertEqual(operator_wait_reason(exchange), 'wrong_batch')
            (exchange / 'claude-output.json').write_text('private stray text', encoding='utf-8')
            self.assertTrue(prepare_exchange(exchange, items)[1])
            self.assertEqual(operator_wait_reason(exchange), 'invalid_response')
            api = FakeApi()
            worker = runner.Worker(api, root / 'repo', root / 'cache', pipeline_factory=FakePipeline)
            with patch.object(FakePipeline, 'run', side_effect=pipeline.ClaudeEvidencePending), \
                    patch.dict(os.environ, {'BIBI_SUBSCRIPTION_EXCHANGE_DIR': str(exchange)}):
                result = worker.run()
            self.assertEqual(result['reason'], 'invalid_response')
            self.assertNotIn('private', repr(result))
            self.assertEqual([p for action, p in api.calls if action == 'pause'],
                             [{'run_id': '11111111-1111-4111-8111-111111111111', 'revision': 7}])
            write_response(exchange, reply)
            self.assertFalse(prepare_exchange(exchange, items)[1])
            self.assertIsNone(operator_wait_reason(exchange))

    def test_wait_releases_claim_without_consuming_day_and_local_only_can_resume_same_revision(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            root = Path(tmp)
            api = FakeApi()
            guard = root / 'cache/daily-success.json'
            runner.atomic_json(guard, {'revision': 6, 'day': '2026-11-18'})
            previous = guard.read_bytes()
            worker = runner.Worker(api, root / 'repo', root / 'cache', pipeline_factory=FakePipeline,
                                   now=lambda: datetime(2026, 11, 18, 7, tzinfo=timezone.utc))
            with patch.object(FakePipeline, 'run', side_effect=pipeline.ClaudeEvidencePending('private content')):
                result = worker.run(force=True)
            self.assertEqual(result, {'status': 'waiting_for_claude', 'revision': 7, 'lease_released': True})
            self.assertEqual(guard.read_bytes(), previous)
            self.assertFalse(any(action in ('asset', 'publish') for action, _ in api.calls))
            self.assertEqual([p for a, p in api.calls if a == 'pause'],
                             [{'run_id': '11111111-1111-4111-8111-111111111111', 'revision': 7}])
            self.assertFalse(any(a == 'fail' for a, _ in api.calls))
            receipt = root / 'cache' / runner.CLAUDE_WAITING
            self.assertEqual(pipeline.read_json(receipt), {'revision': 7})
            with patch.dict(os.environ, {'BIBI_HYBRID_MODE': ''}):
                self.assertEqual(worker.run(), 'published')
            self.assertFalse(receipt.exists())
            self.assertEqual(pipeline.read_json(guard)['revision'], 7)

    def test_release_failure_still_reports_waiting_and_preserves_recovery_receipt(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            root = Path(tmp)
            api = FakeApi()
            original = api.post

            def post(action, payload):
                if action == 'pause':
                    raise runner.WorkerError('Temporary interruption')
                return original(action, payload)

            api.post = post
            worker = runner.Worker(api, root / 'repo', root / 'cache', pipeline_factory=FakePipeline)
            with patch.object(FakePipeline, 'run', side_effect=pipeline.ClaudeEvidencePending):
                self.assertEqual(worker.run(), {'status': 'waiting_for_claude', 'revision': 7, 'lease_released': False})
            self.assertEqual(pipeline.read_json(root / 'cache' / runner.CLAUDE_WAITING), {'revision': 7})
            self.assertFalse((root / 'cache/daily-success.json').exists())

    def test_old_server_releases_lease_through_legacy_route_only_when_pause_is_unavailable(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            root = Path(tmp)
            api = FakeApi()
            original = api.post

            def post(action, payload):
                if action == 'pause':
                    raise runner.WorkerActionUnavailable('Old worker route')
                return original(action, payload)

            api.post = post
            worker = runner.Worker(api, root / 'repo', root / 'cache', pipeline_factory=FakePipeline)
            with patch.object(FakePipeline, 'run', side_effect=pipeline.ClaudeEvidencePending):
                self.assertTrue(worker.run()['lease_released'])
            self.assertEqual([p['error'] for a, p in api.calls if a == 'fail'], ['Waiting for Claude evidence.'])
            self.assertFalse((root / 'cache/daily-success.json').exists())

    def test_unchanged_server_claim_clears_stale_waiting_receipt(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as tmp:
            root = Path(tmp)
            receipt = root / 'cache' / runner.CLAUDE_WAITING
            runner.atomic_json(receipt, {'revision': 7})
            api = SimpleNamespace(post=Mock(return_value={'idle': True, 'reason': 'unchanged'}))
            worker = runner.Worker(api, root / 'repo', root / 'cache', pipeline_factory=FakePipeline)
            self.assertEqual(worker.run(), 'idle')
            self.assertFalse(receipt.exists())

    def test_http_404_is_an_unsupported_action_for_pause_only(self):
        def missing(request, timeout):
            raise HTTPError(request.full_url, 404, 'missing', {}, None)

        api = runner.HttpApi('https://test.invalid', 'fixture', opener=missing, sleep=lambda _: None)
        with self.assertRaises(runner.WorkerActionUnavailable):
            api.post('pause', {})
        with self.assertRaisesRegex(runner.WorkerError, 'API rejected'):
            api.post('publish', {})


if __name__ == '__main__':
    unittest.main()
