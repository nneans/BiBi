"""Training rows for the shared model: gold opinions -> Kiwi units with aspect / sentiment targets and unknown masks."""
import hashlib
import json
from collections import Counter, defaultdict

from bibi_reviews.aspect_schema import ASPECT_SENTIMENTS, GOLD_ASPECTS, GOLD_SENTIMENTS, aspect_profile


def normalize_aspect_rows(rows, aspect_labels):
    """Observed aspect cells and per-aspect sentiments, with independent unknown masks."""
    labels, result = list(aspect_labels), []
    allowed = set(labels)
    if not allowed or len(allowed) != len(labels):
        raise ValueError('Unique nonempty aspect schema required')
    for i, row in enumerate(rows):
        if not isinstance(row.get('unit'), str) or not row['unit'].strip():
            raise ValueError(f'Row {i}: nonempty unit required')
        if row.get('sentiment') is not None:
            raise ValueError(f'Row {i}: use aspect_sentiments, not one sentiment for the whole unit')
        if not isinstance(row.get('aspects'), list) or not isinstance(row.get('known_aspects'), list):
            raise ValueError(f'Row {i}: aspects and known_aspects lists required')
        positive, known = set(row['aspects']), set(row['known_aspects'])
        if not positive <= known or not known <= allowed or not known:
            raise ValueError(f'Row {i}: positive outside known_aspects or invalid schema')
        if row.get('aspect_source') not in {'human', 'project_gold'} or row.get('aspect_confirmed') is not True:
            raise ValueError(f'Row {i}: confirmed human/project gold required')
        sentiments = row.get('aspect_sentiments', {})
        if not isinstance(sentiments, dict) or not set(sentiments) <= positive:
            raise ValueError(f'Row {i}: sentiment needs a known positive aspect')
        if any(s not in ASPECT_SENTIMENTS for s in sentiments.values()):
            raise ValueError(f'Row {i}: invalid sentiment; uncertainty/REVIEW is not NONE')
        result.append({**row, 'sentiment': None,
                       'aspect_target': [float(a in positive) for a in labels],
                       'aspect_mask': [float(a in known) for a in labels],
                       'aspect_sentiment_target': [ASPECT_SENTIMENTS.index(sentiments[a]) if a in sentiments else -100
                                                   for a in labels]})
    if not result:
        raise ValueError('Empty training data')
    return result


def supervision_counts(rows, n_aspects):
    """Counts from observed training targets only; no guessed negatives or sentiment states."""
    positive, negative = [0] * n_aspects, [0] * n_aspects
    sentiments = [[0] * len(ASPECT_SENTIMENTS) for _ in range(n_aspects)]
    for row in rows:
        for i, (target, known) in enumerate(zip(row['aspect_target'], row['aspect_mask'])):
            if known:
                (positive if target else negative)[i] += 1
        for i, target in enumerate(row['aspect_sentiment_target']):
            if target != -100:
                sentiments[i][target] += 1
    return {'aspect_positive_counts': positive, 'aspect_negative_counts': negative,
            'aspect_known_counts': [p + n for p, n in zip(positive, negative)],
            'aspect_sentiment_counts': sentiments}


