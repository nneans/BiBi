"""③ predictions: Kiwi units of each review, their aspects and per-aspect sentiments, totals per product."""
from collections import defaultdict
import hashlib
import json

import numpy as np


def segment_reviews(reviews):
    """Kiwi units of analysis_text, with offsets into it."""
    from kiwipiepy import Kiwi
    from bibi_reviews.units import units
    kiwi = Kiwi()
    result = []
    for review in reviews:
        text = review['analysis_text']
        for start, end in units(kiwi, text, True):
            if not text[start:end].strip():
                continue
            identity = [str(review['product_id']), str(review['review_id']), text, start, end]
            result.append({**review, 'unit': text[start:end], 'start': start, 'end': end,
                           'offset_basis': 'analysis_text',
                           'unit_id': hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()})
    return result


def annotate_units(rows, model):
    """Per unit: the aspects it mentions and each one's own sentiment (REVIEW when unsure or untrained)."""
    if not rows:
        return []
    policy = model.info.get('decision_policy')
    if policy is not None:
        from bibi_reviews.decision_policy import validate_policy
        correct_factual_expiry = validate_policy(policy)
    # The classifier only sees unit text; repeated text shares scores, never review identity.
    text_index = {text: i for i, text in enumerate(dict.fromkeys(r['unit'] for r in rows))}
    scores = model.predict(list(text_index))
    labels, states = model.info['aspect_labels'], model.info['sentiment_labels']
    expected = {'aspect': (len(text_index), len(labels)), 'sentiment': (len(text_index), len(labels), len(states))}
    for key, shape in expected.items():
        values = scores[key]
        if values.shape != shape or not np.isfinite(values).all() or (values < 0).any() or (values > 1).any():
            raise ValueError(f'Invalid {key} model outputs')
    if not np.allclose(scores['sentiment'].sum(-1), 1, atol=1e-4):
        raise ValueError('Invalid sentiment probability sums')
    training = model.info.get('training', {})
    positives = training.get('aspect_positive_counts', [0] * len(labels))
    negatives = training.get('aspect_negative_counts', [0] * len(labels))
    support = training.get('aspect_sentiment_counts', [[0] * len(states) for _ in labels])
    if len(positives) != len(labels) or len(negatives) != len(labels) or np.asarray(support).shape != (len(labels), len(states)):
        raise ValueError('Invalid training support metadata')
    supported = [p > 0 and n > 0 for p, n in zip(positives, negatives)]
    threshold, polarity_threshold = model.info['aspect_threshold'], model.info['sentiment_threshold']
    if not 0 <= threshold <= 1 or not 0 <= polarity_threshold <= 1:
        raise ValueError('Invalid prediction thresholds')
    result = []
    for row in rows:
        i = text_index[row['unit']]
        a, s = scores['aspect'][i], scores['sentiment'][i]
        selected = [j for j, value in enumerate(a) if supported[j] and value >= threshold]
        sentiments, details = {}, []
        for j in selected:
            k = int(s[j].argmax())
            label = states[k] if support[j][k] > 0 and s[j, k] >= polarity_threshold else 'REVIEW'
            sentiments[labels[j]] = label
            details.append({'aspect': labels[j], 'sentiment': label, 'aspect_score': float(a[j]),
                            'sentiment_score': float(s[j, k]),
                            'review_reason': ('unsupported_state' if support[j][k] == 0 else 'low_score')
                                             if label == 'REVIEW' else None})
        result.append({**row, 'aspects': list(sentiments), 'aspect_sentiments': sentiments, 'opinions': details,
                       'sentiment': None, 'pred': None, 'unit_status': 'assigned' if selected else 'unassigned',
                       'aspect_scores': dict(zip(labels, map(float, a))),
                       'aspect_sentiment_scores': {label: dict(zip(states, map(float, values))) for label, values in zip(labels, s)},
                       'unsupported_aspects': [label for label, ready in zip(labels, supported) if not ready],
                       'prediction_status': 'uncalibrated', 'model_status': model.info['status'],
                       'schema_id': model.info.get('schema', {}).get('id'), 'checkpoint_id': model.checkpoint_id})
    if policy is not None:
        result = [{**correct_factual_expiry(row), 'decision_policy': policy['id']} for row in result]
    return result


def iter_opinions(row):
    """One sentiment per aspect; a unit with no assigned aspect counts once as (미배정)/REVIEW."""
    yield from (row['aspect_sentiments'] or {'(미배정)': 'REVIEW'}).items()


def summarize_units(rows):
    """Units, reviews and purchases per (product, aspect, sentiment)."""
    buckets = defaultdict(lambda: {'units': 0, 'reviews': set(), 'purchases': set()})
    for row in rows:
        for aspect, sentiment in iter_opinions(row):
            bucket = buckets[str(row['product_id']), aspect, sentiment]
            bucket['units'] += 1
            bucket['reviews'].add(str(row['review_id']))
            bucket['purchases'].add(str(row.get('purchase_id') or row.get('voice') or row['review_id']))
    return [{'product_id': product, 'aspect': aspect, 'sentiment': sentiment,
             'units': value['units'], 'reviews': len(value['reviews']), 'purchases': len(value['purchases']),
             'prediction_status': 'uncalibrated'}
            for (product, aspect, sentiment), value in sorted(buckets.items())]
