"""Process Claude evidence before inference and apply verified local review corrections."""

from collections import Counter, defaultdict
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path

from hybrid_preprocess import (
    CONTACT, MAX_REVIEW_CHARS, MAX_UNITS, _vendor_input, _window_evidence, from_environment,
    risk_reason, subscription_priority, supplied_units,
)


ASSET = Path(__file__).with_name("review-corrections.json")
BASE_MODEL = "484fc725cf460e91da44f1f27da23de699293da05a21f64d822d49e6c4830d96"
SCHEMA_VERSION = 1
ASPECTS = frozenset((
    "taste", "freshness", "quality", "delivery", "packaging", "price", "quantity", "texture",
    "cooking_convenience", "cooking_result", "ingredient_composition", "description_match", "overall_satisfaction",
))


def text_hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def review_key(pid, rid, text):
    return text_hash(json.dumps([str(pid), str(rid), text], ensure_ascii=False, separators=(",", ":")))


def policy_version():
    names = ("production_hybrid.py", "hybrid_preprocess.py", "claude_client.py", "subscription_exchange.py")
    combined = hashlib.sha256(str(SCHEMA_VERSION).encode())
    for name in names:
        combined.update(Path(__file__).with_name(name).read_bytes())
    return combined.hexdigest()


@lru_cache(maxsize=1)
def _audit_asset():
    if not ASSET.is_file():
        return {}
    payload = json.loads(ASSET.read_text(encoding="utf-8"))
    if payload["schema"] != SCHEMA_VERSION or payload["checkpoint"] != BASE_MODEL:
        raise ValueError("The audit asset does not match the worker model")
    return payload["products"]


def load_product_corrections(pid):
    return _audit_asset().get(str(pid), {})


def _candidate_rows(ready):
    import pyarrow.parquet as pq
    from bibi_reviews.paths import ANALYSIS_TEXT, CANONICAL_REVIEWS

    filters = [("product_id", "in", sorted(ready))]
    canonical = pq.read_table(CANONICAL_REVIEWS, columns=[
        "product_id", "review_id", "rating", "product_name", "review_text_raw",
    ], filters=filters).to_pylist()
    text_rows = pq.read_table(ANALYSIS_TEXT, columns=["product_id", "review_id", "analysis_text"],
                              filters=filters).to_pylist()
    approved = {}
    for row in canonical:
        pid, rid = str(row["product_id"]), str(row["review_id"])
        expected = ready.get(pid, {}).get(rid)
        if not expected:
            continue
        if not isinstance(row["review_text_raw"], str) or text_hash(row["review_text_raw"]) != expected:
            raise ValueError("Approved source differs from the prepared review")
        approved[pid, rid] = row
    for row in text_rows:
        pid, rid = str(row["product_id"]), str(row["review_id"])
        if (pid, rid) in approved:
            out = approved.pop((pid, rid))
            yield pid, rid, out | {"analysis_text": row["analysis_text"]}
    if approved:
        raise ValueError("Approved review has no prepared text")


