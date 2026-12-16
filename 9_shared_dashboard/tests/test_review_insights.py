import json
from pathlib import Path
import tempfile
import unittest

from test_daily_runner import RUNNER
import sys
sys.path.insert(0, str(RUNNER.parent))
from review_insights import build_review_insights


class ReviewInsightsTest(unittest.TestCase):
    def test_upload_origin_week_and_counts_use_final_labels_once_per_review(self):
        upload = '90000000-0000-0000-0000-000000000001'
        normalized = [dict(review_id=str(i), product_id='shrimp', product_name='새우', rating=5) for i in range(4)]
        data = dict(upload_id=upload, upload_at='2026-11-22T16:00:00+00:00')
        rows = [('#0', data), ('#1', data), ('#2', data), ('#3', {})]
        def unit(i, labels, excerpt='원문 근거', **extra):
            return json.dumps(dict(review_id=str(i), unit=excerpt, aspect_sentiments=labels, **extra))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'shrimp').mkdir()
            (root / 'shrimp/units.jsonl').write_text('\n'.join((
                unit(0, {'quantity':'NEG', 'quality':'NEG'}),
                unit(0, {'quantity':'NEG'}, '별도 크기 근거', quantity_subreasons=['size']),
                unit(0, {'quantity':'NEG'}, '같은 리뷰의 두 번째 크기 근거', quantity_subreasons=['size']),
                unit(1, {'quantity':'NEG'}, '중량이 부족합니다.'),
                unit(2, {'quantity':'POS'}), unit(3, {'quality':'NEG'}),
            )), encoding='utf-8')
            report = build_review_insights(rows, normalized, root, {'quantity','quality'})
        file, = report['files']
        self.assertEqual((file['reviews'], file['complaints']), (3,2))
        self.assertEqual([(t['aspect'], t['count'], t['high_rating']) for t in file['topics']],
                         [('quantity',2,2), ('quality',1,1)])
        self.assertEqual(file['topics'][0]['quantity_subreasons'], {'size':1,'weight':1})
        self.assertEqual(file['topics'][0]['examples'][0]['quantity_subreasons'], {'size':'별도 크기 근거'})
        self.assertEqual(report['weeks'][0]['start'], '2026-11-23')
        self.assertEqual(report['weeks'][0]['topics'], file['topics'])
