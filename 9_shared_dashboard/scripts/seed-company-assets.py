"""Register and upload private Sites assets to the existing dashboard database."""

import argparse
import base64
import binascii
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tarfile
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zlib


SOURCE = 'dist/server/index.js'
DB_ORIGIN = 'https://iutnumhzekhalrkuaxzo.supabase.co'
UPLOAD_ROUTE = '/rest/v1/rpc/bibi_company_put_asset'
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_SOURCE_BYTES = 64 * 1024 * 1024
MAX_GZIP_BYTES = 12 * 1024 * 1024
MAX_DECODED_BYTES = 25 * 1024 * 1024
MAX_ROWS = 1000
HEX = re.compile(r'[a-f0-9]{64}')
PUBLISHABLE = re.compile(r'sb_publishable_[A-Za-z0-9_-]+')
SHARD = re.compile(r'/(?:fl|m|mk)/s[0-9]{2,4}\.json')
CORE = frozenset(('/index.html', '/analysis-client.js', '/operations-client.js', '/shared-client.js',
                  '/metrics.js', '/mdl.json', '/asp.json', '/img.json'))
OPTIONAL_SCRIPTS = frozenset(('/keyword-client.js', '/high-complaints-client.js'))
MIME = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
        '.json': 'application/json; charset=utf-8'}


class SeedError(Exception):
    """An error with a message safe to show to the operator."""


def sha(data):
    return hashlib.sha256(data).hexdigest()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SeedError('Unexpected duplicate key in the private asset manifest.')
        result[key] = value
    return result


def sites_source(archive_path):
    if not 0 < archive_path.stat().st_size <= MAX_ARCHIVE_BYTES:
        raise SeedError('The private Sites archive is outside the supported size.')
    source = None
    with tarfile.open(archive_path, mode='r|gz') as archive:
        for item in archive:
            if item.name not in (SOURCE, './' + SOURCE):
                continue
            if source is not None or not item.isfile() or not 0 < item.size <= MAX_SOURCE_BYTES:
                raise SeedError('The private archive must contain one regular Sites server file.')
            with archive.extractfile(item) as member:
                source = member.read(MAX_SOURCE_BYTES + 1)
            if len(source) != item.size:
                raise SeedError('The Sites server file is truncated.')
    if source is None:
        raise SeedError('The Sites server file is missing.')
    return source.decode('utf-8')


def declaration(source, name):
    prefix = f'const {name} = '
    lines = [line.rstrip() for line in source.splitlines() if line.startswith(prefix)]
    if len(lines) != 1 or not lines[0].endswith(';'):
        raise SeedError('The private Sites asset manifest could not be located.')
    return json.loads(lines[0][len(prefix):-1], object_pairs_hook=unique_object)


