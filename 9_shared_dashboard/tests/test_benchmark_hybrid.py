"""Three-way benchmark checks with synthetic reviews and measured usage."""

import importlib.util
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis-worker"))


class HybridBenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec("benchmark_hybrid"), "Benchmark is not implemented")
        from benchmark_hybrid import BenchmarkError, compare

        self.compare = compare
        self.error = BenchmarkError
        self.sample, self.blind, self.labels, self.decisions = [], [], [], {
            "baseline": [], "hybrid": [], "claude": [],
        }

    def add(self, key, verdict):
        text = "PRIVATE_TASTE PRIVATE_BOX"
        left, right = text.split()
        units = [
            {"local_id": "U01", "start": 0, "end": len(left), "unit": left},
            {"local_id": "U02", "start": len(left) + 1, "end": len(text), "unit": right},
        ]
        first = dict(units[0], aspect="taste")
        wrong_span = dict(units[1], aspect="taste")
        self.sample.append({
            "audit_id": key, "raw_txt": text, "analysis_text": text, "product_name": "PRIVATE_PRODUCT",
            "review_id": key.lower(), "product_id": "1", "rating": 5,
        })
        self.blind.append({"audit_id": key, "raw_txt": text, "product_name": "PRIVATE_PRODUCT", "units": units})
        complaint = verdict == "complaint"
        self.labels.append({
            "audit_id": key, "verdict": verdict, "reasons": ["taste"] if complaint else [],
            "reason_evidence": {"taste": ["U01"]} if complaint else {}, "evidence_unit_ids": ["U01"],
        })
        for arm, evidence, usage in (
            ("baseline", [wrong_span] if complaint else [], (0, 0, 0)),
            ("hybrid", [first] if complaint else [], (1, 20, 5) if complaint else (0, 0, 0)),
            ("claude", [first] if complaint else [], (1, 20, 5)),
        ):
            self.decisions[arm].append({
                "audit_id": key, "candidate": [item["aspect"] for item in evidence], "evidence": evidence,
                "usage": dict(zip(("requests", "input_tokens", "output_tokens"), usage, strict=True)),
            })

    def test_scores_evidence_and_measured_usage_without_private_text(self):
        self.add("U001", "complaint")
        self.add("U002", "no_complaint")
        self.add("U003", "uncertain")
        summary = self.compare(self.sample, self.blind, self.labels, self.decisions)
        baseline, hybrid, claude = (summary["arms"][arm] for arm in ("baseline", "hybrid", "claude"))
        self.assertEqual(baseline["review"]["fn"], 0)
        self.assertEqual(baseline["reasons"]["missed"], 1)
        self.assertEqual(baseline["reasons"]["wrong_evidence"], 1)
        self.assertEqual(hybrid["reasons"]["supported"], 1)
        self.assertEqual(hybrid["usage"]["requests"], 1)
        self.assertEqual(claude["usage"]["requests"], 3)
        self.assertEqual(summary["hybrid_savings_vs_claude"]["input_tokens"], 40)
        self.assertNotIn("PRIVATE", json.dumps(summary))

    def test_missing_usage_stays_unmeasured(self):
        self.add("U001", "no_complaint")
        del self.decisions["hybrid"][0]["usage"]
        summary = self.compare(self.sample, self.blind, self.labels, self.decisions)
        self.assertIsNone(summary["arms"]["hybrid"]["usage"]["requests"])
        self.assertIsNone(summary["hybrid_savings_vs_claude"]["requests"])

    def test_tracks_provider_cache_reads_and_writes_for_live_usage(self):
        self.add("U001", "complaint")
        self.decisions["hybrid"][0]["usage"].update(cache_read_input_tokens=120, cache_creation_input_tokens=10)
        self.decisions["claude"][0]["usage"].update(cache_read_input_tokens=135, cache_creation_input_tokens=40)
        summary = self.compare(self.sample, self.blind, self.labels, self.decisions)
        self.assertEqual(summary["arms"]["hybrid"]["usage"]["cache_read_input_tokens"], 120)
        self.assertEqual(summary["arms"]["hybrid"]["usage"]["cache_creation_input_tokens"], 10)
        self.assertEqual(summary["hybrid_savings_vs_claude"]["cache_creation_input_tokens"], 30)
        self.assertEqual(summary["hybrid_savings_vs_claude"]["cache_read_input_tokens"], 15)

    def test_local_cache_reuse_does_not_imply_live_savings(self):
        self.add("U001", "no_complaint")
        self.decisions["hybrid"][0]["usage"]["cache_hits"] = 1
        summary = self.compare(self.sample, self.blind, self.labels, self.decisions)
        self.assertEqual(summary["arms"]["hybrid"]["usage"]["cache_hits"], 1)
        self.assertEqual(summary["arms"]["hybrid"]["usage"]["status"], "cache_only")
        self.assertEqual(summary["usage_comparison_status"], "local_cache_used")
        self.assertTrue(all(value is None for value in summary["hybrid_savings_vs_claude"].values()))

    def test_rejects_invalid_optional_usage(self):
        self.add("U001", "no_complaint")
        for field, value in (("cache_hits", True), ("cache_read_input_tokens", -1),
                             ("cache_creation_input_tokens", "10")):
            with self.subTest(field=field):
                usage = self.decisions["claude"][0]["usage"]
                usage[field] = value
                with self.assertRaisesRegex(self.error, "nonnegative integer"):
                    self.compare(self.sample, self.blind, self.labels, self.decisions)
                del usage[field]

    def test_misaligned_evidence_and_duplicate_reviews_fail_closed(self):
        self.add("U001", "complaint")
        original = self.decisions["hybrid"][0]["evidence"][0]["unit"]
        self.decisions["hybrid"][0]["evidence"][0]["unit"] = "invalid"
        with self.assertRaisesRegex(self.error, "offsets"):
            self.compare(self.sample, self.blind, self.labels, self.decisions)
        self.decisions["hybrid"][0]["evidence"][0]["unit"] = original
        self.decisions["claude"].append(self.decisions["claude"][0])
        with self.assertRaisesRegex(self.error, "duplicate"):
            self.compare(self.sample, self.blind, self.labels, self.decisions)

    def test_only_an_explicit_adapter_gets_unlabelled_inference_rows(self):
        from benchmark_hybrid import main

        self.add("U001", "complaint")
        self.sample[0]["cohort"] = "PRIVATE_SELECTION"
        calls = []

        def fake_adapter(arm, reviews, *, repo_path, cache_path):
            calls.append(arm)
            self.assertNotIn("cohort", reviews[0])
            self.assertNotIn("verdict", reviews[0])
            self.assertNotIn("reason_evidence", reviews[0])
            self.assertEqual(reviews[0]["raw_txt"], self.sample[0]["raw_txt"])
            return self.decisions[arm]

        with TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as temp:
            folder = Path(temp)

            def write(name, rows):
                path = folder / name
                path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
                return str(path)

            path = folder / "summary.json"
            cli = ["--sample", write("sample", self.sample), "--blind", write("blind", self.blind),
                   "--labels", write("labels", self.labels), "--baseline", write("baseline", self.decisions["baseline"]),
                   "--cache", temp, "--repo", temp, "--summary", str(path)]
            with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "fake-key-for-tests", "BIBI_CLAUDE_MODEL": "fake-model"}):
                with patch.dict(sys.modules, {"hybrid_benchmark_adapter": SimpleNamespace(run=fake_adapter)}):
                    self.assertEqual(main(cli), 2)
                    self.assertEqual(calls, [])
                    self.assertFalse(path.exists())
                    self.assertEqual(main([*cli, "--run-adapter"]), 0)
            self.assertEqual(calls, ["hybrid", "claude"])
            self.assertNotIn("PRIVATE", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
