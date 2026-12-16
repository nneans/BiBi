"""Plan and resume an existing-review Claude comparison from a local analysis snapshot."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

from hybrid_preprocess import USAGE, baseline_decision, from_environment, risk_reason, supplied_units
from pipeline import SOURCE_COMMIT
from runner import AlreadyRunning, SingletonLock


PLAN_VERSION = 1
PRIORITY = dict(low_rating=0, mixed_opinions=1, uncertain_multiple_units=2, context_cue=3)


def plan_product(pid, reviews, annotated, segment):
    indexed = {str(row["review_id"]): row for row in reviews}
    if len(indexed) != len(reviews):
        raise ValueError("The snapshot contains duplicate reviews")
    units_by_id = defaultdict(list)
    for unit in annotated:
        rid = str(unit["review_id"])
        row = indexed.get(rid)
        if row is None or str(unit.get("product_id", pid)) != pid:
            raise ValueError("A stored annotation does not belong to this snapshot")
        text = row["analysis_text"]
        start, end = unit["start"], unit["end"]
        if (not 0 <= start < end <= len(text) or text[start:end] != unit["unit"] or
                unit.get("analysis_text", text) != text):
            raise ValueError("Annotation evidence offsets do not match the snapshot")
        units_by_id[rid].append({key: unit[key] for key in
                                ("unit", "start", "end", "aspect_sentiments", "aspect_scores", "aspect_sentiment_scores")
                                if key in unit})
    for rid, row in indexed.items():
        text = row["analysis_text"]
        units = supplied_units(text, units_by_id[rid], segment(text))
        yield row, units, risk_reason(text, units, row.get("rating"))


class BackfillState:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as cx, cx:
            cx.execute("CREATE TABLE IF NOT EXISTS plan (id INTEGER PRIMARY KEY, metadata TEXT NOT NULL)")
            cx.execute("""CREATE TABLE IF NOT EXISTS work (
                review_key TEXT PRIMARY KEY, priority INTEGER NOT NULL, payload TEXT NOT NULL,
                result TEXT
            )""")
            yield cx

    def plan(self, metadata, products, segment):
        if not metadata.get("checkpoint_id"):
            raise ValueError("The source snapshot has no verified classifier checkpoint")
        counts = Counter(dict(total=0, with_local_reasons=0, eligible=0))
        with self.connection() as cx:
            cx.execute("BEGIN IMMEDIATE")
            if cx.execute("SELECT id FROM plan").fetchone():
                raise ValueError("This backfill job already has a fixed source snapshot")
            if cx.execute("SELECT 1 FROM work LIMIT 1").fetchone():
                raise ValueError("The job has incomplete data from a previous plan")
            for pid, reviews, annotated in products:
                for row, units, reason in plan_product(str(pid), reviews, annotated, segment):
                    counts["total"] += 1
                    counts["with_local_reasons"] += bool(baseline_decision(units)["candidate"])
                    if not reason:
                        continue
                    counts["eligible"] += 1
                    counts[reason] += 1
                    key = json.dumps([str(pid), str(row["review_id"])], separators=(",", ":"))
                    payload = dict(text=row["analysis_text"], units=units, rating=row.get("rating"),
                                   product_name=row.get("product_name"))
                    cx.execute("INSERT INTO work VALUES (?, ?, ?, NULL)",
                               (key, PRIORITY[reason], json.dumps(payload, ensure_ascii=False, allow_nan=False)))
            if metadata.get("reviews", counts["total"]) != counts["total"]:
                raise ValueError("The planned review count differs from the verified source snapshot")
            latest = dict(metadata, version=PLAN_VERSION, counts=dict(counts))
            cx.execute("INSERT INTO plan VALUES (1, ?)", (json.dumps(latest, allow_nan=False),))
        return self.summary()

    def metadata(self):
        with self.connection() as cx:
            row = cx.execute("SELECT metadata FROM plan WHERE id=1").fetchone()
        if not row:
            raise ValueError("Plan this backfill before running it")
        meta = json.loads(row[0])
        if meta["version"] != PLAN_VERSION:
            raise ValueError("This job uses a different backfill plan version")
        return meta

    def pending(self, limit):
        with self.connection() as cx:
            options = cx.execute(
                "SELECT review_key,payload FROM work WHERE result IS NULL ORDER BY priority, review_key LIMIT ?", (limit,)
            ).fetchall()
        return [(key, json.loads(payload)) for key, payload in options]

    def bind_provider(self, model_name):
        with self.connection() as cx:
            cx.execute("BEGIN IMMEDIATE")
            (encoded,) = cx.execute("SELECT metadata FROM plan WHERE id=1").fetchone()
            meta = json.loads(encoded)
            if meta.get("claude_model", model_name) != model_name:
                raise ValueError("Resume with the Claude model registered to this backfill job")
            if "claude_model" not in meta:
                meta["claude_model"] = model_name
                cx.execute("UPDATE plan SET metadata=? WHERE id=1", (json.dumps(meta),))

    def finish(self, key, result):
        # Keep verifiable positions and labels. The original segment is already in the private plan.
        evidence = [{name: row[name] for name in ("aspect", "start", "end")} for row in result["evidence"]]
        record = dict(candidate=result["candidate"], evidence=evidence, usage=result["usage"])
        with self.connection() as cx:
            cx.execute("UPDATE work SET result=? WHERE review_key=? AND result IS NULL",
                       (json.dumps(record, allow_nan=False), key))

    def summary(self):
        meta = self.metadata()
        usage = Counter(dict.fromkeys(USAGE, 0))
        with self.connection() as cx:
            completed = 0
            for (result,) in cx.execute("SELECT result FROM work WHERE result IS NOT NULL"):
                usage.update(json.loads(result)["usage"])
                completed += 1
        return dict(revision=meta["revision"], claude_model=meta.get("claude_model"),
                    **meta["counts"], completed=completed, remaining=meta["counts"]["eligible"] - completed,
                    usage=dict(usage), usage_scope="completed_reviews")


def process_batch(state, session, model, annotate, *, max_reviews):
    if type(max_reviews) is not int or not 1 <= max_reviews <= 1000:
        raise ValueError("Batch must contain between 1 and 1000 reviews")
    if model.checkpoint_id != state.metadata()["checkpoint_id"]:
        raise ValueError("The local model differs from this backfill's verified checkpoint")
    state.bind_provider(session.provider.model)
    status = "batch_finished"
    for key, row in state.pending(max_reviews):
        result = session.review(
            row["text"], row["units"], model, annotate,
            rating=row["rating"], product_name=row["product_name"],
        )
        status = result["status"]
        if status not in ("completed", "cached"):
            break
        state.finish(key, result)
    return dict(state.summary(), run_status=status, last_batch_usage=session.finish())


def _jsonl(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _same_model_products(metadata, products, repo_path):
    # Some products in a daily report reuse an older upstream checkpoint.
    # Classify those again locally so a single checkpoint controls routing.
    target = metadata["checkpoint_id"]
    analyzer = model = None
    for pid, reviews, units_path in products:
        if metadata["product_checkpoints"][pid] == target:
            yield pid, reviews, _jsonl(units_path)
            continue
        if model is None:
            from hybrid_benchmark_adapter import runtime

            analyzer, model = runtime(str(repo_path.resolve()))
            if model.checkpoint_id != target:
                raise ValueError("The source and local classifier checkpoints do not match")
        names = analyzer.product_names(pid) | {row["product_name"] for row in reviews if row.get("product_name")}
        annotations = []
        for at in range(0, len(reviews), 256):
            batch = reviews[at:at + 256]
            annotations.extend(analyzer.annotate_units(analyzer.units_of(batch, names), model))
        yield pid, reviews, annotations


def run(args):
    private_root = args.cache.resolve() / "pipeline"
    state = BackfillState(private_root / "backfill" / (args.job + ".sqlite3"))
    if args.action != "plan" and not state.path.is_file():
        raise ValueError("Create the local plan first")
    if args.action == "plan":
        if args.repo is None:
            raise ValueError("Planning requires the pinned BiBi checkout")
        from backfill_inputs import installed_snapshot

        source = args.repo.resolve()
        head = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
        if head != SOURCE_COMMIT:
            raise ValueError("Backfill requires the pinned local BiBi source")
        sys.path.insert(0, str(source / "src"))
        from bibi_reviews.units import units as kiwi_units
        from kiwipiepy import Kiwi

        kiwi = Kiwi()
        with SingletonLock(args.cache.resolve() / "worker.lock"):
            metadata, products = installed_snapshot(args.cache)
            materialized = _same_model_products(metadata, products, args.repo)
            result = state.plan(metadata, materialized, lambda text: kiwi_units(kiwi, text, True))
    elif args.action == "run":
        if args.repo is None:
            raise ValueError("Comparison requires the pinned BiBi checkout")
        if state.summary()["remaining"] == 0:
            return dict(state.summary(), run_status="complete")
        session = from_environment(private_root / "hybrid", explicit=True)
        from hybrid_benchmark_adapter import runtime

        analyzer, model = runtime(str(args.repo.resolve()))
        with SingletonLock(args.cache.resolve() / "worker.lock"):
            result = process_batch(state, session, model, analyzer.annotate_units, max_reviews=args.max_reviews)
    else:
        result = state.summary()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "status", "run"))
    parser.add_argument("--cache", type=Path, required=True, help="Existing analysis worker cache")
    parser.add_argument("--repo", type=Path, help="Pinned BiBi source")
    parser.add_argument("--job", default="existing-reviews")
    parser.add_argument("--max-reviews", type=int, default=25)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,50}", args.job):
        parser.error("Invalid job name")
    try:
        print(json.dumps(run(args), ensure_ascii=False, indent=2))
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError,
            AlreadyRunning, ImportError, KeyError):
        print("Backfill could not run. Plan from the last complete local snapshot and check the local model and Claude setup.",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
