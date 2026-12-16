"""Load the checked review index into the dashboard's existing private Supabase project."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, HTTPRedirectHandler, build_opener


DB_ORIGIN = 'https://iutnumhzekhalrkuaxzo.supabase.co'
HEX = re.compile('[0-9a-f]{64}')
ROUTES = frozenset(('begin_import', 'put_import', 'backfill', 'publish_import'))


class SeedError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def sha(payload):
    return hashlib.sha256(payload).hexdigest()


def serialize(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def read_manifest(directory, expected, *, all_ratings=False):
    metadata = json.loads((directory / 'manifest.json').read_bytes())
    release = metadata.pop('release')
    if (not HEX.fullmatch(expected) or release != expected or sha(serialize(metadata)) != expected
            or metadata['schema'] != (2 if all_ratings else 1) or metadata['count'] != 642172):
        raise SeedError('The historical manifest differs from the approved release.')
    count = 0
    for index, (ordinal, rows, digest) in enumerate(metadata['chunks']):
        if index != ordinal or not HEX.fullmatch(digest) or not 0 < rows <= 3000:
            raise SeedError('Invalid historical batch metadata.')
        count += rows
    if count != metadata['count']:
        raise SeedError('The manifest has incomplete historical coverage.')
    if all_ratings:
        if not HEX.fullmatch(metadata.get('base','')):
            raise SeedError('The all-rating manifest is missing its base release.')
    elif len(metadata['products']) != 539:
        raise SeedError('The base manifest has incomplete product coverage.')
    return metadata


def chunk_payload(directory, entry):
    ordinal, count, digest = entry
    with gzip.open(directory / f'{ordinal:04d}.json.gz', 'rb') as stream:
        raw = stream.read(2_000_001)
    if len(raw) > 2_000_000 or sha(raw) != digest or len(json.loads(raw)) != count:
        raise SeedError(f'Historical batch {ordinal} differs from the manifest.')
    return raw.decode('utf-8')


def company_connection(*, all_ratings=False):
    origin = os.environ.get('SUPABASE_URL', '').rstrip('/')
    token = os.environ.get('BIBI_API_TOKEN', '')
    publishable = os.environ.get('SUPABASE_PUBLISHABLE_KEY', '')
    if origin != DB_ORIGIN or not HEX.fullmatch(token) or not re.fullmatch(r'sb_publishable_[A-Za-z0-9_-]+', publishable):
        raise SeedError('Missing company dashboard connection.')

    def rpc(name, **params):
        if name not in ROUTES:
            raise SeedError('Unsupported import route.')
        prefix = 'bibi_star_keyword_' if all_ratings else 'bibi_keyword_'
        url = origin + '/rest/v1/rpc/' + prefix + name
        body = serialize(dict(p_token=token, **params))
        request = Request(url, data=body, headers={'apikey':publishable, 'Content-Type':'application/json'})
        for attempt in range(5):
            try:
                with build_opener(NoRedirect()).open(request, timeout=85) as response:
                    raw = response.read(100_000)
                    return json.loads(raw) if raw else None
            except HTTPError as exc:
                with exc:
                    try:
                        code = str(json.loads(exc.read(100_000)).get('code', ''))
                    except ValueError:
                        code = ''
                code = code if re.fullmatch('[A-Za-z0-9]{1,12}', code) else 'unknown'
                if attempt == 4 or (exc.code not in (408, 429, 502, 503, 504) and code not in ('40P01', '40001', '55P03')):
                    raise SeedError(f'{name} returned HTTP {exc.code} ({code}).') from None
            except (TimeoutError, URLError, ConnectionError):
                if attempt == 4:
                    raise SeedError(f'Connection interrupted during {name}.') from None
            time.sleep(2 ** attempt)
    return rpc


def seed(directory, expected, jobs, *, all_ratings=False):
    manifest = read_manifest(directory, expected, all_ratings=all_ratings)
    rpc = company_connection(all_ratings=all_ratings)
    for entry in manifest['chunks']:
        chunk_payload(directory, entry)
    base = dict(p_base=manifest['base']) if all_ratings else dict(p_products=manifest['products'])
    rpc('begin_import', p_release=expected, p_count=manifest['count'], p_groups=manifest['groups'],
        p_chunks=manifest['chunks'], **base)
    entries = manifest['chunks']

    def put(entry):
        rpc('put_import', p_release=expected, p_chunk=entry[0], p_rows=chunk_payload(directory, entry))

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        tasks = [pool.submit(put, entry) for entry in entries]
        try:
            for index, future in enumerate(as_completed(tasks), 1):
                future.result()
                if index % 25 == 0 or index == len(entries):
                    print(f'Verified database batches: {index}/{len(entries)}', flush=True)
        except BaseException:
            for future in tasks:
                future.cancel()
            raise
    cursor = ''
    loaded = 0
    while True:
        result = rpc('backfill', p_release=expected, p_after=cursor, p_limit=200)
        if not isinstance(result, dict) or type(result.get('processed')) is not int:
            raise SeedError('Unexpected uploaded review backfill result.')
        loaded += result['processed']
        following = result.get('next_cursor')
        if not following:
            break
        if not isinstance(following, str) or following <= cursor:
            raise SeedError('The uploaded review cursor did not advance.')
        cursor = following
        if loaded % 2000 < 200:
            print(f'Indexed uploaded review rows: {loaded}', flush=True)
    rpc('publish_import', p_release=expected)
    print(f'Published review index for {manifest["count"]} historical reviews.', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--expected-release', required=True)
    parser.add_argument('--jobs', type=int, default=3, choices=(1, 2, 3, 4))
    parser.add_argument('--all-ratings', action='store_true', help='Load a verified all-rating index over the base history.')
    args = parser.parse_args()
    try:
        seed(args.directory, args.expected_release, args.jobs, all_ratings=args.all_ratings)
    except SeedError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
