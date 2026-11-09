"""Complaint prevalence among purchases with a review in each observation period."""
from collections import defaultdict


def period_context(reviews):
    by_month = defaultdict(set)
    for review in reviews:
        by_month[review['created_at'][:7]].add(review['purchase_id'])
    if not by_month:
        return {'months': [], 'recent_months': [], 'voices_by_month': {},
                'recent_voices': set(), 'earlier_voices': set()}
    start, end = min(by_month), max(by_month)
    first = int(start[:4]) * 12 + int(start[5:]) - 1
    last = int(end[:4]) * 12 + int(end[5:]) - 1
    month = lambda n: f'{n // 12:04d}-{n % 12 + 1:02d}'
    months = [month(n) for n in range(first, last + 1)]
    recent = [month(n) for n in range(last - 2, last + 1)]
    return {'months': months, 'recent_months': recent,
            'voices_by_month': {m: by_month[m] for m in months},
            'recent_voices': set().union(*(by_month[m] for m in months if m in recent)),
            'earlier_voices': set().union(*(by_month[m] for m in months if m not in recent))}


def complaint_counts(rows, context):
    recent, earlier = set(), set()
    for row in rows:
        if row['voice'] not in context['voices_by_month'].get(row['month'], set()):
            raise ValueError('Complaint purchase is not in its review-month denominator')
        (recent if row['month'] in context['recent_months'] else earlier).add(row['voice'])
    n_recent, n_earlier = len(context['recent_voices']), len(context['earlier_voices'])
    r = 100 * len(recent) / n_recent if n_recent else None
    e = 100 * len(earlier) / n_earlier if n_earlier else None
    pvalue = None
    if not n_recent or not n_earlier:
        status = 'insufficient_periods'
    elif context['recent_voices'] & context['earlier_voices']:
        status = 'overlapping_purchases'
    else:
        from scipy.stats import fisher_exact
        pvalue = float(fisher_exact([[len(recent), n_recent - len(recent)],
                                    [len(earlier), n_earlier - len(earlier)]], alternative='greater').pvalue)
        status = 'fisher_exact'
    return {'voices': len(recent | earlier), 'recent_voices': len(recent), 'earlier_voices': len(earlier),
            'per_100_voices_recent': r, 'per_100_voices_earlier': e,
            'change_pp': r - e if r is not None and e is not None else None,
            'p_rising': pvalue, 'test_status': status}
