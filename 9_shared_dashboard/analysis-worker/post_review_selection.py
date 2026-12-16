"""Choose difficult reviews after the local classifier has produced its opinions."""

from collections import defaultdict

from hybrid_preprocess import CONTEXT, MAX_REVIEW_CHARS, MAX_UNITS, SUBSCRIPTION_CONTRAST, SUBSCRIPTION_ISSUES


def select_candidate(text, spans, model_rows, rating):
    """Return a Claude batch priority (smallest first), or None for routine reviews."""
    if not spans or len(spans) > MAX_UNITS or len(text) > MAX_REVIEW_CHARS:
        return None

    sentiments = defaultdict(set)
    for row in model_rows:
        for aspect, label in row.get("aspect_sentiments", {}).items():
            sentiments[aspect].add(label)
    negatives = {aspect for aspect, labels in sentiments.items() if "NEG" in labels}
    specific = negatives - {"overall_satisfaction"}
    signals = sum(bool(pattern.search(text)) for pattern in SUBSCRIPTION_ISSUES)
    high_rating = type(rating) in (int, float) and 4 <= rating <= 5

    if signals >= 2 and len(specific) < signals:
        return 0
    if signals and not specific:
        return 1 if high_rating else 2
    if high_rating and negatives:
        # A single, confident local NEG can still describe a different purchase or a hypothetical defect.
        return 1 if negatives & {"cooking_result", "texture", "description_match", "overall_satisfaction"} else 2
    if any("REVIEW" in labels or "MIXED" in labels or {"POS", "NEG"} <= labels
           for labels in sentiments.values()):
        return 3
    if negatives and not specific:
        return 4
    if not negatives and CONTEXT.search(text) and (high_rating or SUBSCRIPTION_CONTRAST.search(text)):
        return 5
    return None
