"""Persist only current, source-bound Claude suggestions for the human review inbox."""

from collections import defaultdict
import hashlib
import json


CACHE_FILE = 'post-review-suggestions.json'


def product_hint(name):
    from claude_client import MAX_PRODUCT_HINT_CHARS
    from hybrid_preprocess import CONTACT
    return CONTACT.sub('[가림]', name).strip()[:MAX_PRODUCT_HINT_CHARS] if isinstance(name, str) else ''


def _negative_spans(units):
    return sorted({(unit['start'], unit['end'], aspect) for unit in units
                   for aspect, label in unit['aspect_sentiments'].items() if label == 'NEG'})


def model_signature(units):
    return hashlib.sha256(json.dumps(_negative_spans(units), separators=(',', ':')).encode()).hexdigest()


def load_suggestions(path):
    if not path.exists():
        return {}
    data = json.loads(path.read_bytes())
    if data.get('schema') != 1 or not isinstance(data.get('products'), dict):
        raise ValueError('Invalid local post-review suggestions')
    return data['products']


def save_review_report(path, report, items):
    """Merge by review identity. Reprocessing or a failed publication never duplicates suggestions."""
    from pipeline import write_json

    if report.get('schema') != 3 or not isinstance(report.get('reviews'), list):
        raise ValueError('Unsupported Claude second-pass review report')
    sources = {(item['pid'], item['rid']): item for item in items}
    products = load_suggestions(path)
    reviewed = set()
    for review in report['reviews']:
        key = review['product_id'], review['review_id']
        item = sources.get(key)
        if item is None or key in reviewed or any(
                review[k] != item[k] for k in ('text_hash','analysis_hash','checkpoint_id')):
            raise ValueError('Claude suggestion does not match this model or source')
        reviewed.add(key)
        model = sorted({v['aspect'] for v in review['model_evidence']})
        if sorted(v['aspect'] for v in review['verdicts']) != model:
            raise ValueError('Incomplete review of model reasons')
        pid, rid = key
        if (not review['different_evidence'] and not any(v['decision'] != 'supported' for v in review['verdicts'])
                and {v['aspect'] for v in review['claude_evidence']} == set(model)):
            if pid in products:
                products[pid].pop(rid, None)
                if not products[pid]:
                    del products[pid]
            continue
        record = {k:item[k] for k in ('text_hash','analysis_hash','checkpoint_id','model_signature','spans')}
        record['product_hint_hash'] = hashlib.sha256(item['payload'].get('product','').encode()).hexdigest()
        def compact(events, fields):
            return [{k:entry[k] for k in fields} for entry in events]
        record.update(model=model,
                      different_evidence=review['different_evidence'],
                      verdicts=compact(review['verdicts'], ('aspect','decision','cause','unit','context')),
                      findings=compact(review['claude_evidence'], ('aspect','unit','context')))
        products.setdefault(pid, {})[rid] = record
    if reviewed != sources.keys():
        raise ValueError('Missing completed second-pass results')
    if products or path.exists():
        write_json(path, {'schema':1,'products':products})


def product_queue(records, originals, units, uploaded_ids, approved_ids, checkpoint, clean):
    """Materialize evidence from this snapshot's own review, not from Claude-generated text."""
    if not records:
        return {}
    from pipeline import text_digest

    current = {}
    relevant = (records.keys() & uploaded_ids) - approved_ids
    by_review = defaultdict(list)
    for unit in units:
        rid = str(unit['review_id'])
        if rid in relevant:
            by_review[rid].append(unit)
    for original in originals:
        rid = str(original['review_id'])
        if rid not in relevant:
            continue
        record = records[rid]
        raw = original['review_text_raw']
        if (record['checkpoint_id'] != checkpoint or record['text_hash'] != text_digest(raw)
                or record['product_hint_hash'] != text_digest(product_hint(original['product_name']))
                or record['model_signature'] != model_signature(by_review[rid])
                or any(unit.get('review_update_source') == 'reviewer_correction' for unit in by_review[rid])):
            continue
        text = clean(raw)
        if text_digest(text) != record['analysis_hash']:
            continue
        quotes = {}
        for index, (start, end) in enumerate(record['spans'], 1):
            if not 0 <= start < end <= len(text):
                raise ValueError('Invalid cached Claude evidence span')
            quotes[index] = text[start:end]
        def evidence(event):
            value = {k:v for k,v in event.items() if k not in ('unit','context')}
            return dict(value, quote=quotes[event['unit']], context=[quotes[i] for i in event['context']])
        local = [dict(aspect=aspect,quote=text[start:end],context=[]) for start,end,aspect in _negative_spans(by_review[rid])]
        current[rid] = dict(text_hash=record['text_hash'], model=record['model'], different_evidence=record['different_evidence'],
                            model_evidence=local,
                            verdicts=[evidence(v) for v in record['verdicts']],
                            findings=[evidence(v) for v in record['findings']])
    return current