def _save_local(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


def build_subscription_preprocessed(runtime, cache, ready):
    """Export selected masked evidence for the user's Claude session and read its reply."""
    from bibi_reviews.units import units as segment
    from kiwipiepy import Kiwi
    from pipeline import _published_uploads
    from subscription_exchange import prepare_exchange

    cache = Path(cache)
    exchange = Path(os.environ.get("BIBI_SUBSCRIPTION_EXCHANGE_DIR") or cache / "subscription")
    batch_size = int(os.environ.get("BIBI_SUBSCRIPTION_BATCH_SIZE", "25"))
    automatic = os.environ.get("BIBI_SUBSCRIPTION_AUTOMATIC") == "1"
    published = {(row["review_id"], row["text_hash"]) for row in _published_uploads(cache.parent) or ()}
    kiwi = Kiwi(num_workers=1)
    items = []
    for pid, rid, row in _candidate_rows(ready):
        text = row["analysis_text"]
        spans = [list(pair) for pair in segment(kiwi, text, True)]
        units = supplied_units(text, (), spans)
        if not units or len(units) > MAX_UNITS or len(text) > MAX_REVIEW_CHARS:
            continue
        priority = subscription_priority(text, units, row["rating"])
        if priority is None:
            if not automatic:
                continue
            priority = 5
        masked_units = _vendor_input(text, units)
        if not masked_units:
            continue
        spans = [[unit["start"], unit["end"]] for unit in units]
        product = row["product_name"]
        title = CONTACT.sub("[가림]", product).strip()[:64] if isinstance(product, str) else ""
        raw_hash = ready[pid][rid]
        items.append(dict(pid=pid, rid=rid, text_hash=raw_hash, analysis_hash=text_hash(text),
                          spans=spans, payload={"product": title, "units": masked_units}, priority=priority,
                          exportable=(rid, raw_hash) not in published))
    if os.environ.get("BIBI_SUBSCRIPTION_LOCAL_ONLY") == "1":
        prepared, waiting = prepare_exchange(exchange, items, max_reviews=batch_size, cache_only=True)
    else:
        prepared, waiting = prepare_exchange(exchange, items, max_reviews=batch_size, exhaustive=automatic)
    negative = defaultdict(dict)
    for pid, reviews in prepared.items():
        for rid, record in reviews.items():
            if any(event["scope"] == "own" and event["polarity"] == "negative" for event in record["events"]):
                negative[pid][rid] = record
    return dict(negative), waiting


def build_preprocessed(runtime, cache, ready):
    """Precompute approved evidence without loading a model or sending customer identifiers."""
    from bibi_reviews.units import units as segment
    from kiwipiepy import Kiwi

    cache = Path(cache)
    try:
        session = from_environment(cache, explicit=True)
    except (ValueError, OSError):
        session = None
    kiwi = Kiwi(num_workers=1)
    stats = Counter()
    prepared = defaultdict(dict)
    remote_blocked = False
    for pid, rid, row in _candidate_rows(ready):
        text = row["analysis_text"]
        raw_hash = ready[pid][rid]
        digest = text_hash(text)
        spans = [list(pair) for pair in segment(kiwi, text, True)]
        units = supplied_units(text, (), spans)
        if not risk_reason(text, units, row["rating"]):
            continue
        stats["routed"] += 1
        key = review_key(pid, rid, text)
        entry = cache / "production-evidence" / f"{key}.json"
        if entry.is_file():
            stored = json.loads(entry.read_text(encoding="utf-8"))
            same_provider = session is None or stored["provider_model"] == session.provider.model
            if (same_provider and stored["analysis_hash"] == digest and stored["text_hash"] == raw_hash
                    and stored["spans"] == spans and stored["schema"] == SCHEMA_VERSION):
                prepared[pid][rid] = stored
                stats["review_cache_hits"] += 1
                continue
        if session is None or remote_blocked:
            continue
        payload = _vendor_input(text, units)
        title = CONTACT.sub("[가림]", row["product_name"]).strip()[:64] if isinstance(row["product_name"], str) else ""
        events, usage, status = session._extract(payload, False, title)
        stats.update(usage)
        if status in ("budget", "provider_error"):
            stats[status] += 1
            remote_blocked = status == "budget" or session.unavailable
            continue
        saved = dict(analysis_hash=digest, text_hash=raw_hash, spans=spans, events=events,
                     provider_model=session.provider.model, schema=SCHEMA_VERSION)
        _save_local(entry, saved)
        prepared[pid][rid] = saved
        stats["preprocessed"] += 1
    _save_local(cache / "last-production-run.json", dict(counters=dict(stats), configured=session is not None))
    # An empty/positive response by itself cannot alter the published model counts.
    return {pid: {rid: r for rid, r in reviews.items() if any(
                e["scope"] == "own" and e["polarity"] == "negative" for e in r["events"])}
            for pid, reviews in prepared.items() if any(
                e["scope"] == "own" and e["polarity"] == "negative"
                for r in reviews.values() for e in r["events"])}


def _span(text, start, end):
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
        raise ValueError("Evidence offsets are invalid")
    return start, end


def _span_row(first, start, end):
    text = first["analysis_text"]
    identity = json.dumps([first["product_id"], first["review_id"], text, start, end], ensure_ascii=False)
    return dict(first, start=start, end=end, unit=text[start:end], unit_id=text_hash(identity),
                opinions=[], aspects=[], aspect_sentiments={}, aspect_scores={}, aspect_sentiment_scores={},
                model_aspect_sentiments={}, decision_overrides=[])


def _changed_opinions(row, shifts, source):
    before = row["aspect_sentiments"]
    if not shifts or all(before.get(aspect) == sentiment for aspect, sentiment in shifts.items()):
        return row
    current = before | shifts
    opinions = [op for op in row["opinions"] if op["aspect"] not in shifts]
    for aspect, sentiment in shifts.items():
        opinions.append(dict(
            aspect=aspect, sentiment=sentiment, model_sentiment=before.get(aspect),
            aspect_score=row.get("aspect_scores", {}).get(aspect), sentiment_score=None,
            review_reason=None, decision_source=source,
        ))
    return dict(row, aspect_sentiments=current, aspects=list(current), opinions=opinions,
                original_review_aspect_sentiments=before, review_update_source=source, unit_status="assigned")


def _apply_review(rows, audit, preprocessed, model, annotate):
    first = rows[0]
    text = first["analysis_text"]
    positions = {(row["start"], row["end"]): row for row in rows}
    if audit is not None:
        if audit.get("analysis_hash") != text_hash(text):
            raise ValueError("Audited review text differs")
        by_span = defaultdict(dict)
        for match in audit["evidence"]:
            if match["aspect"] not in ASPECTS:
                raise ValueError("Audit includes an unknown complaint reason")
            by_span[_span(text, match["start"], match["end"])][match["aspect"]] = "NEG"
        output = []
        for span, row in positions.items():
            negative = {aspect: "NONE" for aspect, value in row["aspect_sentiments"].items() if value == "NEG"}
            output.append(_changed_opinions(row, negative | by_span.pop(span, {}), "audited_review"))
        for (start, end), changes in sorted(by_span.items()):
            output.append(_changed_opinions(_span_row(first, start, end), changes, "audited_review"))
        return output

    if preprocessed is None:
        return rows
    if preprocessed["analysis_hash"] != text_hash(text):
        raise ValueError("Claude lead review text changed")
    spans = [_span(text, start, end) for start, end in preprocessed["spans"]]
    if sorted(set(spans)) != spans:
        raise ValueError("Claude lead spans are unordered or duplicated")
    units = supplied_units(text, rows, spans)
    reviews = [
        event for event in preprocessed["events"] if event["scope"] == "own" and event["polarity"] == "negative"
    ]
    for event in reviews:
        indices = [event["unit"], *event["context"]]
        if any(type(index) is not int or not 1 <= index <= len(units) for index in indices):
            raise ValueError("Claude lead points outside the local review")
    proposals = _window_evidence(text, units, reviews, model, annotate)
    changes = defaultdict(dict)
    for proposal in proposals:
        span = proposal["start"], proposal["end"]
        source = positions.get(span)
        aspect = proposal["aspect"]
        if source and aspect in ASPECTS and source["aspect_sentiments"].get(aspect) != "POS":
            changes[span][aspect] = "NEG"
    return [_changed_opinions(row, changes.get(span, {}), "claude_context_lora") for span, row in positions.items()]


def install_annotation_hook(analyzer, prepared_for_product, correction_data):
    annotate = analyzer.annotate_units

    def with_context(rows, model):
        output = annotate(rows, model)
        groups = {}
        for row in output:
            groups.setdefault((str(row["product_id"]), str(row["review_id"])), []).append(row)
        result = []
        for (pid, rid), group in groups.items():
            key = review_key(pid, rid, group[0]["analysis_text"])
            result.extend(_apply_review(group, correction_data.get(key), prepared_for_product.get(rid), model, annotate))
        return result

    analyzer.annotate_units = with_context
