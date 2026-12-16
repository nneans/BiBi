"""Once per Seoul day, lease, compute, and atomically publish a review snapshot.

Only the standard library is imported before the real Pipeline is requested.
Never log exception messages: upstream exceptions can contain private reviews.
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import threading
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

SOURCE_COMMIT = 'ea4bcfa6a872213e9fefb3a16fd2d19244a22f02'
SEOUL = timezone(timedelta(hours=9))
CHUNK_SIZE = 248_000  # base64 boundaries; below the gateway's 250000 limit
PHASES = {'prepare', 'analyse', 'maps', 'keywords', 'export', 'publish', 'download'}
CLAUDE_WAITING = 'claude-waiting.json'
CLAUDE_RECHECK_SECONDS = 30 * 60


class WorkerError(Exception):
    """Safe, generic operational failure."""


class LeaseLost(WorkerError):
    pass


class WorkerActionUnavailable(WorkerError):
    pass


class AlreadyRunning(WorkerError):
    pass


class SingletonLock:
    """Kernel owned file lock; the OS releases it even after a crash."""
    def __init__(self, path):
        self.path = Path(path)
        self.file = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.file = self.path.open('a+b')
        try:
            if self.path.stat().st_size == 0:
                self.file.write(b'0')
                self.file.flush()
            self.file.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            self.file = None
            raise AlreadyRunning('Another local worker is running.') from None
        return self

    def __exit__(self, *args):
        if self.file is not None:
            self.file.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
            self.file.close()


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(path.suffix + '.tmp')
    with pending.open('w', encoding='utf-8') as out:
        json.dump(value, out, ensure_ascii=False, separators=(',', ':'))
        out.flush()
        os.fsync(out.fileno())
    os.replace(pending, path)


class HttpApi:
    def __init__(self, api_url, token, opener=urlopen, sleep=time.sleep):
        parsed = urlsplit(api_url)
        if parsed.scheme != 'https' or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise WorkerError('API URL must be a plain HTTPS origin.')
        if not token or '\n' in token or '\r' in token:
            raise WorkerError('Worker token is missing or invalid.')
        self.base = api_url.rstrip('/') + '/api/analysis/worker/'
        self.token = token
        self.opener, self.sleep = opener, sleep

    def post(self, action, payload):
        data = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        for attempt in range(4):
            request = Request(self.base + action, data=data, method='POST', headers={
                'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json',
                'Accept': 'application/json'})
            try:
                with self.opener(request, timeout=30) as response:
                    value = json.loads(response.read())
                if not isinstance(value, dict):
                    raise WorkerError('Invalid worker API response.')
                return value
            except HTTPError as error:
                status = error.code
                error.close()
                if status == 404 and action == 'pause':
                    raise WorkerActionUnavailable('The server does not yet expose Claude pause.') from None
                if status == 409:
                    raise LeaseLost('Worker lease or input revision changed.') from None
                if status not in (408, 425, 429, 500, 502, 503, 504):
                    raise WorkerError('Worker API rejected the request.') from None
            except (URLError, TimeoutError, OSError):
                pass
            except (ValueError, UnicodeError):
                raise WorkerError('Invalid worker API response.') from None
            if attempt < 3:
                self.sleep(min(2 ** attempt, 8))
        raise WorkerError('Worker API unavailable after bounded retries.')


class Heartbeat:
    def __init__(self, api, run_id):
        self.api, self.run_id = api, run_id
        self.state = ('prepare', 0, 0, '')
        self.mutex = threading.Lock()
        self.stopped = threading.Event()
        self.error = None
        self.thread = None

    def check(self):
        if self.error is not None:
            raise WorkerError('Worker heartbeat failed; publication stopped.') from None

    def send(self):
        with self.mutex:
            phase, done, total, detail = self.state
        try:
            self.api.post('heartbeat', dict(run_id=self.run_id, phase=phase,
                                           done=done, total=total, detail=detail))
        except Exception as error:
            self.error = error
            raise

    def start(self):
        self.send()
        def loop():
            while not self.stopped.wait(30):
                try:
                    self.send()
                except Exception:
                    return
        self.thread = threading.Thread(target=loop, name='worker-heartbeat', daemon=True)
        self.thread.start()

    def progress(self, phase, done, total, detail=''):
        self.check()
        # Do not copy arbitrary pipeline detail: it can contain review text.
        phase = {'preflight': 'prepare', 'preprocessing': 'prepare', 'analysis': 'analyse'}.get(phase, phase)
        safe_phase = phase if phase in PHASES else 'analyse'
        safe_done = min(1_000_000, max(0, int(done)))
        safe_total = min(1_000_000, max(safe_done, int(total)))
        with self.mutex:
            self.state = (safe_phase, safe_done, safe_total, '')

    def close(self):
        if self.stopped.is_set():
            return
        self.stopped.set()
        if self.thread:
            self.thread.join(timeout=35)


def real_pipeline(**kwargs):
    from pipeline import Pipeline
    return Pipeline(**kwargs)


class Worker:
    def __init__(self, api, repo_path, cache_dir, pipeline_factory=real_pipeline,
                 now=lambda: datetime.now(timezone.utc)):
        self.api, self.repo_path, self.cache_dir = api, Path(repo_path), Path(cache_dir)
        self.pipeline_factory, self.now = pipeline_factory, now

    def download(self, claim, heartbeat):
        rows, files, cursor, seen_cursors, keys = [], [], '', set(), set()
        while True:
            heartbeat.check()
            marker = json.dumps(cursor, sort_keys=True)
            if marker in seen_cursors:
                raise WorkerError('Repeated review page cursor.')
            seen_cursors.add(marker)
            page = self.api.post('rows', dict(run_id=claim['run_id'], cursor=cursor))
            if page.get('revision') != claim['revision']:
                raise WorkerError('Review revision changed during download.')
            if not isinstance(page.get('rows'), list) or not isinstance(page.get('files'), list):
                raise WorkerError('Invalid review snapshot page.')
            for row in page['rows']:
                if not isinstance(row, list) or len(row) != 2 or not isinstance(row[0], str) or not isinstance(row[1], dict) or row[0] in keys:
                    raise WorkerError('Invalid or duplicated review row.')
                keys.add(row[0])
                rows.append(row)
            files.extend(page['files'])
            if len(rows) > claim['review_count']:
                raise WorkerError('Review snapshot row count changed.')
            heartbeat.progress('download', len(rows), claim['review_count'])
            cursor = page.get('next_cursor')
            if cursor is None:
                break
            if not isinstance(cursor, str) or not re.fullmatch(r'[0-9a-f]{64}', cursor):
                raise WorkerError('Invalid review page cursor.')
        if len(rows) != claim['review_count']:
            raise WorkerError('Review snapshot row count changed.')
        atomic_json(self.cache_dir / 'inputs' / (str(claim['revision']) + '.json'),
                    dict(revision=claim['revision'], base_end=claim['base_end'], rows=rows, files=files))
        return rows

    def download_corrections(self, claim, heartbeat):
        if not {'review_corrections_sha256', 'review_corrections_count'} & claim.keys():
            return None
        expected = claim.get('review_corrections_sha256')
        count = claim.get('review_corrections_count')
        if (type(count) is not int or count < 0 or not isinstance(expected, str)
                or not re.fullmatch(r'[0-9a-f]{64}', expected)):
            raise WorkerError('Invalid reviewer correction claim.')
        corrections, ids, cursors = [], set(), set()
        cursor = None
        while True:
            heartbeat.check()
            payload = {'run_id': claim['run_id']}
            if cursor is not None:
                payload['cursor'] = cursor
            page = self.api.post('corrections', payload)
            records = page.get('corrections')
            if (type(page.get('revision')) is not int or page['revision'] != claim['revision']
                    or type(page.get('count')) is not int or page['count'] != count
                    or page.get('corrections_sha256') != expected or not isinstance(records, list)):
                raise WorkerError('Reviewer correction snapshot changed or is invalid.')
            for record in records:
                key = record.get('id') if isinstance(record, dict) else None
                if (not isinstance(key, str) or not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', key)
                        or key in ids):
                    raise WorkerError('Invalid or repeated reviewer correction.')
                ids.add(key)
                corrections.append(record)
            if len(corrections) > count:
                raise WorkerError('Reviewer correction count changed.')
            cursor = page.get('next_cursor')
            if cursor is None:
                break
            if not records or cursor != records[-1]['id'] or cursor in cursors:
                raise WorkerError('Invalid reviewer correction page cursor.')
            cursors.add(cursor)
        digest = hashlib.sha256('\n'.join(sorted(ids)).encode('utf-8')).hexdigest()
        if len(corrections) != count or digest != expected:
            raise WorkerError('Reviewer correction snapshot is incomplete.')
        return corrections

    def stage(self, run_id, output_dir, heartbeat):
        assets = sorted(output_dir.rglob('*.json'))
        paths = {'/' + path.relative_to(output_dir).as_posix() for path in assets}
        if not {'/mdl.json', '/asp.json'} <= paths or any(not any(p.startswith('/' + group + '/') for p in paths) for group in ('m', 'mk', 'fl')):
            raise WorkerError('Pipeline output is missing required assets.')
        manifest = []
        for asset in assets:
            heartbeat.check()
            path = '/' + asset.relative_to(output_dir).as_posix()
            if asset.is_symlink() or not re.fullmatch(r'/(?:mdl|asp)\.json|/(?:m|mk|fl)/s[0-9]{2,4}\.json', path):
                raise WorkerError('Pipeline output contains an invalid asset path.')
            raw = asset.read_bytes()
            try:
                json.loads(raw)
            except (ValueError, UnicodeError):
                raise WorkerError('Pipeline exported invalid JSON.') from None
            compressed = gzip.compress(raw, mtime=0)
            digest = hashlib.sha256(compressed).hexdigest()
            body = base64.b64encode(compressed).decode('ascii')
            chunks = [body[i:i + CHUNK_SIZE] for i in range(0, len(body), CHUNK_SIZE)]
            if len(chunks) > 128:
                raise WorkerError('Pipeline asset exceeds the gateway size limit.')
            for index, chunk in enumerate(chunks):
                heartbeat.check()
                self.api.post('asset', dict(run_id=run_id, path=path, index=index,
                                           total=len(chunks), sha256=digest, body=chunk))
            manifest.append(dict(path=path, total=len(chunks), sha256=digest))
        return manifest

    def run(self, force=False, automatic_claude=None):
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        with SingletonLock(self.cache_dir / 'worker.lock'):
            started = self.now()
            started_day = started.astimezone(SEOUL).date().isoformat()
            guard = self.cache_dir / 'daily-success.json'
            waiting_receipt = self.cache_dir / CLAUDE_WAITING
            try:
                previous = json.loads(guard.read_text(encoding='utf-8'))
                if not isinstance(previous, dict):
                    previous = {}
            except (OSError, ValueError):
                previous = {}
            try:
                waiting = json.loads(waiting_receipt.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                waiting = None
            last_completed = previous.get('revision')
            waiting_revision = waiting.get('revision') if isinstance(waiting, dict) else None
            resume_waiting = type(waiting_revision) is int and waiting_revision >= 0 and (
                type(last_completed) is not int or waiting_revision > last_completed)
            if automatic_claude and resume_waiting:
                # Older receipts only tracked the preprocessing stage.
                reason = automatic_claude.poll(waiting.get('phase', 'pre'))
                checked_at = waiting.get('checked_at', 0)
                if (reason and not force and type(checked_at) in (int, float)
                        and 0 <= started.timestamp() - checked_at < CLAUDE_RECHECK_SECONDS):
                    return {'status': 'waiting_for_claude', 'revision': waiting_revision, 'reason': reason}
            if not (force or resume_waiting or automatic_claude) and previous.get('day') == started_day:
                return 'already_done'
            claim = self.api.post('claim', {'worker': socket.gethostname()[:80]})
            if claim.get('idle'):
                # A busy/unconfigured/no-work response must not consume today's success.
                if claim.get('reason') == 'busy':
                    # A lost claim response or crashed worker can leave a lease until
                    # expiry. Nonzero exit lets Task Scheduler restart after 5 min.
                    raise WorkerError('Worker lease is busy; retry later.')
                if claim.get('reason') == 'unchanged':
                    if resume_waiting:
                        self._clear_waiting(waiting_receipt)
                    if automatic_claude:
                        automatic_claude.clear()
                return 'idle'
            try:
                run_id = claim['run_id']
                if not re.fullmatch(r'[0-9a-fA-F-]{36}', run_id):
                    raise ValueError()
                if any(type(claim[k]) is not int or claim[k] < 0 for k in ('revision', 'base_end', 'review_count')):
                    raise ValueError()
            except (KeyError, TypeError, ValueError):
                raise WorkerError('Invalid worker claim.') from None
            heartbeat = Heartbeat(self.api, run_id)
            try:
                heartbeat.start()
                rows = self.download(claim, heartbeat)
                corrections = self.download_corrections(claim, heartbeat)
                output_dir = self.cache_dir / 'runs' / run_id / ('output-' + uuid.uuid4().hex)
                output_dir.mkdir(parents=True, exist_ok=True)
                pipeline = self.pipeline_factory(repo_path=self.repo_path,
                                                 cache_dir=self.cache_dir / 'pipeline',
                                                 progress=heartbeat.progress)
                try:
                    correction_options = {'reviewer_corrections': corrections} if corrections else {}
                    meta = pipeline.run(rows=rows, base_end=claim['base_end'], output_dir=output_dir,
                                        **correction_options)
                except Exception as error:
                    try:
                        from pipeline import ClaudeEvidencePending, ClaudePostEvidencePending
                    except ImportError:
                        raise error from None
                    if not isinstance(error, ClaudeEvidencePending):
                        raise
                    phase = 'post' if isinstance(error, ClaudePostEvidencePending) else 'pre'
                    result = self._await_claude(run_id, claim['revision'], waiting_receipt, heartbeat,
                                                phase=phase, checked_at=started.timestamp() if automatic_claude else None)
                    if automatic_claude:
                        reason = automatic_claude.poll(phase)
                        if reason:
                            result['reason'] = reason
                    return result
                if not isinstance(meta, dict) or meta.get('source_commit') != SOURCE_COMMIT or not all(k in meta for k in ('until', 'checkpoint_id', 'products')):
                    raise WorkerError('Pipeline metadata is incomplete or source is unpinned.')
                if corrections and meta.get('review_corrections_sha256') != claim['review_corrections_sha256']:
                    raise WorkerError('Pipeline did not confirm the claimed reviewer corrections.')
                heartbeat.progress('publish', 0, 1)
                manifest = self.stage(run_id, output_dir, heartbeat)
                heartbeat.check()
                heartbeat.send()  # verify the lease immediately before the atomic swap
                safe_meta = {k: meta[k] for k in ('until', 'checkpoint_id', 'source_commit', 'products')}
                safe_meta['review_count'] = claim['review_count']
                if corrections is not None:
                    safe_meta['review_corrections_sha256'] = claim['review_corrections_sha256']
                published = self.api.post('publish', dict(run_id=run_id, manifest=manifest, meta=safe_meta))
                if published.get('published') is not True:
                    raise WorkerError('Publication was not confirmed.')
                atomic_json(guard, dict(day=self.now().astimezone(SEOUL).date().isoformat(),
                                        run_id=run_id, revision=claim['revision']))
                self._clear_waiting(waiting_receipt)
                return 'published'
            except Exception:
                try:
                    self.api.post('fail', dict(run_id=run_id, error='Analysis worker interrupted; retry from checkpoints.'))
                except Exception:
                    pass
                raise WorkerError('Analysis worker interrupted; retry from checkpoints.') from None
            finally:
                heartbeat.close()

    def _await_claude(self, run_id, revision, receipt, heartbeat, *, phase='pre', checked_at=None):
        state = {'revision': revision}
        if phase == 'post':
            state['phase'] = phase
        if checked_at is not None:
            state['checked_at'] = checked_at
        atomic_json(receipt, state)
        heartbeat.close()
        try:
            try:
                response = self.api.post('pause', {'run_id': run_id, 'revision': revision})
            except WorkerActionUnavailable:
                response = self.api.post('fail', dict(run_id=run_id, error='Waiting for Claude evidence.'))
            released = response.get('ok') is True
        except Exception:
            released = False
        result = {'status': 'waiting_for_claude', 'revision': revision, 'lease_released': released}
        try:
            from subscription_exchange import operator_wait_reason

            folder = 'subscription-post' if phase == 'post' else 'subscription'
            dir_key = 'BIBI_SUBSCRIPTION_EXCHANGE_DIR'
            if phase == 'post' and os.environ.get('BIBI_SUBSCRIPTION_AUTOMATIC') == '1':
                dir_key = 'BIBI_SUBSCRIPTION_POST_EXCHANGE_DIR'
            exchange = os.environ.get(dir_key) or self.cache_dir / 'pipeline/hybrid' / folder
            reason = operator_wait_reason(exchange)
            if reason:
                result['reason'] = reason
        except (ImportError, OSError, ValueError):
            pass  # This optional device-local detail does not affect the release.
        return result

    @staticmethod
    def _clear_waiting(receipt):
        try:
            receipt.unlink(missing_ok=True)
        except OSError:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--force', action='store_true', help='Bypass local Seoul daily success guard.')
    parser.add_argument('--automatic-claude', action='store_true', help='Check for an upload and use the local Claude inbox.')
    args = parser.parse_args()
    try:
        config = json.loads(args.config.read_text(encoding='utf-8-sig'))
        api = HttpApi(config['api_url'], os.environ.pop('BIBI_WORKER_TOKEN', ''))
        automatic = None
        os.environ.pop('BIBI_SUBSCRIPTION_AUTOMATIC', None)
        if args.automatic_claude:
            from subscription_exchange import AutomaticClaude

            if (os.environ.get('BIBI_HYBRID_MODE') != 'claude-subscription'
                    or os.environ.get('BIBI_SUBSCRIPTION_LOCAL_ONLY') == '1'):
                raise WorkerError('Automatic analysis requires the Claude preprocessing configuration.')
            pre = Path(os.environ['BIBI_SUBSCRIPTION_EXCHANGE_DIR'])
            post = pre.with_name('claude-post-review')
            os.environ['BIBI_SUBSCRIPTION_POST_EXCHANGE_DIR'] = str(post)
            automatic = AutomaticClaude(pre, post)
            os.environ['BIBI_SUBSCRIPTION_AUTOMATIC'] = '1'
        result = Worker(api, config['repo_path'], config['cache_dir']).run(force=args.force, automatic_claude=automatic)
        if isinstance(result, dict):
            print(json.dumps(result, ensure_ascii=False))
        else:
            print('Analysis worker: ' + result)
        return 0
    except AlreadyRunning:
        print('Analysis worker: another local worker is active.')
        return 0
    except Exception:
        print('Analysis worker: interrupted; check enrollment/network and retry. No private details logged.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
