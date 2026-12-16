"""Bind human decisions to exact source reviews and verify their model output."""

from pathlib import Path
import re

from production_hybrid import ASPECTS, install_annotation_hook, review_key, text_hash


UUID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
SHA256 = re.compile(r'[0-9a-f]{64}')
QUANTITY_SUBREASONS = ('size', 'weight', 'count')


class UnmappableReviewerEvidence(ValueError):
    """Exact raw evidence cannot be mapped uniquely to normalized analysis text."""


def correction_policy():
    return text_hash(Path(__file__).read_text(encoding='utf-8'))


def correction_digest(ids):
    if any(not isinstance(value, str) or not UUID.fullmatch(value) for value in ids) or len(ids) != len(set(ids)):
        raise ValueError('Invalid or repeated reviewer correction ID.')
    return text_hash('\n'.join(sorted(ids)))


def _unique_start(text, quote, message, error=ValueError):
    start = text.find(quote)
    if not quote or start < 0 or text.find(quote, start + 1) >= 0:
        raise error(message)
    return start


def _bind_review(correction, row, cleaner):
    raw = row['review_text_raw']
    text = row['analysis_text']
    if (not isinstance(raw, str) or not isinstance(text, str)
            or text_hash(raw) != correction['source_text_sha256'] or cleaner(raw) != text):
        raise ValueError('Reviewer correction does not match the frozen source review text.')
    if not text:
        raise UnmappableReviewerEvidence('Reviewer source has no normalized analysis text.')
    evidence = []
    for match in correction['evidence']:
        if not isinstance(match, dict) or set(match) not in ({'aspect', 'quote'}, {'aspect', 'quote', 'subreason'}):
            raise ValueError('Invalid reviewer correction evidence.')
        aspect, quote = match['aspect'], match['quote']
        if not isinstance(aspect, str) or aspect not in ASPECTS or not isinstance(quote, str):
            raise ValueError('Unknown reviewer reason or invalid quote.')
        if 'subreason' in match and (aspect != 'quantity' or match['subreason'] not in QUANTITY_SUBREASONS):
            raise ValueError('Unknown quantity subreason or incompatible parent reason.')
        _unique_start(raw, quote, 'Reviewer quote does not occur uniquely in the exact source review.')
        clean_quote = cleaner(quote)
        start = _unique_start(text, clean_quote, 'Reviewer quote does not occur uniquely in normalized text.',
                              UnmappableReviewerEvidence)
        span = dict(start=start, end=start + len(clean_quote), aspect=aspect)
        if 'subreason' in match:
            span['subreason'] = match['subreason']
        if span in evidence:
            raise UnmappableReviewerEvidence('Repeated reviewer evidence span.')
        evidence.append(span)
    return dict(review_id=correction['review_id'], source_text_sha256=correction['source_text_sha256'], analysis_hash=text_hash(text),
                evidence=sorted(evidence, key=lambda row: (row['start'], row['end'], row['aspect'], row.get('subreason', ''))))


def bind_corrections(requested, rows, cleaner):
    """Resolve the claim's decisions against canonical local rows without guessing a match."""
    if not isinstance(requested, list) or any(not isinstance(row, dict) for row in requested):
        raise ValueError('Invalid reviewer correction snapshot.')
    correction_digest([row.get('id') for row in requested])
    targets = {}
    for correction in requested:
        pid, rid = correction.get('product_id'), correction.get('review_id')
        source = correction.get('source_text_sha256')
        if (not all(isinstance(value, str) and value and value.strip() == value for value in (pid, rid))
                or not isinstance(source, str) or not SHA256.fullmatch(source)):
            raise ValueError('Invalid reviewer correction source identity.')
        key = pid, rid
        decision, evidence = correction.get('decision'), correction.get('evidence')
        if (key in targets or decision not in ('dismiss', 'correct') or not isinstance(evidence, list)
                or bool(evidence) != (decision == 'correct')):
            raise ValueError('Invalid or repeated reviewer decision.')
        targets[key] = correction
    bound = {}
    remaining = set(targets)
    for row in rows if targets else ():
        pid, rid = str(row['product_id']), str(row['review_id'])
        correction = targets.get((pid, rid))
        if correction is None:
            continue
        if (pid, rid) not in remaining:
            raise ValueError('Reviewer correction matched multiple source reviews.')
        remaining.remove((pid, rid))
        result = _bind_review(correction, row, cleaner)
        bound.setdefault(pid, {})[review_key(pid, rid, row['analysis_text'])] = result
    if remaining:
        raise ValueError('Reviewer correction refers to a missing source review.')
    return bound


def install_correction_hook(analyzer, prepared, audited, reviewer):
    """Apply reviewer overrides after all model context and verify exact final NEG spans."""
    install_annotation_hook(analyzer, prepared, {**audited, **reviewer})
    annotate = analyzer.annotate_units
    reviewer_ids = {record['review_id'] for record in reviewer.values()}
    expected = {key: {(span['start'], span['end'], span['aspect']) for span in record['evidence']}
                for key, record in reviewer.items()}
    subreasons = {}
    for key, record in reviewer.items():
        for evidence in record['evidence']:
            if 'subreason' in evidence:
                subreasons.setdefault((key, evidence['start'], evidence['end']), set()).add(evidence['subreason'])

    def verify(rows, model):
        seen = {}
        output = []
        for row in annotate(rows, model):
            if str(row['review_id']) in reviewer_ids:
                key = review_key(row['product_id'], row['review_id'], row['analysis_text'])
                if key not in reviewer:
                    raise ValueError('Reviewer correction resolved to different normalized analysis text.')
                if key not in seen:
                    raw = row.get('review_text')
                    if not isinstance(raw, str) or text_hash(raw) != reviewer[key]['source_text_sha256']:
                        raise ValueError('Reviewer correction source text changed before classification.')
                seen.setdefault(key, set()).update(
                    (row['start'], row['end'], aspect)
                    for aspect, state in row['aspect_sentiments'].items() if state == 'NEG')
                row = dict(row, review_update_source='reviewer_correction')
                typed = subreasons.get((key, row['start'], row['end']))
                if typed:
                    row['quantity_subreasons'] = [code for code in QUANTITY_SUBREASONS if code in typed]
            output.append(row)
        if seen != expected:
            raise ValueError('A required reviewer correction was not applied to the model output.')
        return output

    analyzer.annotate_units = verify