def read_assets(archive_path):
    source = sites_source(archive_path)
    if declaration(source, 'baselineIndexAsset') is not None:
        raise SeedError('This release requires a private baseline index which the company host cannot serve.')
    raw = declaration(source, 'ASSETS')
    if not isinstance(raw, dict) or not CORE <= raw.keys() or len(raw) > MAX_ROWS:
        raise SeedError('The private archive is missing required dashboard files.')
    assets = {}
    for path, entry in sorted(raw.items()):
        if path not in CORE and path not in OPTIONAL_SCRIPTS and not SHARD.fullmatch(path):
            raise SeedError('The private archive contains an unapproved asset path.')
        mime = MIME[Path(path).suffix]
        if not isinstance(entry, dict) or entry.get('type') != mime or not isinstance(entry.get('body'), str):
            raise SeedError('The private archive contains invalid asset metadata.')
        encoded = entry['body']
        if not 0 < len(encoded) <= 4 * ((MAX_GZIP_BYTES + 2) // 3):
            raise SeedError('A private asset is outside the supported size.')
        payload = base64.b64decode(encoded, validate=True)
        if not 0 < len(payload) <= MAX_GZIP_BYTES:
            raise SeedError('A private asset is outside the supported size.')
        with gzip.GzipFile(fileobj=io.BytesIO(payload)) as stream:
            decoded = stream.read(MAX_DECODED_BYTES + 1)
        if not 0 < len(decoded) <= MAX_DECODED_BYTES:
            raise SeedError('A private asset is empty or outside the supported size.')
        if path == '/asp.json':
            check_shards(decoded, raw)
        assets[path] = (sha(payload), payload)
    return assets


def check_shards(body, paths):
    aspects = json.loads(body)
    order = aspects.get('order') if isinstance(aspects, dict) else None
    shard = aspects.get('shard') if isinstance(aspects, dict) else None
    if not isinstance(order, list) or not order or not isinstance(shard, dict):
        raise SeedError('The private analysis shard index is invalid.')
    for product in order:
        if not isinstance(product, (str, int)):
            raise SeedError('The private analysis shard index is invalid.')
        index = shard.get(str(product))
        if type(index) is not int or not 0 <= index <= 9999:
            raise SeedError('The private analysis shard index is invalid.')
        if any(f'/{family}/s{index:02d}.json' not in paths for family in ('fl', 'm', 'mk')):
            raise SeedError('The private archive is missing an analysis shard.')


def release_id(assets):
    registry = '\n'.join(f'{path}\t{entry[0]}' for path, entry in sorted(assets.items()))
    return sha(registry.encode('utf-8'))


def manifest_sql(release, assets):
    values = ',\n'.join(f"  ('{release}','{path}','{digest}',{len(payload)})"
                       for path, (digest, payload) in assets.items())
    return ('insert into public.bibi_company_assets (package_sha,asset_path,gzip_sha,gzip_bytes) values\n'
            + values + '\non conflict do nothing;')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def publishable_key(key):
    if PUBLISHABLE.fullmatch(key):
        return True
    fields = key.split('.')
    if len(fields) != 3 or not all(re.fullmatch(r'[A-Za-z0-9_-]+', field) for field in fields):
        return False
    raw = fields[1]
    try:
        claims = json.loads(base64.urlsafe_b64decode(raw + '=' * (-len(raw) % 4)))
    except (ValueError, binascii.Error):
        return False
    return isinstance(claims, dict) and claims.get('role') == 'anon'


def upload_assets(release, assets, *, open_request=None):
    origin = os.environ.get('SUPABASE_URL', '')
    key = os.environ.get('SUPABASE_PUBLISHABLE_KEY', '')
    token = os.environ.get('BIBI_API_TOKEN', '')
    if origin not in (DB_ORIGIN, DB_ORIGIN + '/'):
        raise SeedError('Use the approved existing dashboard Supabase origin.')
    if not publishable_key(key) or not HEX.fullmatch(token):
        raise SeedError('Set valid dashboard Supabase publishable key and RPC token in the environment.')
    opener = open_request or build_opener(NoRedirect).open
    sent = 0
    for path, (_, payload) in assets.items():
        body = json.dumps(dict(p_token=token, p_release=release, p_path=path,
                               p_gzip_base64=base64.b64encode(payload).decode('ascii')),
                          separators=(',', ':')).encode('utf-8')
        request = Request(DB_ORIGIN + UPLOAD_ROUTE, data=body, method='POST',
                          headers={'apikey': key, 'Accept': 'application/json', 'Content-Type': 'application/json'})
        try:
            with opener(request, timeout=60) as response:
                if not 200 <= response.status < 300 or response.read(16).strip() != b'true':
                    raise SeedError(f'Upload stopped after {sent} completed assets.')
        except HTTPError as error:
            error.close()
            raise SeedError(f'Upload stopped after {sent} completed assets (HTTP {error.code}).') from None
        except (URLError, OSError):
            raise SeedError(f'Upload stopped after {sent} completed assets due to a connection error.') from None
        sent += 1
    return sent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument('--manifest-sql', action='store_true')
    actions.add_argument('--upload', action='store_true')
    parser.add_argument('--expected-release')
    args = parser.parse_args()
    try:
        assets = read_assets(args.archive)
        release = release_id(assets)
        if args.expected_release is not None and args.expected_release != release:
            raise SeedError('The private archive differs from the expected release.')
        if args.manifest_sql:
            print(manifest_sql(release, assets))
        else:
            print(f'Uploaded {upload_assets(release, assets)} assets.')
    except SeedError as error:
        print(error, file=sys.stderr)
        return 1
    except (OSError, EOFError, ValueError, tarfile.TarError, zlib.error):
        print('The private Sites archive could not be validated.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
