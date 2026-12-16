from pathlib import Path
import json
import os
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis-worker"))
from production_hybrid import build_preprocessed, build_subscription_preprocessed, install_annotation_hook, review_key, text_hash
from pipeline import _filter_shadow_candidates, _shadow_upload_candidates, normalize_uploads, write_json


class ProductionHookTests(unittest.TestCase):
    def unit(self, text, start, end, labels, **details):
        return dict(product_id="p1", review_id="r1", voice="v1", unit_id="u" + str(start),
                    analysis_text=text, start=start, end=end, unit=text[start:end], offset_basis="analysis_text",
                    aspect_sentiments=labels, aspects=list(labels), opinions=[dict(aspect=k, sentiment=v) for k,v in labels.items()],
                    **details)

    def test_verified_audit_replaces_only_wrong_negative_and_requires_exact_text(self):
        text = "가격은 괜찮고 아이스팩이 터졌어요"
        row = self.unit(text, 0, len(text), {"price": "POS", "delivery": "NEG"})
        plan = {review_key("p1", "r1", text): dict(analysis_hash=text_hash(text), evidence=[
            dict(aspect="packaging", start=0, end=len(text))])}
        analyzer = SimpleNamespace(annotate_units=lambda rows, model: rows)
        install_annotation_hook(analyzer, {}, plan)
        result = analyzer.annotate_units([row], None)[0]
        self.assertEqual(result["aspect_sentiments"], {"price": "POS", "delivery": "NONE", "packaging": "NEG"})
        self.assertEqual(row["aspect_sentiments"]["delivery"], "NEG")
        self.assertEqual(result["review_update_source"], "audited_review")
        changed = self.unit(text + ".", 0, len(text)+1, {"delivery": "NEG"})
        self.assertEqual(analyzer.annotate_units([changed], None), [changed])

    def test_claude_scope_adds_only_a_local_model_supported_anchor(self):
        text = "배송은 좋았어요. 해동하니 중량이 너무 부족해요"
        start = text.index("해동")
        a = self.unit(text, 0, start-1, {"delivery": "POS"})
        b = self.unit(text, start, len(text), {}, aspect_scores={"quantity": .45},
                      aspect_sentiment_scores={"quantity": {"NEG": .31}})
        prepared = {"r1": dict(analysis_hash=text_hash(text), provider_model="claude-test",
                               spans=[[0, start-1], [start, len(text)]],
                               events=[dict(unit=2, context=[1], scope="own", polarity="negative")])}
        calls = []
        def annotate(rows, model):
            calls.append([x["unit"] for x in rows])
            if len(rows) == 2:
                return rows
            return [dict(aspect_sentiments={"quantity": "NEG", "quality": "NEG"})]
        analyzer = SimpleNamespace(annotate_units=annotate)
        install_annotation_hook(analyzer, prepared, {})
        result = analyzer.annotate_units([a, b], SimpleNamespace(info={"aspect_threshold": .5}))
        self.assertEqual(calls, [[a["unit"], b["unit"]], [text]])
        self.assertEqual(result[0]["aspect_sentiments"], {"delivery": "POS"})
        self.assertEqual(result[1]["aspect_sentiments"], {"quantity": "NEG"})
        self.assertEqual(result[1]["review_update_source"], "claude_context_lora")

    def test_verified_noncomplaint_preserves_positive_opinions(self):
        text = "다른 곳에서 샀을 땐 별로였지만 여기는 좋습니다"
        row = self.unit(text, 0, len(text), {"taste": "NEG", "quality": "POS"})
        analyzer = SimpleNamespace(annotate_units=lambda rows, model: rows)
        install_annotation_hook(analyzer, {}, {review_key("p1", "r1", text): {
            "analysis_hash": text_hash(text), "evidence": []}})
        result = analyzer.annotate_units([row], None)[0]
        self.assertEqual(result["aspect_sentiments"], {"taste": "NONE", "quality": "POS"})

    def test_latest_success_is_used_for_first_production_activation(self):
        def review(rid, raw):
            return (f"#{rid}", dict(review_id=rid, pid="p1", name="새우", t=1792141200000, r=4, raw_txt=raw))
        past = review("past", "이전 게시본 본문")
        arrived = review("arrived", "이번에 추가한 본문")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_json(root / "daily-success.json",
                       dict(revision=3, run_id="0bfea488-6227-40cb-ae49-110fb7c9621f"))
            write_json(root / "inputs/3.json", dict(revision=3, rows=[past]))
            with patch.dict(os.environ, {"BIBI_HYBRID_MODE": "claude-production", "BIBI_HYBRID_EPOCH": "fixture"}):
                result = _shadow_upload_candidates(root / "pipeline", [past, arrived], normalize_uploads([past, arrived]))
        self.assertEqual(result, {"p1": {"arrived": text_hash(arrived[1]["raw_txt"])}})

    def test_new_followup_can_be_preprocessed_without_sending_its_historical_parent(self):
        past = dict(product_id="p1", review_id="past", related_review_id="", review_text_raw="기존 구매",
                    analysis_text="기존 구매")
        followup = dict(product_id="p1", review_id="fresh", related_review_id="past", review_text_raw="새 후기",
                        analysis_text="새 후기")
        policy = {"p1": {"past": text_hash("기존 구매"), "fresh": text_hash("새 후기")}}
        chosen = _filter_shadow_candidates(policy, [past], [past, followup], allow_new_followups=True)
        self.assertEqual(chosen, {"p1": {"fresh": text_hash("새 후기")}})

    def test_prephase_masks_identifiers_and_can_reuse_exact_evidence_without_api(self):
        text = "포장 불량입니다 010-1234-5678"
        approved = {"p1": {"r1": text_hash(text)}}
        row = dict(analysis_text=text, product_name="새우", rating=2)
        fake_modules = {
            "bibi_reviews.units": SimpleNamespace(units=lambda kiwi, value, split: [(0, len(value))]),
            "kiwipiepy": SimpleNamespace(Kiwi=lambda **kwargs: object()),
        }
        calls = []
        def fake_extract(payload, classify, title):
            calls.append((payload, classify, title))
            return [dict(unit=1, context=[], scope="own", polarity="negative")], {"requests": 1}, "completed"
        session = SimpleNamespace(provider=SimpleNamespace(model="claude-test"), _extract=fake_extract)
        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, fake_modules), \
                patch("production_hybrid._candidate_rows", return_value=[("p1", "r1", row)]), \
                patch("production_hybrid.from_environment", side_effect=[session, None]):
            root = Path(directory)
            first = build_preprocessed(root, root / "cache", approved)
            second = build_preprocessed(root, root / "cache", approved)
        self.assertEqual(first, second)
        self.assertEqual(len(calls), 1)
        self.assertNotIn("010-1234-5678", str(calls))
        self.assertNotIn("r1", str(calls))
        self.assertEqual(first["p1"]["r1"]["events"][0]["unit"], 1)

    def test_subscription_prephase_connects_masked_file_to_local_evidence(self):
        text = "포장 불량입니다 010-1234-5678"
        approved = {"product-identifier": {"review-identifier": text_hash(text), "old": text_hash(text + ".")}}
        fresh = dict(analysis_text=text, product_name="새우", rating=2)
        old = dict(fresh, analysis_text=text + ".")
        fake_modules = {
            "bibi_reviews.units": SimpleNamespace(units=lambda kiwi, value, split: [(0, len(value))]),
            "kiwipiepy": SimpleNamespace(Kiwi=lambda **kwargs: object()),
        }
        rows = [("product-identifier", "review-identifier", fresh), ("product-identifier", "old", old)]
        published = [{"review_id": "old", "text_hash": text_hash(text + ".")}]
        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, fake_modules), \
                patch("production_hybrid._candidate_rows", return_value=rows), \
                patch("pipeline._published_uploads", return_value=published), \
                patch("production_hybrid.from_environment", side_effect=AssertionError("API is forbidden")):
            root = Path(directory)
            exchange = root / "exchange"
            with patch.dict(os.environ, {"BIBI_SUBSCRIPTION_EXCHANGE_DIR": str(exchange)}):
                self.assertEqual(build_subscription_preprocessed(root, root / "hybrid", approved), ({}, True))
                exported = (exchange / "claude-input.json").read_text(encoding="utf-8")
                self.assertNotIn("010-1234-5678", exported)
                self.assertNotIn("product-identifier", exported)
                self.assertNotIn("review-identifier", exported)
                request = json.loads(exported)
                self.assertEqual(len(request["reviews"]), 1)
                event = dict(unit=1, context=[], scope="own", polarity="negative")
                write_json(exchange / "claude-output.json", dict(
                    schema=1, batch_id=request["batch_id"],
                    reviews=[dict(alias=request["reviews"][0]["alias"], events=[event])],
                ))
                result, waiting = build_subscription_preprocessed(root, root / "hybrid", approved)
                self.assertFalse(waiting)
                self.assertEqual(result["product-identifier"]["review-identifier"]["events"], [event])
                self.assertNotIn("old", result["product-identifier"])


if __name__ == "__main__":
    unittest.main()
