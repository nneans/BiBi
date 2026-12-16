import gzip
from importlib import import_module
import json
from pathlib import Path
import sys
import tempfile
import unittest
from datetime import date
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
stars = import_module('build-star-keyword-history')
old = import_module('build-keyword-history')
seed = import_module('seed-keyword-history')


class StarHistoryTest(unittest.TestCase):
    def test_each_rating_uses_the_same_rules_and_unique_review_membership(self):
        words = ['할인', '세일', '안주', '술안주', '비린내']
        groups = stars.star_dictionary([g.record() for g in old.group_dictionary(words, [])])
        match = stars.star_classifier(groups)
        key = {g['number']: g['label'] for g in groups}
        self.assertEqual({key[t] for t in match('할인 세일 할인 술안주 안주.')}, {'할인·세일', '안주·술안주'})
        self.assertEqual(len(match('신선하고 싱싱해요. 크기가 작고 사이즈가 아쉬워요.')), 2)
        self.assertIn('비린내·비리다', [key[t] for t in match('비린내는 없어요')])

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            base_dir, star_dir = path/'base', path/'new'
            base_dir.mkdir()
            star_dir.mkdir()
            texts = ['포장 포장지 할인', '세일 세일', '그저 그래요', '할인 세일 할인', '할인']
            ratings = [1, 2, 3, 4, 5]
            rows = [(str(i), 'a', date(2026, 11, 2), r, text)
                    for i, (r, text) in enumerate(zip(ratings, texts), 1)]
            agg = {'total': 5, 'start': '2026-11-02', 'cats':['새우'], 'posV':words, 'negV':[],
                   'prods':[{'id':'a', 'name':'시험', 'cat':'새우', 'd':[0], 'n':[5]}]}
            old.build(rows, agg, base_dir, expected_review_count=5, chunk_rows=2)
            summary = stars.build(iter(rows), base_dir, star_dir, count=5)
            self.assertEqual(summary['ratings'], [1,1,1,1,1])
            self.assertEqual(summary['size'], [0]*5)
            self.assertEqual(summary['matching_ratings'], [1,1,0,1,1])
            records = [r for batch in sorted(star_dir.glob('*.json.gz')) for r in json.loads(gzip.decompress(batch.read_bytes()))]
            self.assertIsNone(records[0][2])  # legacy 1-star record already has this text for packaging
            self.assertEqual(records[3][2], texts[3])
            self.assertEqual(records[2][1:], [[],None])
            self.assertEqual(len(records[3][1]), 1)
            self.assertIsNone(records[4][2])
            self.assertEqual(summary['new_bodies'], 2)

    def test_changed_original_with_identical_id_is_rejected(self):
        row = ('1','p',date(2026,11,3),5,'포장이 좋아요.')
        with self.assertRaisesRegex(ValueError,'original'):
            stars.checked_row(row, ['1','p','2026-11-03',5,'원문이 달라요.',[1]])

    def test_star_seed_selects_a_separate_rpc_and_pins_the_reference_history(self):
        base, digest = '1'*64, '2'*64
        manifest = {'count':1, 'base':base, 'groups':[], 'chunks':[[0,1,'a'*64]]}
        calls = []
        def rpc(name, **params):
            calls.append((name,params))
            return {'processed':0, 'next_cursor':None} if name == 'backfill' else True
        with (patch.object(seed, 'read_manifest', return_value=manifest) as read,
              patch.object(seed, 'company_connection', return_value=rpc) as connect,
              patch.object(seed, 'chunk_payload', return_value='[]')):
            seed.seed(Path('synthetic'), digest, 1, all_ratings=True)
        read.assert_called_once_with(Path('synthetic'), digest, all_ratings=True)
        connect.assert_called_once_with(all_ratings=True)
        self.assertEqual([name for name,_ in calls], ['begin_import','put_import','backfill','publish_import'])
        self.assertEqual(calls[0][1]['p_base'], base)
        self.assertNotIn('p_products', calls[0][1])


if __name__ == '__main__':
    unittest.main()
