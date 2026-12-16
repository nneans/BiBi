"""Fetch one consistent set of approved training examples on the enrolled PC."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import uuid4

from reviewer_corrections import SHA256, UUID, correction_digest
from runner import HttpApi, LeaseLost, WorkerError, atomic_json


def fetch_snapshot(api):
    header = None
    rows, decisions, ids, seen_keys = [], [], set(), set()
    request = {}
    while True:
        page = api.post('training-examples', request)
        stamp = page.get('snapshot')
        if (page.get('schema') != 1 or not isinstance(stamp, dict)
                or any(type(stamp.get(k)) is not int or page.get(k) != stamp[k]
                       for k in ('revision', 'generation', 'processed_revision'))
                or stamp['revision'] < 0 or stamp['generation'] < 0
                or type(page.get('count')) is not int or page['count'] < 0
                or not SHA256.fullmatch(str(page.get('corrections_sha256', '')))):
            raise WorkerError('Invalid training snapshot header.')
        unresolved = page.get('unresolved_count', 0)
        if type(unresolved) is not int or unresolved < 0:
            raise WorkerError('Invalid unresolved training review count.')
        current = (stamp, page['corrections_sha256'], page['count'], unresolved)
        if header is not None and header != current:
            raise LeaseLost('The training snapshot changed.')
        header = current
        pairs, approvals = page.get('rows'), page.get('corrections')
        if not isinstance(pairs, list) or not isinstance(approvals, list) or len(pairs) != len(approvals):
            raise WorkerError('Incomplete training snapshot page.')
        for pair, approval in zip(pairs, approvals):
            if (not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[0], str)
                    or not isinstance(pair[1], dict) or pair[0] in seen_keys or not isinstance(approval, dict)):
                raise WorkerError('Invalid or repeated training source.')
            key, source = pair
            uid = approval.get('id')
            raw = source.get('raw_txt', source.get('txt'))
            rid = str(source.get('review_id') or (key[1:] if key.startswith('#') else '')).strip()
            if (not isinstance(uid, str) or not UUID.fullmatch(uid) or uid in ids
                    or not rid or rid != approval.get('review_id') or source.get('pid') != approval.get('product_id')
                    or not isinstance(raw, str) or hashlib.sha256(raw.encode()).hexdigest() != approval.get('source_text_sha256')):
                raise WorkerError('Approved decision and source review differ.')
            ids.add(uid)
            seen_keys.add(key)
            rows.append(pair)
            decisions.append(approval)
        cursor = page.get('next_cursor')
        if len(ids) > header[2]:
            raise WorkerError('Training snapshot exceeds declared count.')
        if cursor is None:
            break
        if not approvals or cursor != approvals[-1]['id']:
            raise WorkerError('Invalid training snapshot cursor.')
        request = {'cursor': cursor, 'snapshot': stamp}
    if len(ids) != header[2] or correction_digest(ids) != header[1]:
        raise WorkerError('Incomplete training snapshot.')
    return dict(header[0], unresolved_count=header[3]), header[1], rows, decisions


def run(config, api, action):
    for attempt in range(3):
        try:
            stamp, digest, rows, approvals = fetch_snapshot(api)
            break
        except LeaseLost:
            if attempt == 2:
                raise
    if stamp['unresolved_count']:
        print('Prior approvals without a verifiable source: ' + str(stamp['unresolved_count']))
    if not approvals:
        print('No verified confirmed reviews are available for training yet.')
        return 0
    base = Path(config['cache_dir']).resolve() / 'training'
    repo = Path(config['repo_path']).resolve()
    if repo == base or repo in base.parents:
        raise WorkerError('Training output must be outside the source checkout.')
    base.mkdir(parents=True, exist_ok=True)
    # Only a fully written and verified input set is exposed as a training run.
    target = base / (str(stamp['revision']) + '-' + uuid4().hex)
    with tempfile.TemporaryDirectory(dir=base) as staging:
        inputs = Path(staging) / 'inputs'
        inputs.mkdir()
        atomic_json(inputs / 'reviews.json', dict(stamp, rows=rows))
        atomic_json(inputs / 'approvals.json', dict(stamp, corrections_sha256=digest, corrections=approvals))
        inputs.rename(target)
    print('Approved reviews: ' + str(len(approvals)), flush=True)
    print('Training directory: ' + str(target), flush=True)
    env = dict(os.environ, HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1')
    for name in ('BIBI_WORKER_TOKEN', 'BIBI_API_TOKEN', 'ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN'):
        env.pop(name, None)
    command = [sys.executable, str(Path(__file__).with_name('train_approved_reviews.py')), action,
               '--review-export', str(target / 'reviews.json'), '--review-corrections', str(target / 'approvals.json'),
               '--repo', str(repo), '--output', str(target / 'result')]
    return subprocess.run(command, env=env, check=False).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--action', choices=('prepare','fit'), required=True)
    args = parser.parse_args()
    try:
        config = json.loads(args.config.read_text(encoding='utf-8-sig'))
        api = HttpApi(config['api_url'], os.environ.pop('BIBI_WORKER_TOKEN', ''))
        return run(config, api, args.action)
    except (OSError, ValueError, KeyError, WorkerError):
        print('Training input could not be verified. Check the PC enrollment and retry.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
