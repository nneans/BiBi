"""One upload revision waits for each native Claude reply before publication."""

import json
import os
from pathlib import Path
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_daily_runner import FakeApi, FakePipeline, runner
from test_production_hybrid_hook import pipeline
from test_subscription_exchange import NEGATIVE, WORKER, request_at, response_to, review, write_response
from test_subscription_wait import POLICY, SUBSCRIPTION, SubscriptionBackend, indexed_upload, preprocess_record
import production_hybrid
from subscription_exchange import AutomaticClaude, prepare_exchange


class AutomaticClaudeTests(unittest.TestCase):
    def test_existing_automatic_configuration_enables_both_pipeline_phases(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            config = root / 'config.json'
            config.write_text(json.dumps(dict(api_url='https://fixture.invalid',
                                              repo_path=str(root/'repo'), cache_dir=str(root/'cache'))))
            pre = root / 'claude-exchange'
            flags = dict(BIBI_HYBRID_MODE='claude-subscription', BIBI_SUBSCRIPTION_EXCHANGE_DIR=str(pre))

            def check(*, force, automatic_claude):
                self.assertTrue(pipeline.subscription_hybrid_enabled())
                self.assertTrue(pipeline.subscription_post_enabled())
                self.assertEqual(automatic_claude.exchange, pre)
                self.assertEqual(automatic_claude.post_exchange, root / 'claude-post-review')
                self.assertEqual(automatic_claude.inbox, root / 'claude-inbox')
                self.assertEqual(os.environ['BIBI_SUBSCRIPTION_POST_EXCHANGE_DIR'], str(automatic_claude.post_exchange))
                return 'idle'

            with patch.dict(os.environ, flags, clear=True), patch.object(runner, 'HttpApi'), \
                    patch.object(sys, 'argv', ['runner.py','--config',str(config),'--automatic-claude']), \
                    patch.object(runner.Worker, 'run', side_effect=check) as run, patch('builtins.print'):
                self.assertEqual(runner.main(), 0)
                run.assert_called_once()

    def test_native_inbox_resumes_the_post_phase_and_rejects_a_replayed_pre_reply(self):
        from post_subscription_exchange import prepare_post_exchange
        from test_post_subscription_exchange import item as post_item, reply as post_reply

        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            pre, post = root / 'claude-exchange', root / 'claude-post-review'
            inbox = root / 'claude-inbox'
            api = FakeApi()
            now = datetime(2026, 11, 24, 7, tzinfo=timezone.utc)
            worker = runner.Worker(api, root / 'repo', root / 'cache', pipeline_factory=FakePipeline, now=lambda: now)
            receipt = worker.cache_dir / runner.CLAUDE_WAITING
            model = FakePipeline.run

            def analyze(instance, *args, **kwargs):
                _, waiting = prepare_exchange(pre, [review(1)], exhaustive=True)
                if waiting:
                    raise pipeline.ClaudeEvidencePending()
                if prepare_post_exchange(post, [post_item()]):
                    raise pipeline.ClaudePostEvidencePending()
                return model(instance, *args, **kwargs)

            def poll():
                # The scheduled task starts a fresh Python process for each check.
                return worker.run(automatic_claude=AutomaticClaude(pre, post))

            with patch.object(FakePipeline, 'run', analyze):
                self.assertEqual(poll()['status'], 'waiting_for_claude')
                first = request_at(inbox)
                self.assertEqual(first['schema'], 1)
                pre_answer = response_to(first, [[NEGATIVE]])
                write_response(inbox, pre_answer)
                self.assertEqual(poll()['status'], 'waiting_for_claude')
                second = request_at(inbox)
                self.assertEqual(second['schema'], 3)
                self.assertNotEqual(first['batch_id'], second['batch_id'])
                self.assertEqual(json.loads(receipt.read_text())['phase'], 'post')
                calls = len(api.calls)
                write_response(inbox, pre_answer)
                self.assertEqual(poll()['reason'], 'wrong_batch')
                self.assertEqual(request_at(inbox), second)
                self.assertEqual(len(api.calls), calls)
                self.assertFalse((post / 'claude-output.json').exists())
                self.assertFalse(any(action == 'publish' for action, _ in api.calls))
                write_response(inbox, post_reply(second))
                self.assertEqual(poll(), 'published')
                self.assertFalse(receipt.exists())
                self.assertFalse((inbox / 'claude-input.json').exists())
                self.assertEqual(sum(action == 'publish' for action, _ in api.calls), 1)

    def test_each_batch_is_validated_before_inference_and_idle_polls_stay_local(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            exchange = root / 'claude-exchange'
            inbox = root / 'claude-inbox'
            api = FakeApi()
            now = datetime(2026, 11, 24, 7, tzinfo=timezone.utc)
            worker = runner.Worker(api, root / 'repo', root / 'cache', pipeline_factory=FakePipeline, now=lambda: now)
            runner.atomic_json(worker.cache_dir / 'daily-success.json', {'revision': 6, 'day': '2026-11-24'})
            automatic = AutomaticClaude(exchange)
            items = [review(1), review(2), review(3)]
            model = FakePipeline.run

            def analyze(instance, *args, **kwargs):
                accepted, waiting = prepare_exchange(exchange, items, max_reviews=2, exhaustive=True)
                if waiting:
                    raise pipeline.ClaudeEvidencePending()
                self.assertEqual(len(accepted['private-product']), 3)
                return model(instance, *args, **kwargs)

            with patch.object(FakePipeline, 'run', analyze):
                self.assertEqual(worker.run(automatic_claude=automatic)['status'], 'waiting_for_claude')
                first = request_at(inbox)
                self.assertEqual(first, request_at(exchange))
                self.assertEqual(len(first['reviews']), 2)
                self.assertEqual(sorted(p.name for p in inbox.iterdir()), ['claude-input.json', 'claude-status.json'])
                self.assertNotIn('private-review', json.dumps(first))
                call_count = len(api.calls)
                self.assertEqual(worker.run(automatic_claude=automatic)['reason'], 'missing_response')
                reply = response_to(first, [[NEGATIVE], []])
                write_response(inbox, dict(reply, batch_id='stale'))
                self.assertEqual(worker.run(automatic_claude=automatic)['reason'], 'wrong_batch')
                write_response(inbox, dict(reply, reviews=reply['reviews'][:1]))
                self.assertEqual(worker.run(automatic_claude=automatic)['reason'], 'invalid_response')
                self.assertEqual(json.loads((inbox / 'claude-status.json').read_text()),
                                 {'batch_id': first['batch_id'], 'reason': 'invalid_response'})
                self.assertEqual(len(api.calls), call_count)

                write_response(inbox, reply)
                self.assertEqual(worker.run(automatic_claude=automatic)['status'], 'waiting_for_claude')
                second = request_at(inbox)
                self.assertNotEqual(first['batch_id'], second['batch_id'])
                self.assertEqual(len(second['reviews']), 1)
                self.assertFalse(any(action == 'publish' for action, _ in api.calls))
                write_response(inbox, response_to(second, [[]]))
                self.assertEqual(worker.run(automatic_claude=automatic), 'published')
                self.assertFalse((inbox / 'claude-input.json').exists())
                self.assertFalse((inbox / 'claude-status.json').exists())
                self.assertFalse((worker.cache_dir / runner.CLAUDE_WAITING).exists())
                self.assertEqual(sum(action == 'publish' for action, _ in api.calls), 1)

    def test_automatic_can_offer_reviews_skipped_by_a_previous_capped_packet(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            exchange = Path(directory)
            items = [review(1), review(2)]
            self.assertTrue(prepare_exchange(exchange, items, max_reviews=1)[1])
            first = request_at(exchange)
            write_response(exchange, response_to(first, [[]]))
            prepared, waiting = prepare_exchange(exchange, items, max_reviews=1, exhaustive=True)
            self.assertTrue(waiting)
            self.assertEqual(set(prepared['private-product']), {'private-review-1'})
            second = request_at(exchange)
            self.assertNotEqual(second['batch_id'], first['batch_id'])
            write_response(exchange, response_to(second, [[]]))
            prepared, waiting = prepare_exchange(exchange, items, max_reviews=1, exhaustive=True)
            self.assertFalse(waiting)
            self.assertEqual(set(prepared['private-product']), {'private-review-1', 'private-review-2'})

    def test_automatic_preflight_includes_high_ratings_and_masks_contacts(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            exchange = root / 'claude-exchange'
            plain = '고맙습니다.'
            contact = '010-1234-5678로 연락했어요.'
            values = [plain, contact, '양이 부족했어요. ' * 300]
            candidates = [(f'product-{i}', f'private-{i}', dict(analysis_text=text, rating=5, product_name='새우'))
                          for i, text in enumerate(values)]
            ready = {pid: {rid: production_hybrid.text_hash(row['analysis_text'])} for pid, rid, row in candidates}
            modules = {
                'bibi_reviews.units': SimpleNamespace(units=lambda _kiwi, text, _keep: [(0, len(text))]),
                'kiwipiepy': SimpleNamespace(Kiwi=lambda **kwargs: None),
            }
            with patch.dict(sys.modules, modules), \
                    patch.dict(os.environ, {'BIBI_SUBSCRIPTION_AUTOMATIC': '1',
                                            'BIBI_SUBSCRIPTION_EXCHANGE_DIR': str(exchange),
                                            'BIBI_SUBSCRIPTION_LOCAL_ONLY': '0'}), \
                    patch.object(production_hybrid, '_candidate_rows', return_value=candidates):
                self.assertEqual(production_hybrid.build_subscription_preprocessed(root, root / 'cache', ready),
                                 ({}, True))
            reviews = request_at(exchange)['reviews']
            self.assertEqual(len(reviews), 2)
            self.assertTrue(any(row['units'][0]['text'] == plain for row in reviews))
            self.assertNotIn('010-1234-5678', str(reviews))
            self.assertIn('[가림]', str(reviews))

    def test_periodic_server_check_clears_a_packet_completed_elsewhere(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            exchange = root / 'claude-exchange'
            automatic = AutomaticClaude(exchange)
            now = datetime(2026, 11, 24, 7, tzinfo=timezone.utc)
            api = FakeApi()
            worker = runner.Worker(api, root / 'repo', root / 'cache', pipeline_factory=FakePipeline, now=lambda: now)
            prepare_exchange(exchange, [review(1)], exhaustive=True)
            receipt = worker.cache_dir / runner.CLAUDE_WAITING
            runner.atomic_json(receipt, {'revision': 7, 'checked_at': now.timestamp()})
            self.assertEqual(worker.run(automatic_claude=automatic)['reason'], 'missing_response')
            now += timedelta(seconds=runner.CLAUDE_RECHECK_SECONDS)
            with patch.object(api, 'post', return_value={'idle': True, 'reason': 'unchanged'}) as claim:
                self.assertEqual(worker.run(automatic_claude=automatic), 'idle')
            claim.assert_called_once()
            self.assertFalse(receipt.exists())
            self.assertFalse((automatic.inbox / 'claude-input.json').exists())

    def test_model_failure_with_validated_evidence_cannot_publish_fallback(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            root = Path(directory)
            adapter = SubscriptionBackend(root / 'repo', root / 'cache', lambda *args: None)
            old, new = indexed_upload('old', 'Old'), indexed_upload('new', 'New')
            with patch.dict(os.environ, SUBSCRIPTION), \
                    patch.dict(sys.modules, {'production_hybrid': SimpleNamespace(policy_version=lambda: POLICY)}):
                adapter.run([old], 0, root / 'published')
                os.environ['BIBI_SUBSCRIPTION_AUTOMATIC'] = '1'
                adapter.awaiting = False
                adapter.preprocessed = {'p': {'new': preprocess_record('New')}}
                adapter.local_context_fault = True
                with self.assertRaisesRegex(RuntimeError, 'fake local context failure'):
                    adapter.run([old, new], 0, root / 'failed')
            self.assertTrue((root / 'published/mdl.json').is_file())
            self.assertFalse((root / 'failed/mdl.json').exists())