def prepare_aspect_gold(reviews=None, *, assume_complete=False):
    """Gold opinion spans -> Kiwi units (no span extractor is trained).

    An unlabelled aspect counts as absent only in a complete review: aspects_complete=True, or every finished
    review when assume_complete=True. Units touched by an unsafe opinion keep unknown aspects.
    """
    from kiwipiepy import Kiwi
    from bibi_reviews.paths import GOLD
    from bibi_reviews.units import units
    reviews = json.loads(GOLD.read_text(encoding='utf-8'))['reviews'] if reviews is None else reviews
    profile = aspect_profile()
    labels = [a['code'] for a in profile['aspects']]
    kiwi, rows, excluded, details = Kiwi(), [], Counter(), []

    def skip(reason, review_id, opinion=None):
        excluded[reason] += 1
        details.append({'review_id': str(review_id), 'reason': reason, 'opinion': opinion})

    for review in reviews:
        rid, text = str(review['review_id']), review['text']
        if review.get('done') is not True:
            skip('unfinished_review', rid)
            continue
        spans = units(kiwi, text, True)
        targets, unsafe = defaultdict(lambda: defaultdict(set)), set()
        for opinion in review.get('opinions', []):
            evidence = opinion.get('evidence', '')
            at = text.find(evidence) if evidence else -1
            if at < 0 or text.find(evidence, at + 1) >= 0:
                skip('ambiguous_evidence' if at >= 0 else 'missing_evidence', rid, opinion)
                unsafe.update(range(len(spans)))
                aspect = GOLD_ASPECTS.get(opinion.get('aspect'))
                if aspect is not None and opinion.get('target') == '이 상품':
                    # location unknown: this aspect is unknown in every unit of the review
                    for i in range(len(spans)):
                        targets[i][aspect].add('UNKNOWN')
                continue
            end = at + len(evidence)
            overlap = [i for i, (s, e) in enumerate(spans) if min(e, end) > max(s, at)]
            owner = [i for i in overlap if spans[i][0] <= at and end <= spans[i][1]]
            if opinion.get('target') != '이 상품':
                skip('other_target', rid, opinion)
                unsafe.update(overlap)
                continue
            aspect = GOLD_ASPECTS.get(opinion.get('aspect'))
            sentiment = GOLD_SENTIMENTS.get(opinion.get('sentiment'))
            reason = ('non_attribute_purchase_intent' if opinion.get('aspect') == '재구매' else
                      'unknown_aspect' if aspect is None else
                      'uncertain_sentiment' if sentiment is None else
                      'cross_unit_evidence' if len(owner) != 1 else None)
            if reason:
                skip(reason, rid, opinion)
                unsafe.update(overlap)
                # uncertain opinion: its aspect is unknown in the units it touches
                if aspect is not None:
                    for i in overlap:
                        targets[i][aspect].add('UNKNOWN')
                continue
            targets[owner[0]][aspect].add(sentiment)
        for i, (start, end) in enumerate(spans):
            sentiments = {}
            for aspect, states in targets[i].items():
                if 'UNKNOWN' in states:
                    continue
                if len(states) == 1:
                    sentiments[aspect] = next(iter(states))
                elif states <= {'POS', 'NEG', 'MIXED'}:
                    sentiments[aspect] = 'MIXED'
                else:
                    skip('conflicting_sentiments', rid, {'aspect': aspect, 'states': sorted(states)})
                    unsafe.add(i)
            positive = [a for a in labels if a in sentiments]
            complete = assume_complete or review.get('aspects_complete') is True
            known = labels if complete and i not in unsafe else positive
            if not known:
                continue
            identity = json.dumps([rid, text, start, end], ensure_ascii=False)
            rows.append({'review_id': rid, 'product_id': review.get('product_id'),
                         'review_text': text, 'unit': text[start:end], 'start': start, 'end': end,
                         'offset_basis': 'gold_text', 'unit_id': hashlib.sha256(identity.encode()).hexdigest(),
                         'aspects': positive, 'known_aspects': list(known), 'aspect_sentiments': sentiments,
                         'aspect_source': 'project_gold', 'aspect_confirmed': True,
                         'label_source': review.get('label_source'), 'user_check_ids': review.get('user_check_ids', []),
                         'schema_id': profile['id']})
    counts = supervision_counts(normalize_aspect_rows(rows, labels), len(labels)) if rows else {}
    return rows, {'schema_id': profile['id'], 'reviews': len(reviews), 'units': len(rows),
                  'excluded': dict(excluded), 'exclusions': details, 'supervision': counts,
                  'absence_policy': ('every finished review is exhaustively labelled' if assume_complete
                                     else 'absent only in reviews with aspects_complete=True'),
                  'purpose': 'training preparation; not an independent evaluation set'}

