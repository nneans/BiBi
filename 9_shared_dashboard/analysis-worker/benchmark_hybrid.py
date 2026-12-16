"""Compare local BiBi, selective Claude, and Claude-only on sealed private reviews.

Supply independent prediction JSONLs for offline scoring. Each decision has
audit_id, candidate (reason codes), evidence (aspect, start, end, unit), and
usage (requests, input_tokens, output_tokens, with optional token counts
for provider cache reads/creation and local cache hits). Use --run-adapter
explicitly to generate missing arms. Credentials come from the environment.
"""

from collections import Counter
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys


ARMS = ("baseline", "hybrid", "claude")
CORE_USAGE = ("requests", "input_tokens", "output_tokens")
PROVIDER_CACHE_USAGE = ("cache_read_input_tokens", "cache_creation_input_tokens")
BILLED_USAGE = (*CORE_USAGE, *PROVIDER_CACHE_USAGE)
USAGE_FIELDS = (*BILLED_USAGE, "cache_hits")
INFERENCE_FIELDS = (
    "audit_id", "review_id", "product_id", "product_name", "purchase_id", "review_date",
    "raw_txt", "rating", "analysis_text",
)
VERDICTS = ("complaint", "no_complaint", "uncertain")
REASONS = frozenset((
    "taste", "freshness", "quality", "delivery", "packaging", "price", "quantity", "texture",
    "cooking_convenience", "cooking_result", "ingredient_composition", "description_match",
    "overall_satisfaction",
))


class BenchmarkError(ValueError):
    """Operational error safe to print without exposing review content."""


def index(rows, identifier, role):
    indexed = {}
    for row in rows:
        key = row.get(identifier) if isinstance(row, dict) else None
        if not isinstance(key, str) or not key:
            raise BenchmarkError(f"Invalid identifier in {role}.")
        if key in indexed:
            raise BenchmarkError(f"A duplicate identifier was found in {role}.")
        indexed[key] = row
    return indexed


def validated_reasons(value, role):
    if (not isinstance(value, list) or any(not isinstance(key, str) or key not in REASONS for key in value)
            or len(value) != len(set(value))):
        raise BenchmarkError(f"Invalid reason codes in {role}.")
    return set(value)


def validated_span(item, text, role):
    start, end = item.get("start"), item.get("end")
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
        raise BenchmarkError(f"Evidence has invalid offsets in {role}.")
    if item.get("unit") != text[start:end]:
        raise BenchmarkError(f"Evidence text does not match the sealed offsets in {role}.")
    return start, end


def prepare_reference(sample, blind, labels):
    samples = index(sample, "audit_id", "sample")
    masked = index(blind, "audit_id", "blind evidence")
    reference = index(labels, "audit_id", "reference labels")
    if not samples or not samples.keys() == masked.keys() == reference.keys():
        raise BenchmarkError("Sample, blind evidence, and reference labels must cover the same nonempty audit IDs.")
    prepared = {}
    for key, row in samples.items():
        text = row.get("analysis_text", row.get("raw_txt"))
        if not isinstance(text, str) or not text:
            raise BenchmarkError("A sample row is missing normalized analysis text.")
        control = masked[key]
        if any(field in control and control[field] != row.get(field) for field in ("product_name", "raw_txt")):
            raise BenchmarkError("The blind review differs from the sealed sample.")
        if not isinstance(control.get("units"), list):
            raise BenchmarkError("Blind evidence must provide a unit list.")
        units = {local_id: validated_span(unit, text, "blind evidence")
                 for local_id, unit in index(control["units"], "local_id", "blind evidence").items()}
        label = reference[key]
        verdict = label.get("verdict")
        reasons = validated_reasons(label.get("reasons"), "reference labels")
        if verdict not in VERDICTS or (verdict == "complaint") != bool(reasons):
            raise BenchmarkError("The reference verdict and reasons disagree.")
        mapping = label.get("reason_evidence")
        if not isinstance(mapping, dict) or set(mapping) != reasons:
            raise BenchmarkError("Reference reason evidence is missing or has extra reasons.")
        spans = {}
        for reason, unit_ids in mapping.items():
            if (not isinstance(unit_ids, list) or not unit_ids or
                    any(not isinstance(unit_id, str) or unit_id not in units for unit_id in unit_ids)):
                raise BenchmarkError("Reference reason evidence refers to unknown or missing units.")
            spans[reason] = [units[unit_id] for unit_id in unit_ids]
        prepared[key] = (text, verdict, spans)
    return prepared


