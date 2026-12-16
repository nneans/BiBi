"""Bounded Claude evidence extraction with local KcELECTRA + LoRA decisions."""

from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3


SEOUL = timezone(timedelta(hours=9))
MAX_REVIEW_CHARS = 1600
MAX_UNITS = 24
USAGE = ("requests", "input_tokens", "output_tokens", "cache_read_input_tokens",
         "cache_creation_input_tokens", "cache_hits")
CONTACT = re.compile(
    r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|https?://[^\s]+|"
    r"(?<!\d)(?:\+?82[-.\s]?)?0?1[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)|"
    r"(?<!\d)0\d{1,2}[-.\s]\d{3,4}[-.\s]\d{4}(?!\d)|"
    r"(?:송장|운송장|주문번호|계좌)(?:번호)?\s*[:#]?\s*[\d-]{6,}|"
    r"[가-힣0-9]+(?:로|길)\s+\d{1,5}(?:-\d{1,5})?(?:\s+\d{1,4}(?:동|호))?"
)
CONTEXT = re.compile(r"그런데|하지만|다만|아쉽|실망|불편|문제|늦게|누락|"
                     r"꺼내.{0,9}(?:냄새|녹|부서)|해동|얼음|저울|터져|물샜|찢어|가시|"
                     r"거품|변색|비린|중량|그에\s*비해|기대.{0,8}보다")
SUBSCRIPTION_CONTRAST = re.compile(r"그런데|하지만|다만|인\s*반면|좋.{0,5}지만|맛있.{0,5}는데")
SUBSCRIPTION_ISSUES = tuple(map(re.compile, (
    r"(?:배송|택배|도착).{0,16}(?:늦|지연|안\s*왔|오지\s*않)|(?:하루|이틀|며칠)\s*(?:늦|지나.{0,4}왔)",
    r"(?:포장|상자|봉지|팩).{0,18}(?:터졌|찢어|새었|샜|벗겨|파손|젖었)",
    r"(?:해동|냉동|꺼내).{0,14}(?:녹|물러|냄새|상했)|(?:쉰|썩은|비린)\s*냄새",
    r"(?:무게|중량|용량|수량|개수|마릿수|마리).{0,18}(?:모자|부족|적었|적어요|덜\s*왔)",
    r"(?:가격|금액).{0,12}(?:올랐|올라|인상|비싸졌)|품절.{0,12}(?:취소|못\s*받)|(?:빠져|누락)서?\s*왔",
)))


def requested_model(environ):
    name = environ.get("BIBI_CLAUDE_MODEL", "").strip()
    if not name or not environ.get("ANTHROPIC_API_KEY", "").strip():
        raise ValueError("Configure the local Claude model and API key on the analysis PC")
    return name


