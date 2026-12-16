import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'analysis-worker'))
import retrain_driver as training


def page(ids, offset, size):
    selected = ids[offset:offset+size]
    snapshot = dict(revision=9, generation=1, processed_revision=3)
    pairs, decisions = [], []
    for uid in selected:
        raw = '상품 설명과 달랐습니다.'
        pairs.append(['#'+uid, dict(raw_txt=raw, pid='p1', review_id=uid)])
        decisions.append(dict(id=uid, product_id='p1', review_id=uid,
                              source_text_sha256=hashlib.sha256(raw.encode()).hexdigest()))
    return dict(snapshot, schema=1, snapshot=snapshot, count=len(ids), unresolved_count=0,
                corrections_sha256=training.correction_digest(ids), rows=pairs, corrections=decisions,
                next_cursor=selected[-1] if offset + size < len(ids) else None)


class TrainingExportTest(unittest.TestCase):
    ids = ['00000000-0000-0000-0000-000000000001','00000000-0000-0000-0000-000000000002']

    def test_export_restarts_as_one_snapshot_and_trainer_has_no_access_token(self):
        first, last = page(self.ids, 0, 1), page(self.ids, 1, 1)
        api = Mock()
        api.post.side_effect = [first, training.LeaseLost(), first, last]
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {'BIBI_WORKER_TOKEN':'fixture'}), \
                patch.object(training.subprocess, 'run', return_value=Mock(returncode=0)) as fit:
            cfg = dict(cache_dir=temp, repo_path=str(Path(temp) / 'source'))
            self.assertEqual(training.run(cfg, api, 'fit'), 0)
            self.assertEqual(api.post.call_args_list[2].args, ('training-examples', {}))
            cmd = fit.call_args.args[0]
            exported = json.loads(Path(cmd[cmd.index('--review-corrections')+1]).read_text(encoding='utf-8'))
            self.assertEqual([row['id'] for row in exported['corrections']], self.ids)
            self.assertNotIn('BIBI_WORKER_TOKEN', fit.call_args.kwargs['env'])

    def test_corrupt_source_truncated_or_duplicate_page_is_rejected(self):
        for which in ('source','truncated','duplicate'):
            with self.subTest(which=which):
                first, last = page(self.ids, 0, 1), page(self.ids, 1, 1)
                if which == 'source':
                    last['rows'][0][1]['raw_txt'] = 'changed'
                elif which == 'truncated':
                    first['next_cursor'] = None
                else:
                    last = first
                api = Mock()
                api.post.side_effect = [first,last]
                with self.assertRaises(training.WorkerError):
                    training.fetch_snapshot(api)

    def test_no_confirmations_skips_training(self):
        api = Mock()
        api.post.return_value = page([],0,1)
        with patch.object(training.subprocess,'run') as fit:
            self.assertEqual(training.run({}, api, 'fit'), 0)
            fit.assert_not_called()
