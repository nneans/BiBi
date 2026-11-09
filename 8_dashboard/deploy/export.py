"""The published, read-only copy of the dashboard on Cloudflare Pages, built from the running local server.

    python 8_dashboard/deploy/export.py            # build 8_dashboard/deploy/site/ (about a minute)
    python 8_dashboard/deploy/export.py --deploy   # ... and upload it (npx wrangler pages deploy)

Needs the local dashboard running (python -m uvicorn api:app --app-dir 8_dashboard --port 8000) with its trace
models ready: every GET answer the page uses is saved under site/data/ as JSON, and the 분석 과정 example reviews
(review_trace.EXAMPLES) are traced once and saved too. The page is built with VITE_READONLY=1 (no upload, no
"불만 아님" reports, examples only on 분석 과정). functions/ answers /api/... from site/data/ and asks for the
password (Pages secret DASHBOARD_PASSWORD).

After new reviews are applied locally (리뷰 추가), run it again with --deploy.

First time only, in 8_dashboard/deploy:
    npx wrangler login
    npx wrangler pages project create bbsusan-dashboard --production-branch main
    npx wrangler pages secret put DASHBOARD_PASSWORD --project-name bbsusan-dashboard
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEB = HERE.parent / 'web'
SITE = HERE / 'site'
PROJECT = 'bbsusan-dashboard'
IMAGE_TYPES = {'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp'}


def request(server, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(server + path, data, {'Content-Type': 'application/json'} if data else {})
    with urllib.request.urlopen(req, timeout=600) as r:
        return r.read(), r.headers.get('Content-Type', '')


def save(path, payload):
    out = SITE / 'data' / path
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(payload)
    return len(payload)


def trace_key(product, text):  # same as functions/api/[[path]].js
    return hashlib.sha256(f'{product or ""}\n{text}'.encode()).hexdigest()[:16]


def wait_ready(server):
    start = time.monotonic()
    while True:
        status = json.loads(request(server, '/api/trace/status')[0])
        if status['status'] == 'ready':
            return status
        if status['status'] == 'failed':
            sys.exit(f'trace models failed to load: {status["error"]}')
        if time.monotonic() - start > 900:
            sys.exit('trace models still loading after 15 minutes')
        print('  waiting for the trace models ...')
        time.sleep(10)


def build_page():
    npx = shutil.which('npx') or sys.exit('npx not found (Node.js)')
    env = {**os.environ, 'VITE_READONLY': '1'}
    subprocess.run([npx, 'vite', 'build', '--outDir', str(SITE), '--emptyOutDir'], cwd=WEB, env=env, check=True)


def export(server):
    total = 0
    products = json.loads(request(server, '/api/products')[0])
    total += save('products.json', json.dumps(products, ensure_ascii=False).encode())
    for p in products:
        pid = p['product_id']
        for suffix in ('', '/graph', '/keywords'):
            try:
                total += save(f'products/{pid}{suffix}.json', request(server, f'/api/products/{pid}{suffix}')[0])
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
        total += save(f'feedback/{pid}.json', request(server, f'/api/feedback/{pid}')[0])
        if p.get('image'):
            payload, kind = request(server, p['image'])
            total += save(f'products/{pid}/image{IMAGE_TYPES.get(kind.split(";")[0], ".jpg")}', payload)
    total += save('insights.json', request(server, '/api/insights')[0])
    payload = request(server, '/api/aspects')[0]
    total += save('aspects.json', payload)
    for a in json.loads(payload)['aspects']:
        total += save(f'aspects/{a["code"]}.json', request(server, f'/api/aspects/{a["code"]}')[0])

    status = wait_ready(server)
    for ex in status['examples']:
        payload = request(server, '/api/trace', {'text': ex['text'], 'product_id': ex['product']})[0]
        total += save(f'trace/{trace_key(ex["product"], ex["text"])}.json', payload)
    status.update(seconds=None, error=None)
    total += save('trace/status.json', json.dumps(status, ensure_ascii=False).encode())
    print(f'{len(products)} products, {len(status["examples"])} example traces, {total / 1e6:.1f} MB of data')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--server', default='http://127.0.0.1:8000', help='the running local dashboard')
    ap.add_argument('--deploy', action='store_true', help='upload site/ with wrangler afterwards')
    ap.add_argument('--project', default=PROJECT, help='Cloudflare Pages project name')
    args = ap.parse_args()
    try:
        request(args.server, '/api/insights')
    except OSError as e:
        sys.exit(f'the local dashboard is not answering at {args.server} ({e}); start it first')
    print('building the read-only page ...')
    build_page()
    print('saving the API answers ...')
    export(args.server)
    if args.deploy:
        npx = shutil.which('npx') or sys.exit('npx not found (Node.js)')
        # run here so wrangler picks up functions/ next to site/
        subprocess.run([npx, 'wrangler', 'pages', 'deploy', 'site', '--project-name', args.project,
                        '--branch', 'main', '--commit-dirty=true'], cwd=HERE, check=True)


if __name__ == '__main__':
    main()
