"""Compare an independent Claude review with the local classifier on the analysis PC."""

from collections import defaultdict
from pathlib import Path
import re

from claude_client import _ASPECTS
from subscription_exchange import POST_SCHEMA, _publish, prepare_exchange


def _local_snapshot(item):
    checkpoint = item.get("checkpoint_id")
    signature = item.get("model_signature")
    units = item.get("model_units")
    if (not isinstance(checkpoint, str) or re.fullmatch(r"[a-f0-9]{64}", checkpoint) is None
            or signature is not None and (not isinstance(signature, str) or re.fullmatch(r"[a-f0-9]{64}", signature) is None)
            or not isinstance(units, list) or len(units) != len(item.get("spans", ()))):
        raise ValueError("Invalid local model evidence")
    ordered = []
    for index, unit in enumerate(units, 1):
        aspects = unit.get("aspects") if isinstance(unit, dict) else None
        if (not isinstance(aspects, dict) or type(unit.get("id")) is not int or unit["id"] != index
                or any(aspect not in _ASPECTS or label not in ("NEG", "POS", "MIXED", "NONE", "NEUTRAL", "REVIEW")
                       for aspect, label in aspects.items())):
            raise ValueError("Invalid local opinion or sentence number")
        ordered.append(dict(id=index, aspects=dict(sorted(aspects.items()))))
    return {**item, "model_units": ordered}


def _comparison(item, accepted):
    def evidence(aspect, index, context=()):
        return dict(aspect=aspect, unit=index, span=item["spans"][index - 1], context=list(context))

    local = [evidence(aspect, unit["id"]) for unit in item["model_units"]
             for aspect, label in unit["aspects"].items() if label == "NEG"]
    claude = [evidence(event["aspect"], event["unit"], event["context"]) for event in accepted["events"]]
    verdicts = [dict(verdict, span=item["spans"][verdict["unit"] - 1]) for verdict in accepted["verdicts"]]
    local_aspects = defaultdict(set)
    claude_aspects = defaultdict(set)
    for source, groups in ((local, local_aspects), (claude, claude_aspects)):
        for event in source:
            groups[event["aspect"]].add(event["unit"])
    return dict(batch_id=accepted["batch_id"], alias=accepted["alias"], product_id=item["pid"], review_id=item["rid"],
                text_hash=item["text_hash"], analysis_hash=item["analysis_hash"], checkpoint_id=item["checkpoint_id"],
                units=item["payload"]["units"], model_evidence=local, claude_evidence=claude, verdicts=verdicts,
                claude_only=sorted(claude_aspects.keys() - local_aspects.keys()),
                model_only=sorted(v["aspect"] for v in verdicts if v["decision"] == "rejected"),
                uncertain=sorted(v["aspect"] for v in verdicts if v["decision"] == "uncertain"),
                different_evidence=sorted(aspect for aspect in local_aspects.keys() & claude_aspects.keys()
                                          if local_aspects[aspect] != claude_aspects[aspect]))


def prepare_post_exchange(exchange_dir, items, *, max_reviews=25, exhaustive=True):
    """Validate the requested review set before publishing its private verdict report."""
    folder = Path(exchange_dir)
    items = [_local_snapshot(item) for item in items]
    accepted, waiting = prepare_exchange(folder, items, max_reviews=max_reviews, post=True, exhaustive=exhaustive)
    if waiting:
        return True

    comparisons = []
    for item in items:
        record = accepted.get(item["pid"], {}).get(item["rid"])
        if record:
            if record["schema"] != POST_SCHEMA or record["spans"] != item["spans"]:
                raise ValueError("Claude review does not match the local evidence")
            comparisons.append(_comparison(item, record))
    if exhaustive and len(comparisons) != len(items):
        raise ValueError("Incomplete Claude post-review set")
    report = dict(schema=POST_SCHEMA, reviews=comparisons)
    _publish(folder / "post-review-report.json", report)
    return False
