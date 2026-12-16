"""Company asset import checks using only synthetic data and a stub transport."""

import base64
import gzip
import io
import json
from pathlib import Path
import runpy
import tarfile
import tempfile
import unittest
from unittest.mock import patch


seed = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts' / 'seed-company-assets.py'))


def stub_manifest():
    paths = seed['CORE'] | {'/fl/s00.json', '/m/s00.json', '/mk/s00.json'}
    return {name: {'type': seed['MIME'][Path(name).suffix], 'body': base64.b64encode(gzip.compress(
        b'{"order":["fixture"],"shard":{"fixture":0}}' if name == '/asp.json' else b'private fixture',
        mtime=0)).decode()} for name in paths}


def save_archive(archive, rows, *, duplicate=False, baseline=None):
    value = ('const ASSETS = ' + json.dumps(rows) + ';\n' +
             'const baselineIndexAsset = ' + json.dumps(baseline) + ';\n').encode()
    with tarfile.open(archive, mode='w:gz') as tar:
        names = [seed['SOURCE'], './' + seed['SOURCE']] if duplicate else [seed['SOURCE']]
        for name in names:
            member = tarfile.TarInfo(name)
            member.size = len(value)
            tar.addfile(member, io.BytesIO(value))


class SourceTests(unittest.TestCase):
    def test_manifest_enrolls_only_digests_sizes_and_approved_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / 'private.tar.gz'
            save_archive(archive, stub_manifest())
            assets = seed['read_assets'](archive)
            release = seed['release_id'](assets)
            text = seed['manifest_sql'](release, assets)
            self.assertEqual(len(assets), 11)
            self.assertEqual(text.count(release), 11)
            self.assertNotIn('private fixture', text)
            self.assertTrue(all(base64.b64encode(row[1]).decode() not in text for row in assets.values()))
            self.assertEqual(release, seed['release_id'](dict(reversed(list(assets.items())))))

    def test_archive_rejects_unapproved_names_and_duplicate_source(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / 'private.tar.gz'
            values = stub_manifest()
            values['/../export.json'] = values['/asp.json']
            save_archive(archive, values)
            with self.assertRaisesRegex(seed['SeedError'], 'unapproved asset path'):
                seed['read_assets'](archive)
            save_archive(archive, stub_manifest(), duplicate=True)
            with self.assertRaisesRegex(seed['SeedError'], 'one regular'):
                seed['read_assets'](archive)
            save_archive(archive, stub_manifest(), baseline={'fixture': 'private index'})
            with self.assertRaisesRegex(seed['SeedError'], 'private baseline index'):
                seed['read_assets'](archive)


class Response(io.BytesIO):
    status = 200


class UploadTests(unittest.TestCase):
    def test_payload_targets_existing_database_with_matching_bytes(self):
        raw = gzip.compress(b'private fixture', mtime=0)
        assets = {'/index.html': (seed['sha'](raw), raw)}
        release = seed['release_id'](assets)
        requests = []

        def fake(request, timeout):
            requests.append(request)
            return Response(b'true')

        env = {'SUPABASE_URL': seed['DB_ORIGIN'], 'SUPABASE_PUBLISHABLE_KEY': 'sb_publishable_fixture',
               'BIBI_API_TOKEN': 'a' * 64}
        with patch.dict('os.environ', env, clear=True):
            self.assertEqual(seed['upload_assets'](release, assets, open_request=fake), 1)
        self.assertEqual(requests[0].full_url, seed['DB_ORIGIN'] + seed['UPLOAD_ROUTE'])
        body = json.loads(requests[0].data)
        self.assertEqual(body['p_release'], release)
        self.assertEqual(base64.b64decode(body['p_gzip_base64']), raw)
        self.assertEqual(body['p_path'], '/index.html')

    def test_bad_origin_privileged_key_and_non_ack_fail_closed(self):
        fixture = {'/index.html': ('a' * 64, b'fixture')}
        legacy_claims = base64.urlsafe_b64encode(b'{"role":"service_role"}').decode().rstrip('=')
        for origin, key, reason in [
            ('https://elsewhere.example', 'sb_publishable_fixture', 'approved existing'),
            (seed['DB_ORIGIN'], 'sb_secret_fixture', 'publishable key'),
            (seed['DB_ORIGIN'], f'header.{legacy_claims}.signature', 'publishable key'),
        ]:
            with patch.dict('os.environ', {'SUPABASE_URL': origin, 'SUPABASE_PUBLISHABLE_KEY': key,
                                           'BIBI_API_TOKEN': 'a' * 64}, clear=True):
                with self.assertRaisesRegex(seed['SeedError'], reason):
                    seed['upload_assets']('b' * 64, fixture, open_request=self.fail)
        with patch.dict('os.environ', {'SUPABASE_URL': seed['DB_ORIGIN'],
                                       'SUPABASE_PUBLISHABLE_KEY': 'sb_publishable_fixture',
                                       'BIBI_API_TOKEN': 'a' * 64}, clear=True):
            with self.assertRaisesRegex(seed['SeedError'], 'after 0 completed assets'):
                seed['upload_assets']('b' * 64, fixture, open_request=lambda *_, **__: Response(b'false'))


if __name__ == '__main__':
    unittest.main()
