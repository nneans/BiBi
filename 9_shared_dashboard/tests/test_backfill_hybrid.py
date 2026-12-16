"""Offline routing, quota sharing and restart contracts for historical reviews."""

from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


WORKER = Path(__file__).resolve().parents[1] / "analysis-worker"
sys.path.insert(0, str(WORKER))
from backfill_hybrid import BackfillState, _same_model_products, plan_product, process_batch
from claude_client import ClaudeError
from hybrid_preprocess import HybridSession, LocalRequests, SEOUL
from types import SimpleNamespace


PRODUCT_ID = "fixture-product"
METADATA = {"revision": 12, "checkpoint_id": "fixture-checkpoint"}


class LocalModel:
    checkpoint_id = METADATA["checkpoint_id"]
    info = {"aspect_threshold": .5}


class FakeProvider:
    model = "fixture-provider"

    def __init__(self, *, fail_first=False):
        self.calls = []
        self.fail_first = fail_first

    def extract(self, units, *, classify, product_hint=None):
        self.calls.append(tuple(unit["text"] for unit in units))
        if self.fail_first and len(self.calls) == 1:
            raise ClaudeError("timeout")
        return [], {"input_tokens": 80, "output_tokens": 8}


def review(review_id, text, rating):
    return {
        "review_id": review_id,
        "product_id": PRODUCT_ID,
        "product_name": "냉동 순살 생선 1kg",
        "analysis_text": text,
        "review_text_raw": text,
        "created_at": "2025-03-01T09:00:00+09:00",
        "purchase_id": review_id,
        "rating": rating,
    }


def segments(text):
    offset = 0
    for line in text.splitlines(keepends=True):
        end = offset + len(line.rstrip("\n"))
        if end > offset:
            yield offset, end
        offset += len(line)


def review_fixture():
    first = review("first", "배송은 빨랐어요\n막상 저울에 올려 보니 양이 부족했어요", 2)
    second = review("second", "포장 상자 안으로 물이 샜어요", 1)
    clear = review("clear", "맛있게 잘 먹었어요", 5)
    text = first["analysis_text"]
    start = text.index("\n") + 1
    # The baseline kept the complaint unit but filtered out the first unit.
    annotated = [
        {"review_id": first["review_id"], "analysis_text": text, "checkpoint_id": LocalModel.checkpoint_id,
         "unit": text[start:], "start": start, "end": len(text),
         "aspect_sentiments": {"quantity": "NEG"}, "aspect_scores": {"quantity": .78}},
    ]
    return [first, second, clear], annotated


def no_local_windows(*args):
    raise AssertionError("No negative Claude events in this fixture")


