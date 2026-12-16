"""Messages request and validation tests with injected, offline transport."""

import io
import json
from pathlib import Path
import sys
import unittest
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis-worker"))
from claude_client import ClaudeClient, ClaudeError, MAX_OUTPUT_TOKENS


UNITS = [
    {"id": 9, "text": "배송은 빨랐는데"},
    {"id": 100, "text": "포장이 터지고 새우가 전부 녹았어요"},
    {"id": 5, "text": "아이스박스 안에 물이 가득했어요"},
    {"id": 27, "text": "나머지는 잘 도착했어요"},
]
USAGE = {
    "input_tokens": 175,
    "output_tokens": 37,
    "cache_read_input_tokens": 291,
    "cache_creation_input_tokens": 41,
}


def message(events, *, stop="end_turn", usage=USAGE):
    return json.dumps({
        "content": [{"type": "text", "text": json.dumps({"events": events})}],
        "stop_reason": stop,
        "usage": usage,
    }).encode("utf-8")


def negative(**changes):
    return {"unit": 100, "context": [9], "scope": "own", "polarity": "negative", **changes}


class ClaudeClientTest(unittest.TestCase):
    def test_classification_uses_fixed_api_schema_and_keeps_mixed_reasons(self):
        packaging = negative(context=[9, 5], aspect="packaging")
        quality = negative(aspect="quality")
        captured = []

        def post(request, *, timeout):
            captured.append((request, timeout))
            duplicate = dict(packaging, context=[5, 9])
            return message([packaging, quality, duplicate])

        units = [dict(UNITS[0], source_review_id="never send this"), *UNITS[1:]]
        client = ClaudeClient("fixture-key", "fixture-model", transport=post, timeout=12)
        self.assertEqual(client.extract(units, classify=True), ([packaging, quality], USAGE))
        self.assertEqual(len(captured), 1)
        request, timeout = captured[0]
        self.assertEqual(timeout, 12)
        self.assertEqual(request.full_url, "https://api.anthropic.com/v1/messages")
        self.assertEqual(request.get_method(), "POST")
        headers = {key.lower(): value for key, value in request.header_items()}
        self.assertEqual(headers["x-api-key"], "fixture-key")
        self.assertEqual(headers["anthropic-version"], "2023-06-01")
        self.assertEqual(headers["content-type"], "application/json")
        data = json.loads(request.data)
        self.assertEqual(data["model"], "fixture-model")
        self.assertEqual(data["max_tokens"], MAX_OUTPUT_TOKENS)
        self.assertEqual(json.loads(data["messages"][0]["content"]), {"units": UNITS})
        output = data["output_config"]["format"]
        self.assertEqual(output["type"], "json_schema")
        self.assertIn("aspect", output["schema"]["properties"]["events"]["items"]["required"])

    def test_extraction_returns_canonical_enum_values_and_nullable_cache_counts(self):
        def post(request, *, timeout):
            data = json.loads(request.data)
            properties = data["output_config"]["format"]["schema"]["properties"]["events"]["items"]["properties"]
            self.assertNotIn("aspect", properties)
            return message([negative(scope="Other", polarity="Negative")], usage={
                "input_tokens": 4, "output_tokens": 6, "cache_read_input_tokens": None,
            })

        client = ClaudeClient("fixture-key", "fixture-model", transport=post)
        expected = {"input_tokens": 4, "output_tokens": 6, "cache_read_input_tokens": 0,
                    "cache_creation_input_tokens": 0}
        self.assertEqual(client.extract(UNITS), ([negative(scope="other")], expected))

    def test_optional_catalogue_name_is_separate_from_evidence_units(self):
        payloads = []

        def post(request, *, timeout):
            payloads.append(json.loads(json.loads(request.data)["messages"][0]["content"]))
            return message([negative(scope="other")])

        client = ClaudeClient("fixture-key", "fixture-model", transport=post)
        hint = " 노르웨이 순살 고등어 1kg "
        self.assertEqual(client.extract(UNITS, product_hint=hint), ([negative(scope="other")], USAGE))
        self.assertEqual(payloads, [{"units": UNITS, "product": hint.strip()}])
        with self.assertRaisesRegex(ClaudeError, "invalid_input"):
            client.extract(UNITS, product_hint="새" * 65)
        self.assertEqual(len(payloads), 1)

    def test_rejects_out_of_input_or_extraneous_evidence_without_disclosing_response(self):
        invalid = [
            negative(unit=1), negative(unit=True), negative(context=[999]), negative(context=[100]),
            negative(context=[9, 5, 27]), negative(context=[9, 9]),
            negative(unit=9, context=[27]), negative(quote="private invented quote"),
            negative(scope="invalid secret value"),
        ]
        for event in invalid:
            with self.subTest(event=event):
                client = ClaudeClient("fixture-key", "fixture-model",
                                      transport=lambda *a, **kw: message([negative(), event]))
                with self.assertRaises(ClaudeError) as raised:
                    client.extract(UNITS)
                error = raised.exception
                self.assertEqual(error.category, "invalid_response")
                self.assertEqual(error.usage, USAGE)
                self.assertNotIn("private", str(error))
                self.assertNotIn("secret", str(error))

    def test_refusal_and_truncation_keep_actual_usage_and_return_no_partial_events(self):
        for stop, expected in [("refusal", "refusal"), ("max_tokens", "truncated")]:
            with self.subTest(stop=stop):
                client = ClaudeClient("fixture-key", "fixture-model",
                                      transport=lambda *a, **kw: message([negative()], stop=stop))
                with self.assertRaises(ClaudeError) as raised:
                    client.extract(UNITS)
                self.assertEqual(raised.exception.category, expected)
                self.assertEqual(raised.exception.usage, USAGE)

    def test_http_and_timeout_errors_report_only_safe_details(self):
        sensitive = "fixture-key and private review"
        fixtures = [
            (HTTPError("https://example.invalid", 401, sensitive, {}, io.BytesIO(sensitive.encode())),
             "authentication", 401),
            (HTTPError("https://example.invalid", 429, sensitive, {}, io.BytesIO(sensitive.encode())),
             "rate_limit", 429),
            (URLError(TimeoutError(sensitive)), "timeout", None),
        ]
        for cause, expected, status in fixtures:
            with self.subTest(expected=expected):
                def post(*args, **kwargs):
                    raise cause

                client = ClaudeClient("fixture-key", "fixture-model", transport=post)
                with self.assertRaises(ClaudeError) as raised:
                    client.extract(UNITS)
                error = raised.exception
                self.assertEqual((error.category, error.status), (expected, status))
                self.assertIsNone(error.usage)
                self.assertIsNone(error.__context__)
                self.assertNotIn("fixture-key", str(error))
                self.assertNotIn("private review", str(error))

    def test_empty_input_skips_transport_and_invalid_input_has_safe_error(self):
        def unexpected_post(*args, **kwargs):
            self.fail("unexpected transport call")

        client = ClaudeClient("fixture-key", "fixture-model", transport=unexpected_post)
        self.assertEqual(client.extract([]), ([], dict.fromkeys(USAGE, 0)))
        with self.assertRaisesRegex(ClaudeError, "invalid_input"):
            client.extract([UNITS[0], dict(UNITS[0], text="duplicated ID")])


if __name__ == "__main__":
    unittest.main()