class LocalRequests:
    """Shared daily request reservations and a text-free extraction cache."""

    def __init__(self, cache_dir, daily_calls):
        if type(daily_calls) is not int or not 1 <= daily_calls <= 1000:
            raise ValueError("BIBI_CLAUDE_DAILY_CALLS must be 1 through 1000")
        self.daily_calls = daily_calls
        cache_dir = Path(cache_dir)
        cache_dir.mkdir(parents=True, exist_ok=True)
        self.db = cache_dir / "claude-requests.sqlite3"
        with self.connect() as cx:
            cx.execute("CREATE TABLE IF NOT EXISTS daily (day TEXT PRIMARY KEY, calls INTEGER NOT NULL)")
            cx.execute("CREATE TABLE IF NOT EXISTS response (id TEXT PRIMARY KEY, events TEXT NOT NULL)")

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.db, timeout=10)) as connection, connection:
            yield connection

    def lookup(self, key):
        with self.connect() as cx:
            row = cx.execute("SELECT events FROM response WHERE id = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def reserve(self):
        day = datetime.now(SEOUL).date().isoformat()
        with self.connect() as cx:
            cx.execute("BEGIN IMMEDIATE")
            row = cx.execute("SELECT calls FROM daily WHERE day = ?", (day,)).fetchone()
            if row and row[0] >= self.daily_calls:
                return False
            cx.execute(
                "INSERT INTO daily (day,calls) VALUES (?,1) ON CONFLICT(day) DO UPDATE SET calls=calls+1", (day,)
            )
        return True

    def save(self, key, events):
        with self.connect() as cx:
            cx.execute("INSERT OR IGNORE INTO response (id,events) VALUES (?,?)", (key, json.dumps(events)))


def risk_reason(text, units, rating=None):
    if not units or len(units) > MAX_UNITS or len(text) > MAX_REVIEW_CHARS:
        return None
    if isinstance(rating, (int, float)) and not isinstance(rating, bool) and 1 <= rating <= 3:
        return "low_rating"
    outcomes = [value for unit in units for value in unit.get("aspect_sentiments", {}).values()]
    if CONTEXT.search(text):
        return "context_cue"
    if "MIXED" in outcomes or "NEG" in outcomes and "POS" in outcomes:
        return "mixed_opinions"
    if len(text) >= 55 and len(units) >= 3 and "REVIEW" in outcomes:
        return "uncertain_multiple_units"
    return None


def subscription_priority(text, units, rating=None):
    """Order the Claude packet by concrete issues and mixed context before inference."""
    if not units or len(units) > MAX_UNITS or len(text) > MAX_REVIEW_CHARS:
        return None
    issues = sum(bool(pattern.search(text)) for pattern in SUBSCRIPTION_ISSUES)
    context = bool(SUBSCRIPTION_CONTRAST.search(text))
    high_rating = type(rating) in (int, float) and 4 <= rating <= 5
    fallback = risk_reason(text, units, rating)
    if issues >= 2:
        return 0
    if issues:
        return 1 if high_rating or context else 2
    if CONTEXT.search(text):
        return 3 if high_rating or context else 4
    return 5 if fallback else None


def _evidence(unit, aspect):
    return {field: unit[field] for field in ("unit", "start", "end")} | {"aspect": aspect}


def _decision(evidence, status, usage):
    unique = {(e["aspect"], e["start"], e["end"]): e for e in evidence}
    return dict(candidate=sorted({a for a, _, _ in unique}), evidence=[unique[k] for k in sorted(unique)],
                status=status, usage=dict.fromkeys(USAGE, 0) | usage)


def baseline_decision(units):
    return _decision([
        _evidence(unit, aspect) for unit in units
        for aspect, label in unit.get("aspect_sentiments", {}).items() if label == "NEG"
    ], "local", {})


def supplied_units(text, original, spans=None):
    """Retain every segment and keep the official model scores on their original offsets."""
    indexed = {(item["start"], item["end"]): item for item in original}
    return [
        indexed.get((start, end), dict(start=start, end=end, unit=text[start:end], aspect_sentiments={}))
        for start, end in (spans if spans is not None else sorted(indexed))
        if 0 <= start < end <= len(text) and text[start:end].strip()
    ]


def _vendor_input(text, units):
    private_ranges = [match.span() for match in CONTACT.finditer(text)]
    payload = []
    for index, unit in enumerate(units, 1):
        lo, hi = unit["start"], unit["end"]
        cursor, pieces = lo, []
        for start, end in private_ranges:
            if hi <= start or lo >= end:
                continue
            pieces.extend((text[cursor:max(lo, start)], "[가림]"))
            cursor = min(hi, end)
        pieces.append(text[cursor:hi])
        payload.append(dict(id=index, text="".join(pieces)))
    return payload


def _valid_events(events, units):
    return [
        event for event in events
        if event["scope"] == "own" and event["polarity"] == "negative" and 1 <= event["unit"] <= len(units)
    ]


def _window_evidence(text, units, events, model, annotate):
    windows, anchors = [], []
    for event in events:
        anchor = units[event["unit"] - 1]
        ids = [event["unit"], *event["context"]]
        start = units[min(ids) - 1]["start"]
        end = units[max(ids) - 1]["end"]
        windows.append(dict(unit=text[start:end], analysis_text=text, start=start, end=end))
        anchors.append(anchor)
    if not windows:
        return []
    contextual = annotate(windows, model)
    threshold = model.info["aspect_threshold"]
    evidence = []
    for result, anchor in zip(contextual, anchors, strict=True):
        for aspect, label in result["aspect_sentiments"].items():
            confidence = anchor.get("aspect_scores", {}).get(aspect, 0.)
            negative = anchor.get("aspect_sentiment_scores", {}).get(aspect, {}).get("NEG", 0.)
            if label == "NEG" and confidence >= .6 * threshold and negative >= .25:
                evidence.append(_evidence(anchor, aspect))
    return evidence


class HybridSession:
    def __init__(self, provider, requests):
        self.provider = provider
        self.requests = requests
        self.counts = Counter(dict.fromkeys(USAGE, 0))
        self.unavailable = False

    def _extract(self, payload, classify, product_hint):
        from claude_client import ClaudeError

        key = hashlib.sha256(json.dumps(
            [2, self.provider.model, classify, product_hint, payload], ensure_ascii=False, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        events = self.requests.lookup(key)
        if events is not None:
            return events, dict(cache_hits=1), "cached"
        if self.unavailable:
            return [], {}, "provider_error"
        if not self.requests.reserve():
            return [], {}, "budget"
        try:
            optional = {"product_hint": product_hint} if product_hint else {}
            events, usage = self.provider.extract(payload, classify=classify, **optional)
        except ClaudeError as exc:
            if exc.status in (400, 401, 403, 404, 429):
                self.unavailable = True
            return [], dict(exc.usage or {}, requests=1), "provider_error"
        self.requests.save(key, events)
        return events, dict(usage, requests=1), "completed"

    def review(self, text, units, model, annotate, *, mode="hybrid", rating=None, product_name=None):
        if mode not in ("hybrid", "claude"):
            raise ValueError("Unknown Claude comparison mode")
        for item in units:
            if text[item["start"]:item["end"]] != item["unit"]:
                raise ValueError("Review evidence does not match text")
        baseline = baseline_decision(units)
        reasons = risk_reason(text, units, rating)
        if not units or len(units) > MAX_UNITS or len(text) > MAX_REVIEW_CHARS:
            status, usage, evidence = "size", {}, baseline["evidence"]
        elif mode == "hybrid" and not reasons:
            status, usage, evidence = "local", {}, baseline["evidence"]
        else:
            payload = _vendor_input(text, units)
            title = CONTACT.sub("[가림]", product_name).strip()[:64] if isinstance(product_name, str) else ""
            events, usage, status = self._extract(payload, mode == "claude", title)
            events = _valid_events(events, units)
            if mode == "claude" and status in ("completed", "cached"):
                evidence = [_evidence(units[e["unit"] - 1], e["aspect"]) for e in events]
            else:
                evidence = baseline["evidence"] + _window_evidence(text, units, events, model, annotate)
        result = _decision(evidence, status, usage)
        self.counts.update(result["usage"])
        self.counts.update({"seen": 1, status: 1, "routed": int(bool(reasons)),
                            "added_reasons": len(set(result["candidate"]) - set(baseline["candidate"]))})
        return result

    def inspect_product(self, analyzer, model, pid, upload_ids):
        from bibi_reviews.units import units as segment

        reviews = [
            row for row in analyzer.product_reviews(pid)
            if str(row["review_id"]) in upload_ids and isinstance(row["review_text_raw"], str)
            and hashlib.sha256(row["review_text_raw"].encode("utf-8")).hexdigest() == upload_ids[str(row["review_id"])]
        ]
        if not reviews:
            return
        expected = {str(row["review_id"]): row["analysis_text"] for row in reviews}
        frozen = analyzer.RESULTS_ROOT / pid / "units.jsonl"
        by_id = defaultdict(list)
        with frozen.open(encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                row = json.loads(line)
                rid = str(row["review_id"])
                if rid not in expected:
                    continue
                if row["analysis_text"] != expected[rid] or row["checkpoint_id"] != model.checkpoint_id:
                    raise ValueError("Stored BiBi unit differs from the expected input or model")
                by_id[rid].append(row)
        for row in reviews:
            text = row["analysis_text"]
            segments = segment(analyzer.kiwi, text, True)
            units = supplied_units(text, by_id[str(row["review_id"])], segments)
            self.review(text, units, model, analyzer.annotate_units, rating=row["rating"],
                        product_name=row["product_name"])

    def finish(self):
        return dict(self.counts)


def from_environment(cache_dir, *, environ=None, explicit=False):
    """Build the local-only shadow session without making a remote call."""
    env = os.environ if environ is None else environ
    if not explicit and env.get("BIBI_HYBRID_MODE") != "claude-shadow":
        return None
    from claude_client import ClaudeClient

    model = requested_model(env)
    client = ClaudeClient(env["ANTHROPIC_API_KEY"].strip(), model)
    requests = LocalRequests(cache_dir, int(env.get("BIBI_CLAUDE_DAILY_CALLS", "25")))
    return HybridSession(client, requests)