def measured_usage(row, arm):
    usage = row.get("usage")
    if usage is None:
        return dict.fromkeys(USAGE_FIELDS, 0) if arm == "baseline" else None
    if not isinstance(usage, dict):
        raise BenchmarkError(f"Invalid measured usage in the {arm} arm.")
    values = {field: usage.get(field, 0) if field not in CORE_USAGE else usage.get(field) for field in USAGE_FIELDS}
    if any(type(value) is not int or value < 0 for value in values.values()):
        raise BenchmarkError(f"Measured usage in the {arm} arm must contain nonnegative integer counts.")
    if (arm == "baseline" and any(values.values())) or (
        not values["requests"] and any(values[field] for field in BILLED_USAGE[1:])
    ):
        raise BenchmarkError(f"Conflicting requests and token counts in the {arm} arm.")
    return values


def summarize_usage(usage, measured, total):
    if measured != total:
        return {"measured_reviews": measured, "status": "unmeasured", **dict.fromkeys(USAGE_FIELDS)}
    if usage["cache_hits"]:
        status = "mixed" if usage["requests"] else "cache_only"
    else:
        status = "live" if usage["requests"] else "no_calls"
    return {"measured_reviews": measured, "status": status, **{name: usage[name] for name in USAGE_FIELDS}}


def score_arm(prepared, predictions, arm):
    decisions = index(predictions, "audit_id", f"{arm} decisions")
    if decisions.keys() != prepared.keys():
        raise BenchmarkError(f"The {arm} decisions do not cover exactly the sealed audit IDs.")
    review = Counter(dict.fromkeys(("tp", "fp", "tn", "fn", "uncertain", "uncertain_flagged"), 0))
    reasons = Counter(dict.fromkeys((
        "gold", "supported", "missed", "wrong_on_complaints", "wrong_on_controls",
        "wrong_evidence", "exact_complaint_reviews", "multi_gold", "multi_supported", "exact_multi_reviews",
    ), 0))
    usage = Counter()
    measured = 0
    for key, (text, verdict, gold) in prepared.items():
        decision = decisions[key]
        predicted = validated_reasons(decision.get("candidate"), f"{arm} decisions")
        evidence = decision.get("evidence")
        if not isinstance(evidence, list) or any(not isinstance(item, dict) for item in evidence):
            raise BenchmarkError(f"Invalid evidence list for the {arm} arm.")
        if any(not isinstance(item.get("aspect"), str) for item in evidence) or (
            {item.get("aspect") for item in evidence} != predicted
        ):
            raise BenchmarkError(f"The {arm} evidence omits or adds a predicted reason.")
        supported = set()
        for item in evidence:
            start, end = validated_span(item, text, f"{arm} decisions")
            aspect = item["aspect"]
            if any(start < gold_end and gold_start < end for gold_start, gold_end in gold.get(aspect, ())):
                supported.add(aspect)
        values = measured_usage(decision, arm)
        if values is not None:
            measured += 1
            usage.update(values)
        if verdict == "uncertain":
            review["uncertain"] += 1
            review["uncertain_flagged"] += bool(predicted)
        elif verdict == "no_complaint":
            review["fp" if predicted else "tn"] += 1
            reasons["wrong_on_controls"] += len(predicted)
        else:
            review["tp" if predicted else "fn"] += 1
            reasons["gold"] += len(gold)
            reasons["supported"] += len(supported)
            reasons["missed"] += len(gold.keys() - supported)
            reasons["wrong_on_complaints"] += len(predicted - supported)
            reasons["wrong_evidence"] += len((predicted & gold.keys()) - supported)
            exact = supported == predicted == gold.keys()
            reasons["exact_complaint_reviews"] += exact
            if len(gold) > 1:
                reasons["multi_gold"] += len(gold)
                reasons["multi_supported"] += len(supported)
                reasons["exact_multi_reviews"] += exact
    return {
        "review": dict(review),
        "reasons": dict(reasons),
        "usage": summarize_usage(usage, measured, len(prepared)),
    }


def usage_comparison_status(hybrid, claude):
    if "unmeasured" in (hybrid["status"], claude["status"]):
        return "incomplete_telemetry"
    if hybrid["cache_hits"] or claude["cache_hits"]:
        return "local_cache_used"
    if not claude["requests"]:
        return "no_live_claude_comparison"
    return "measured_live"


