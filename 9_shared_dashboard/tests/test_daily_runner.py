"""Protocol tests run without downloading models or accessing the live site."""
import base64
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from unittest.mock import patch

RUNNER = Path(__file__).resolve().parents[1] / 'analysis-worker' / 'runner.py'
spec = importlib.util.spec_from_file_location('daily_runner', RUNNER)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class FakeApi:
    def __init__(self):
        self.calls = []
        self.bad_revision = False
        self.lost = False

    def post(self, action, payload):
        self.calls.append((action, payload))
        if action == 'claim':
            return dict(run_id='11111111-1111-4111-8111-111111111111', revision=7,
                        base_end=10, review_count=2)
        if action == 'rows':
            cursor = payload['cursor']
            return dict(revision=8 if self.bad_revision else 7,
                        rows=[['u1', {'text': 'private review'}]] if cursor == '' else [['u2', {'text': 'second'}]],
                        files=[], next_cursor='a' * 64 if cursor == '' else None)
        if action == 'heartbeat' and self.lost:
            raise runner.LeaseLost('lease lost')
        if action == 'publish':
            return {'published': True, 'live_run': payload['run_id']}
        return {'ok': True}


class FakePipeline:
    fail = False
    caches = []

    def __init__(self, repo_path, cache_dir, progress):
        self.cache_dir = cache_dir
        self.progress = progress
        self.caches.append(cache_dir)

    def run(self, rows, base_end, output_dir):
        assert len(rows) == 2 and base_end == 10
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        checkpoint = self.cache_dir / 'product-checkpoint.json'
        checkpoint.write_text('{"complete":true}', encoding='utf-8')
        self.progress('analyse', 1, 2, 'private review must not appear in logs')
        if self.fail:
            raise ValueError('private review must not appear in logs')
        assert not list(output_dir.iterdir()), 'every retry needs an empty output directory'
        for name in ['mdl.json', 'asp.json', 'm/s00.json', 'mk/s00.json', 'fl/s00.json']:
            path = output_dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('{"ok":true}', encoding='utf-8')
        return dict(until=12, checkpoint_id='fixture', source_commit=runner.SOURCE_COMMIT, products=1)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        scratch = RUNNER.parents[2] / 'runner-test-scratch'
        scratch.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.api = FakeApi()
        FakePipeline.fail = False
        FakePipeline.caches = []

    def work(self, when=None, force=False):
        return runner.Worker(self.api, self.root / 'repo', self.root / 'cache',
                             pipeline_factory=FakePipeline,
                             now=lambda: when or datetime(2026, 11, 18, 16, tzinfo=timezone.utc)).run(force=force)

    def test_success_is_once_per_seoul_day_and_force_overrides(self):
        self.assertEqual(self.work(), 'published')
        self.assertEqual(self.work(), 'already_done')
        self.assertEqual(sum(a == 'publish' for a, _ in self.api.calls), 1)
        self.assertEqual(self.work(force=True), 'published')
        self.assertEqual(self.work(datetime(2026, 11, 19, 16, tzinfo=timezone.utc)), 'published')

    def test_staged_manifest_hashes_complete_deterministic_gzip(self):
        self.work()
        staged = {p['path']: p for a, p in self.api.calls if a == 'asset'}
        manifest = next(p['manifest'] for a, p in self.api.calls if a == 'publish')
        self.assertEqual(len(manifest), 5)
        for item in manifest:
            payload = staged[item['path']]
            compressed = base64.b64decode(payload['body'])
            self.assertEqual(gzip.decompress(compressed), b'{"ok":true}')
            self.assertEqual(item['sha256'], hashlib.sha256(compressed).hexdigest())
            self.assertEqual(compressed[4:8], b'\0\0\0\0')
        cached = list((self.root / 'cache' / 'inputs').glob('*.json'))
        self.assertEqual(len(cached), 1)
        self.assertEqual(json.loads(cached[0].read_text())['revision'], 7)

    def test_changed_revision_never_runs_or_publishes(self):
        self.api.bad_revision = True
        with self.assertRaises(runner.WorkerError):
            self.work()
        self.assertFalse(FakePipeline.caches)
        self.assertFalse(any(a == 'publish' for a, _ in self.api.calls))
        self.assertFalse((self.root / 'cache' / 'daily-success.json').exists())

    def test_pinned_corrections_download_and_publish_only_after_confirmation(self):
        original_post = self.api.post
        first = {'id': '00000000-0000-4000-8000-000000000001', 'decision': 'dismiss'}
        second = {'id': '00000000-0000-4000-8000-000000000002', 'decision': 'dismiss'}
        digest = hashlib.sha256((first['id'] + '\n' + second['id']).encode()).hexdigest()

        def post(action, payload):
            if action == 'claim':
                return dict(original_post(action, payload), review_corrections_sha256=digest,
                            review_corrections_count=2)
            if action == 'corrections':
                cursor = payload.get('cursor')
                page, next_cursor = ([first], first['id']) if cursor is None else ([second], None)
                return dict(revision=7, count=2, corrections_sha256=digest, corrections=page,
                            next_cursor=next_cursor)
            return original_post(action, payload)

        self.api.post = post
        underlying = FakePipeline.run

        def apply(instance, rows, base_end, output_dir, reviewer_corrections):
            self.assertEqual(reviewer_corrections, [first, second])
            return dict(underlying(instance, rows=rows, base_end=base_end, output_dir=output_dir),
                        review_corrections_sha256=digest)

        with patch.object(FakePipeline, 'run', apply):
            self.assertEqual(self.work(), 'published')
        published = next(p for name, p in self.api.calls if name == 'publish')
        self.assertEqual(published['meta']['review_corrections_sha256'], digest)

    def test_incomplete_corrections_never_start_model_or_publish(self):
        original_post = self.api.post
        self.api.post = lambda action, payload: {
            'corrections': lambda: dict(revision=7, count=1, corrections_sha256='a' * 64, corrections=[],
                                       next_cursor=None),
            'claim': lambda: dict(original_post(action, payload), review_corrections_sha256='a' * 64,
                                  review_corrections_count=1),
        }.get(action, lambda: original_post(action, payload))()
        with self.assertRaises(runner.WorkerError):
            self.work()
        self.assertFalse(FakePipeline.caches)
        self.assertFalse(any(a == 'publish' for a, _ in self.api.calls))

    def test_failed_inference_keeps_checkpoint_and_does_not_mark_day(self):
        FakePipeline.fail = True
        with self.assertRaises(runner.WorkerError):
            self.work()
        self.assertFalse(any(a == 'publish' for a, _ in self.api.calls))
        error = next(p['error'] for a, p in self.api.calls if a == 'fail')
        self.assertNotIn('private', error)
        self.assertFalse((self.root / 'cache' / 'daily-success.json').exists())
        FakePipeline.fail = False
        self.assertEqual(self.work(), 'published')
        self.assertEqual(FakePipeline.caches[0], FakePipeline.caches[1])
        self.assertTrue((FakePipeline.caches[1] / 'product-checkpoint.json').exists())

    def test_lost_lease_stops_before_staging(self):
        self.api.lost = True
        with self.assertRaises(runner.WorkerError):
            self.work()
        self.assertFalse(any(a in ('asset', 'publish') for a, _ in self.api.calls))

    def test_chunked_assets_reassemble_to_manifest_hash(self):
        original = FakePipeline.run
        def large_output(pipeline, **kwargs):
            meta = original(pipeline, **kwargs)
            # A pseudorandom hex stream does not collapse under gzip like repeated text.
            body = ''.join(hashlib.sha256(str(i).encode()).hexdigest() for i in range(13000))
            (kwargs['output_dir'] / 'mdl.json').write_text(json.dumps({'body': body}), encoding='utf-8')
            return meta
        from unittest.mock import patch
        with patch.object(FakePipeline, 'run', large_output):
            self.work()
        chunks = [p for a, p in self.api.calls if a == 'asset' and p['path'] == '/mdl.json']
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(p['body']) <= 250000 and len(p['body']) % 4 == 0 for p in chunks))
        compressed = base64.b64decode(''.join(p['body'] for p in chunks))
        manifest = next(p['manifest'] for a, p in self.api.calls if a == 'publish')
        mdl = next(p for p in manifest if p['path'] == '/mdl.json')
        self.assertEqual(mdl['total'], len(chunks))
        self.assertEqual(mdl['sha256'], hashlib.sha256(compressed).hexdigest())
        self.assertGreater(len(json.loads(gzip.decompress(compressed))['body']), 800000)

    def test_idle_does_not_consume_daily_success(self):
        self.api.post = lambda action, payload: {'idle': True, 'reason': 'no_work'}
        self.assertEqual(self.work(), 'idle')
        self.assertFalse((self.root / 'cache' / 'daily-success.json').exists())

    def test_busy_lease_requests_scheduler_retry_without_consuming_day(self):
        self.api.post = lambda action, payload: {'idle': True, 'reason': 'busy'}
        with self.assertRaises(runner.WorkerError):
            self.work()
        self.assertFalse((self.root / 'cache' / 'daily-success.json').exists())

    def test_incomplete_export_never_replaces_live_snapshot(self):
        original = FakePipeline.run
        def incomplete(pipeline, **kwargs):
            meta = original(pipeline, **kwargs)
            (kwargs['output_dir'] / 'asp.json').unlink()
            return meta
        from unittest.mock import patch
        with patch.object(FakePipeline, 'run', incomplete):
            with self.assertRaises(runner.WorkerError):
                self.work()
        self.assertFalse(any(a == 'publish' for a, _ in self.api.calls))
        self.assertFalse((self.root / 'cache' / 'daily-success.json').exists())

    def test_rejected_publication_never_marks_daily_success(self):
        original = self.api.post
        def rejected(action, payload):
            if action == 'publish':
                raise runner.WorkerError('network retries exhausted')
            return original(action, payload)
        self.api.post = rejected
        with self.assertRaises(runner.WorkerError):
            self.work()
        self.assertFalse((self.root / 'cache' / 'daily-success.json').exists())
        self.api.post = original
        self.assertEqual(self.work(), 'published')

    def test_unconfirmed_publication_never_marks_daily_success(self):
        original = self.api.post
        self.api.post = lambda action, payload: {} if action == 'publish' else original(action, payload)
        with self.assertRaises(runner.WorkerError):
            self.work()
        self.assertFalse((self.root / 'cache' / 'daily-success.json').exists())

    def test_singleton_lock_releases_for_next_process(self):
        path = self.root / 'worker.lock'
        with runner.SingletonLock(path):
            with self.assertRaises(runner.AlreadyRunning):
                with runner.SingletonLock(path):
                    self.fail('second worker entered')
        with runner.SingletonLock(path):
            pass


class HttpTests(unittest.TestCase):
    def test_transient_network_failure_retries_and_preserves_request(self):
        attempts = []
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self): return b'{"ok":true}'
        def opening(request, timeout):
            attempts.append(request.data)
            if len(attempts) < 3:
                raise URLError('network unavailable')
            return Response()
        api = runner.HttpApi('https://example.invalid', 'secret', opener=opening, sleep=lambda _: None)
        self.assertEqual(api.post('publish', {'run_id': 'fixture'}), {'ok': True})
        self.assertEqual(len(attempts), 3)
        self.assertEqual(attempts[0], attempts[2])

    def test_409_does_not_retry_and_failures_are_bounded(self):
        for status, expected, count in [(409, runner.LeaseLost, 1), (503, runner.WorkerError, 4)]:
            attempts = []
            def opening(request, timeout):
                attempts.append(1)
                raise HTTPError(request.full_url, status, 'private response', {}, None)
            api = runner.HttpApi('https://example.invalid', 'secret', opener=opening, sleep=lambda _: None)
            with self.assertRaises(expected):
                api.post('heartbeat', {})
            self.assertEqual(len(attempts), count)


if __name__ == '__main__':
    unittest.main()