class BackfillHybridTest(unittest.TestCase):
    def test_only_old_checkpoint_products_are_reclassified(self):
        reviews, annotated = review_fixture()
        current = {"review_id": "current"}
        metadata = dict(METADATA, product_checkpoints={"p-current": LocalModel.checkpoint_id, "p-old": "older"})
        classify = SimpleNamespace(
            product_names=lambda pid: {"목록의 원래 상품명"}, units_of=lambda rows, names: rows,
            annotate_units=lambda rows, model: annotated,
        )
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as folder:
            current_path = Path(folder) / "current.jsonl"
            current_path.write_text('{"review_id":"current"}\n', encoding="utf-8")
            products = [("p-current", [], current_path), ("p-old", reviews, current_path)]
            with patch("hybrid_benchmark_adapter.runtime", return_value=(classify, LocalModel())) as runtime:
                found = list(_same_model_products(metadata, products, Path(folder)))
        self.assertEqual(found, [("p-current", [], [current]), ("p-old", reviews, annotated)])
        runtime.assert_called_once()

    def test_rejects_different_claude_model_before_spending_more(self):
        reviews, annotated = review_fixture()
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as folder:
            cache = Path(folder)
            state = BackfillState(cache / "progress.sqlite3")
            state.plan(METADATA, [(PRODUCT_ID, reviews, annotated)], segments)
            existing = FakeProvider()
            process_batch(state, HybridSession(existing, LocalRequests(cache, 5)),
                          LocalModel(), no_local_windows, max_reviews=1)
            different = FakeProvider()
            different.model = "different-claude"
            with self.assertRaisesRegex(ValueError, "model registered"):
                process_batch(state, HybridSession(different, LocalRequests(cache, 5)),
                              LocalModel(), no_local_windows, max_reviews=1)
            self.assertEqual(len(different.calls), 0)

    def test_plan_preserves_model_units_and_routes_only_eligible_reviews(self):
        reviews, annotated = review_fixture()
        planned = {
            row["review_id"]: (units, reason)
            for row, units, reason in plan_product(PRODUCT_ID, reviews, annotated, segments)
        }
        self.assertEqual(set(planned), {"first", "second", "clear"})
        first_units, first_reason = planned["first"]
        self.assertEqual(first_reason, "low_rating")
        self.assertEqual([item["unit"] for item in first_units], reviews[0]["analysis_text"].splitlines())
        self.assertEqual(first_units[0]["aspect_sentiments"], {})
        self.assertEqual(first_units[1]["aspect_scores"], {"quantity": .78})
        self.assertEqual(planned["second"][1], "low_rating")
        self.assertIsNone(planned["clear"][1])

    def test_same_day_resume_preserves_paid_budget_and_next_day_finishes_pending(self):
        reviews, annotated = review_fixture()
        provider = FakeProvider()
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory, patch("hybrid_preprocess.datetime") as clock:
            cache = Path(directory)
            state_path = cache / "progress.sqlite3"
            state = BackfillState(state_path)
            state.plan(METADATA, [(PRODUCT_ID, reviews, annotated)], segments)
            first_day = datetime(2026, 1, 23, 23, 59, tzinfo=SEOUL)
            next_day = datetime(2026, 1, 24, 0, 1, tzinfo=SEOUL)

            for when, expected_completed in [(first_day, 1), (first_day, 1), (next_day, 2), (next_day, 2)]:
                with self.subTest(when=when, expected_completed=expected_completed):
                    clock.now.return_value = when
                    state = BackfillState(state_path)
                    session = HybridSession(provider, LocalRequests(cache, daily_calls=1))
                    process_batch(state, session, LocalModel(), no_local_windows, max_reviews=10)
                    summary = state.summary()
                    self.assertEqual((summary["total"], summary["eligible"]), (3, 2))
                    self.assertEqual((summary["completed"], summary["remaining"]),
                                     (expected_completed, 2 - expected_completed))
                    self.assertEqual(summary["usage"]["requests"], expected_completed)
                    self.assertEqual(len(provider.calls), expected_completed)
            self.assertEqual(len(set(provider.calls)), 2)

    def test_provider_failure_leaves_review_pending_for_retry(self):
        reviews, annotated = review_fixture()
        provider = FakeProvider(fail_first=True)
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            cache = Path(directory)
            state_path = cache / "progress.sqlite3"
            state = BackfillState(state_path)
            state.plan(METADATA, [(PRODUCT_ID, reviews, annotated)], segments)
            session = HybridSession(provider, LocalRequests(cache, daily_calls=3))
            failed = process_batch(state, session, LocalModel(), no_local_windows, max_reviews=10)
            self.assertEqual(failed["run_status"], "provider_error")
            self.assertEqual(len(provider.calls), 1)
            self.assertEqual((state.summary()["completed"], state.summary()["remaining"]), (0, 2))

            state = BackfillState(state_path)
            session = HybridSession(provider, LocalRequests(cache, daily_calls=3))
            process_batch(state, session, LocalModel(), no_local_windows, max_reviews=10)
            self.assertEqual(len(provider.calls), 3)
            self.assertIn(provider.calls[0], provider.calls[1:])
            self.assertEqual((state.summary()["completed"], state.summary()["remaining"]), (2, 0))

    def test_previously_cached_provider_response_completes_without_a_second_call(self):
        reviews, annotated = review_fixture()
        provider = FakeProvider()
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            cache = Path(directory)
            state_path = cache / "progress.sqlite3"
            state = BackfillState(state_path)
            state.plan(METADATA, [(PRODUCT_ID, reviews[:1], annotated)], segments)
            row, units, _ = next(iter(plan_product(PRODUCT_ID, reviews[:1], annotated, segments)))
            # Simulate interruption after a successful API response and before the backfill record was completed.
            session = HybridSession(provider, LocalRequests(cache, daily_calls=1))
            saved = session.review(row["analysis_text"], units, LocalModel(), no_local_windows,
                                   rating=row["rating"], product_name=row["product_name"])
            self.assertEqual(saved["status"], "completed")

            state = BackfillState(state_path)
            session = HybridSession(provider, LocalRequests(cache, daily_calls=1))
            process_batch(state, session, LocalModel(), no_local_windows, max_reviews=1)
            summary = state.summary()
            self.assertEqual((summary["completed"], summary["remaining"]), (1, 0))
            self.assertEqual(summary["usage"]["cache_hits"], 1)
            self.assertEqual(summary["usage"]["requests"], 0)
            self.assertEqual(len(provider.calls), 1)

    def test_rejects_different_local_checkpoint_before_reserving_a_call(self):
        reviews, annotated = review_fixture()
        provider = FakeProvider()
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            cache = Path(directory)
            state = BackfillState(cache / "progress.sqlite3")
            state.plan(METADATA, [(PRODUCT_ID, reviews, annotated)], segments)
            model = LocalModel()
            model.checkpoint_id = "different-checkpoint"
            session = HybridSession(provider, LocalRequests(cache, daily_calls=1))
            with self.assertRaisesRegex(ValueError, "checkpoint"):
                process_batch(state, session, model, no_local_windows, max_reviews=10)
            self.assertFalse(provider.calls)
            self.assertEqual(state.summary()["completed"], 0)


if __name__ == "__main__":
    unittest.main()
