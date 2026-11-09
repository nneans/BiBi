"""Which per-product analysis results are current.

6_analysis/analyze_product.py writes results/<model checkpoint id[:12]>/<product_id>/ (report.json, units.jsonl).
results/ also keeps runs of earlier models for comparison, so "the newest folder" is not a safe rule (a checkout
gives every file the same age). The current results are the current model's folder (paths.JOINT_MODEL, the
factual-expiry-v2 release: products rerun after a review upload land here) and, for a product not rerun since,
the full run of the model it was released from (same neural weights, 7110934fbf36). Change CURRENT_RUNS together
with paths.JOINT_MODEL.
"""
from bibi_reviews.paths import ANALYSIS

RESULTS = ANALYSIS / 'results'
CURRENT_RUNS = ('484fc725cf46', '7110934fbf36')  # first found wins


def current_results():
    """product_id -> its current result folder (one that has report.json)."""
    found = {}
    for run in reversed(CURRENT_RUNS):
        for report in (RESULTS / run).glob('*/report.json'):
            found[report.parent.name] = report.parent
    return found
