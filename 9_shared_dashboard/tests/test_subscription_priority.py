"""Keep the small Claude packet focused on evidence before the local model runs."""

import json
from pathlib import Path
import sys
import tempfile
import unittest


WORKER = Path(__file__).resolve().parents[1] / "analysis-worker"
sys.path.insert(0, str(WORKER))

from hybrid_preprocess import supplied_units, subscription_priority
from production_hybrid import text_hash
from subscription_exchange import prepare_exchange


def priority(text, score):
    return subscription_priority(text, supplied_units(text, (), [(0, len(text))]), score)


def candidate(rid, text, score):
    return {
        "pid": "product",
        "rid": rid,
        "text_hash": text_hash(text),
        "analysis_hash": text_hash(text),
        "spans": [[0, len(text)]],
        "payload": {"units": [{"id": 1, "text": text}]},
        "priority": priority(text, score),
    }


class SubscriptionPriorityTest(unittest.TestCase):
    def test_concrete_complaint_in_glowing_review_is_a_candidate(self):
        complaint = priority("맛은 최고예요. 배송이 이틀 지연됐어요.", 5)
        generic = priority("제 기대와 좀 달랐습니다.", 2)
        self.assertIsInstance(complaint, int)
        self.assertLess(complaint, generic)
        self.assertIsNone(priority("맛있어요. 또 주문할게요.", 5))

    def test_multiple_signals_and_length_limit(self):
        multiple = priority("포장 상자가 터졌고 배송이 지연됐어요.", 4)
        single = priority("배송이 지연됐어요.", 4)
        self.assertLess(multiple, single)
        self.assertIsNone(priority("배송이 지연됐어요. " * 200, 4))

    def test_packet_uses_priority_without_disclosing_it_or_replacing_pending(self):
        low = candidate("000", "제 기대와 좀 달랐습니다.", 2)
        high = candidate("999", "맛은 최고예요. 배송이 이틀 지연됐어요.", 5)
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            path = Path(directory)
            _, waiting = prepare_exchange(path, [low, high], max_reviews=1)
            self.assertTrue(waiting)
            request_path = path / "claude-input.json"
            request = json.loads(request_path.read_text(encoding="utf-8"))
            self.assertEqual(request["reviews"], [{"alias": "R001", **high["payload"]}])
            self.assertNotIn("priority", request_path.read_text(encoding="utf-8").split('"reviews"', 1)[1])
            prepare_exchange(path, [dict(low, priority=0), high], max_reviews=1)
            self.assertEqual(request, json.loads(request_path.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
