"""Run the same three analysis arms on a private reference sample."""

from functools import lru_cache
from pathlib import Path
import subprocess
import sys

from hybrid_preprocess import baseline_decision, from_environment, risk_reason, supplied_units
from pipeline import SOURCE_COMMIT, _module, inference_device, model_identity


@lru_cache(maxsize=1)
def runtime(path):
    root = Path(path).resolve()
    commit = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    if commit != SOURCE_COMMIT:
        raise ValueError("Benchmark requires the pinned upstream BiBi source")
    sys.path.insert(0, str(root / "src"))
    from bibi_reviews.paths import ROOT
    if ROOT.resolve() != root:
        raise ValueError("BiBi was imported from a different source checkout")
    analyzer = _module("bibi_hybrid_benchmark", root / "6_analysis" / "analyze_product.py")
    device = inference_device() or ("cuda" if analyzer.torch.cuda.is_available() else "cpu")
    model = analyzer.JointModel.load(analyzer.JOINT_MODEL, device=device)
    if model.checkpoint_id != model_identity(root):
        raise ValueError("Benchmark loaded a different KcELECTRA + LoRA checkpoint")
    return analyzer, model


def prepared_reviews(samples, analyzer, model):
    from collections import defaultdict
    from bibi_reviews.text_clean import clean_review

    reviews, groups, aliases = [], defaultdict(list), defaultdict(set)
    for row in samples:
        raw = row["raw_txt"]
        text = clean_review(raw)
        if row.get("analysis_text", text) != text:
            raise ValueError("Benchmark text no longer matches BiBi normalization")
        rid, pid = str(row["review_id"]), str(row["product_id"])
        review = dict(
            review_id=rid, product_id=pid, purchase_id=str(row.get("purchase_id") or rid),
            created_at=str(row.get("review_date") or ""), analysis_text=text,
        )
        reviews.append(review)
        groups[pid].append(review)
        if row.get("product_name"):
            aliases[pid].add(row["product_name"])
    original = []
    for pid, group in groups.items():
        original.extend(analyzer.units_of(group, analyzer.product_names(pid) | aliases[pid]))
    annotated = defaultdict(list)
    for row in analyzer.annotate_units(original, model):
        annotated[row["product_id"], row["review_id"]].append(row)
    for row, review in zip(samples, reviews, strict=True):
        text = review["analysis_text"]
        spans = analyzer.kiwi_units(analyzer.kiwi, text, True)
        units = supplied_units(text, annotated[review["product_id"], review["review_id"]], spans)
        yield row, text, units


def run(arm, samples, *, repo_path, cache_path):
    if arm not in ("baseline", "hybrid", "claude"):
        raise ValueError("Unknown benchmark arm")
    session = from_environment(cache_path, explicit=True) if arm != "baseline" else None
    analyzer, model = runtime(str(Path(repo_path).resolve()))
    for row, text, units in prepared_reviews(samples, analyzer, model):
        rating = row.get("rating", row.get("r"))
        if session is None:
            result = baseline_decision(units)
        else:
            result = session.review(text, units, model, analyzer.annotate_units, mode=arm, rating=rating,
                                    product_name=row.get("product_name"))
            if (arm == "claude" and result["status"] not in ("completed", "cached")) or (
                arm == "hybrid" and risk_reason(text, units, rating) and result["status"] in ("budget", "provider_error")
            ):
                raise RuntimeError("Claude arm incomplete. Check its credential, model, daily cap and network.")
        yield dict(audit_id=row["audit_id"], **result)