def summarize(prepared, decisions, profile):
    if set(decisions) != set(ARMS):
        raise BenchmarkError("The benchmark requires local BiBi, hybrid, and Claude-only decisions.")
    results = {name: score_arm(prepared, decisions[name], name) for name in ARMS}
    hybrid, claude = results["hybrid"]["usage"], results["claude"]["usage"]
    usage_status = usage_comparison_status(hybrid, claude)
    return {
        "profile": profile,
        "review_count": len(prepared),
        "reference": dict(Counter(verdict for _, verdict, _ in prepared.values())),
        "arms": results,
        "usage_comparison_status": usage_status,
        "hybrid_savings_vs_claude": {
            name: claude[name] - hybrid[name] if usage_status == "measured_live" else None
            for name in BILLED_USAGE
        },
        "reason_match": "A predicted aspect counts only when its exact source span overlaps a gold span for that aspect.",
    }


def compare(sample, blind, labels, decisions, profile="replay"):
    return summarize(prepare_reference(sample, blind, labels), decisions, profile)


def read_rows(paths):
    rows = []
    try:
        for path in paths:
            with path.open(encoding="utf-8-sig") as lines:
                rows.extend(json.loads(line) for line in lines if line.strip())
    except (OSError, UnicodeError, ValueError):
        raise BenchmarkError("A benchmark input could not be read as UTF-8 JSONL.") from None
    return rows


def adapter_decisions(args, samples, missing):
    if not args.run_adapter:
        raise BenchmarkError("Supply all three decision files, or explicitly select --run-adapter.")
    if args.repo is None or args.cache is None:
        raise BenchmarkError("Adapter mode requires --repo and --cache paths.")
    if any(arm != "baseline" for arm in missing) and (
        not os.environ.get("ANTHROPIC_API_KEY", "").strip() or not os.environ.get("BIBI_CLAUDE_MODEL", "").strip()
    ):
        raise BenchmarkError("Set ANTHROPIC_API_KEY and BIBI_CLAUDE_MODEL in the environment for Claude arms.")
    try:
        from hybrid_benchmark_adapter import run

        inference = [{name: row[name] for name in INFERENCE_FIELDS if name in row} for row in samples]
        return {
            arm: list(run(arm, [dict(row) for row in inference], repo_path=args.repo, cache_path=args.cache))
            for arm in missing
        }
    except Exception:
        raise BenchmarkError("The private inference adapter could not finish the run.") from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("sample", "blind", "labels"):
        parser.add_argument(f"--{name}", nargs="+", type=Path, required=True, help=f"sealed {name} JSONL file(s)")
    for arm in ARMS:
        parser.add_argument(f"--{arm}", nargs="+", type=Path, help=f"precomputed {arm} decisions as JSONL")
    parser.add_argument("--profile", choices=("replay", "holdout"), default="replay",
                        help="label a replay or independently verified holdout")
    parser.add_argument("--summary", type=Path, required=True, help="new file for aggregate-only results")
    parser.add_argument("--run-adapter", action="store_true", help="run missing arms, potentially calling Claude")
    parser.add_argument("--repo", type=Path, help="pinned local BiBi checkout for adapter mode")
    parser.add_argument("--cache", type=Path, help="private local cache directory for adapter mode")
    args = parser.parse_args(argv)
    paths = {name: getattr(args, name) for name in ("sample", "blind", "labels", *ARMS) if getattr(args, name)}
    try:
        if args.summary.exists() or args.summary.resolve() in {path.resolve() for group in paths.values() for path in group}:
            raise BenchmarkError("The summary path must be a new file and must differ from all inputs.")
        input_hashes = {
            name: [hashlib.sha256(path.read_bytes()).hexdigest() for path in group] for name, group in paths.items()
        }
        samples = read_rows(args.sample)
        prepared = prepare_reference(samples, read_rows(args.blind), read_rows(args.labels))
        decisions = {arm: read_rows(paths[arm]) for arm in ARMS if arm in paths}
        missing = [arm for arm in ARMS if arm not in decisions]
        if missing:
            for arm, predictions in decisions.items():
                score_arm(prepared, predictions, arm)
            decisions.update(adapter_decisions(args, samples, missing))
        summary = summarize(prepared, decisions, args.profile)
        summary["input_hashes"] = input_hashes
        args.summary.parent.mkdir(parents=True, exist_ok=True)
        with args.summary.open("x", encoding="utf-8", newline="\n") as output:
            json.dump(summary, output, ensure_ascii=False, indent=2)
            output.write("\n")
    except BenchmarkError as error:
        print(error, file=sys.stderr)
        return 2
    except OSError:
        print("The benchmark could not read its inputs or create the aggregate output.", file=sys.stderr)
        return 2
    print(f"Scored {summary['review_count']} reviews across three arms.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
