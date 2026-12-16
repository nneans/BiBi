"""Subdivide existing quantity evidence without changing a learned aspect."""

from keyword_groups import quantity_subreasons as infer_subreasons


LABELS = {'size': '크기', 'weight': '중량', 'count': '수량'}
PARENT_LABEL = '크기·중량·수량'
SIDES = ('NEG', 'POS')


def evidence_subreasons(row):
    sentiment = row['aspect_sentiments'].get('quantity')
    if sentiment not in SIDES:
        return ()
    codes = row.get('quantity_subreasons')
    if codes is None:
        codes = infer_subreasons(row['unit'], sentiment)
    return tuple(code for code in LABELS if code in codes)


def summarize_quantity(units):
    """Count distinct purchases per subtype and sentiment from their exact units."""
    parents = {side: set() for side in SIDES}
    details = {code: {side: set() for side in SIDES} for code in LABELS}
    unit_count = 0
    for unit in units:
        unit_count += 1
        side = unit['aspect_sentiments'].get('quantity')
        if side not in SIDES:
            continue
        purchase = unit.get('voice') or unit.get('purchase_id') or unit['review_id']
        parents[side].add(purchase)
        for code in evidence_subreasons(unit):
            details[code][side].add(purchase)
    subreasons = {code: [len(sides[side]) for side in SIDES] for code, sides in details.items() if any(sides.values())}
    return [len(parents[side]) for side in SIDES], subreasons, unit_count


def subtype_snapshot(by_product, covered, expected):
    return dict(labels=LABELS, p=by_product, basis='purchases', coverage=dict(
        kind='complete' if covered == expected else 'partial', products=covered, total_products=expected))
