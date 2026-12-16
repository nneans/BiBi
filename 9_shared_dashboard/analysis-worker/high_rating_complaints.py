"""Review-level drilldown over final BiBi aspect decisions and exact original review text."""

from datetime import date, datetime, timedelta, timezone
from numbers import Integral

from quantity_subreasons import evidence_subreasons


SEOUL = timezone(timedelta(hours=9))


def _local_date(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if isinstance(value, datetime):
        return (value.astimezone(SEOUL) if value.tzinfo is not None else value).date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    raise ValueError('Invalid original review date')


def _add_evidence(findings, code, text):
    examples = findings.setdefault(code, [])
    if text not in examples:
        examples.append(text)


def product_complaints(pid, originals, units, aspect_codes):
    """Keep exact review identity (including independent follow-ups), not purchase-level sentiment."""
    source, findings = {}, {}
    for row in originals:
        rid = str(row['review_id'])
        score = row['rating']
        if not rid or rid in source or str(row['product_id']) != pid:
            raise ValueError('Missing, repeated or misattributed original review')
        if isinstance(score, bool) or not isinstance(score, Integral) or not 1 <= score <= 5:
            raise ValueError('Invalid original rating')
        source[rid] = row
    for unit in units:
        rid = str(unit['review_id'])
        if rid not in source or str(unit['product_id']) != pid:
            raise ValueError('Model unit has no matching original in the same product')
        if source[rid]['rating'] < 4:
            continue
        for code, decision in unit['aspect_sentiments'].items():
            if decision != 'NEG':
                continue
            if code not in aspect_codes:
                raise ValueError('Unknown negative aspect in model output')
            quote = unit['unit']
            if not isinstance(quote, str) or not quote.strip():
                raise ValueError('Negative decision has no model evidence')
            aspects, subtypes = findings.setdefault(rid, ({}, {}))
            _add_evidence(aspects, code, quote)
            if code == 'quantity':
                for subtype in evidence_subreasons(unit):
                    _add_evidence(subtypes, subtype, quote)
    result = []
    for rid, (aspects, subtypes) in findings.items():
        if len(aspects) > 1:
            aspects.pop('overall_satisfaction', None)
        row = source[rid]
        raw = row['review_text_raw']
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError('A model complaint has no original text')
        result.append(dict(id=rid, pid=pid, date=_local_date(row['created_at']), rating=int(row['rating']),
                           text=raw, reasons=aspects, subreasons=subtypes))
    return sorted(result, key=lambda row: (row['date'], row['id']), reverse=True)


def index_product(rows, uploaded_ids):
    """Compact unique membership index; evidence is loaded only when a review is displayed."""
    entries = []
    seen = set()
    for row in rows:
        rid = row['id']
        reasons = sorted(row['reasons'])
        if rid in seen or not reasons or (len(reasons) > 1 and 'overall_satisfaction' in reasons):
            raise ValueError('Invalid high-rating review membership')
        seen.add(rid)
        entries.append([rid, row['date'], row['rating'], reasons, sorted(row['subreasons']), rid in uploaded_ids])
    return sorted(entries, key=lambda entry: (entry[1], entry[0]), reverse=True)
