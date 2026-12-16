"""Publish upload-scoped complaint counts with the same snapshot as the model."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re

from quantity_subreasons import evidence_subreasons


ASIA_SEOUL = timezone(timedelta(hours=9))
FILE_LIMIT = 30
WEEK_LIMIT = 8
TOPIC_LIMIT = 20
EXAMPLE_LIMIT = 3
UUID = re.compile(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}', re.IGNORECASE)


def _origins(rows, normalized):
    """Match site upload identities to the worker's first normalized row per review."""
    expected = {row['review_id']: row for row in normalized}
    reviews = {}
    for key, data in rows:
        rid = str(data.get('review_id') or (key[1:] if key.startswith('#') else '')).strip()
        row = expected.pop(rid, None)
        upload, posted = data.get('upload_id'), data.get('upload_at')
        if row is None or not isinstance(upload, str) or not UUID.fullmatch(upload) or not isinstance(posted, str):
            continue
        posted_at = datetime.fromisoformat(posted)
        if posted_at.tzinfo is None:
            raise ValueError('Missing timezone in uploaded review origin')
        day = posted_at.astimezone(ASIA_SEOUL).date()
        week = day - timedelta(days=day.weekday())
        reviews[rid] = dict(upload=upload.lower(), posted=posted_at, week=week, product=row['product_id'],
                            name=row['product_name'], rating=row['rating'])
    return reviews


def _group_meta(group, reviews):
    topics = {}
    complaints = 0
    for rid, row in reviews:
        findings = row['findings']
        complaints += bool(findings)
        for aspect, evidence in findings.items():
            key = (row['product'], aspect)
            topic = topics.setdefault(key, dict(product_id=key[0], name=row['name'][:160], aspect=key[1],
                                               count=0, high_rating=0, examples=[]))
            topic['count'] += 1
            topic['high_rating'] += row['rating'] >= 4
            typed = evidence.get('quantity_subreasons', {})
            if typed:
                counts = topic.setdefault('quantity_subreasons', {})
                for code in typed:
                    counts[code] = counts.get(code, 0) + 1
            if len(topic['examples']) < EXAMPLE_LIMIT:
                topic['examples'].append(dict(review_id=rid, rating=row['rating'], **evidence))
    return dict(group, reviews=len(reviews), complaints=complaints, topics=sorted(
        topics.values(), key=lambda t: (-t['count'], t['name'], t['aspect']))[:TOPIC_LIMIT])


def build_review_insights(rows, normalized, result_root, aspect_codes):
    origins = _origins(rows, normalized)
    files, weeks, by_product = defaultdict(list), defaultdict(list), defaultdict(dict)
    for rid, row in origins.items():
        row['findings'] = {}
        files[row['upload']].append((rid, row))
        weeks[row['week']].append((rid, row))
    newest = sorted(files, key=lambda key: files[key][0][1]['posted'], reverse=True)[:FILE_LIMIT]
    weekly = sorted(weeks, reverse=True)[:WEEK_LIMIT]
    wanted = {rid for key in newest for rid, _ in files[key]}
    wanted.update(rid for key in weekly for rid, _ in weeks[key])
    for rid in wanted:
        row = origins[rid]
        by_product[row['product']][rid] = row['findings']
    for product, by_review in by_product.items():
        with (result_root / product / 'units.jsonl').open(encoding='utf-8') as stream:
            for line in stream:
                unit = json.loads(line)
                findings = by_review.get(str(unit['review_id']))
                if findings is None:
                    continue
                for aspect, sentiment in unit['aspect_sentiments'].items():
                    if aspect in aspect_codes and sentiment == 'NEG':
                        excerpt = unit['unit'][:180]
                        evidence = findings.setdefault(aspect, {'excerpt': excerpt})
                        if aspect == 'quantity':
                            codes = evidence_subreasons(unit)
                            if codes:
                                typed = evidence.setdefault('quantity_subreasons', {})
                                for code in codes:
                                    typed.setdefault(code, excerpt)
    return dict(schema=1, files=[_group_meta(dict(id=key, uploaded_at=files[key][0][1]['posted'].isoformat()), files[key])
                               for key in newest], weeks=[_group_meta(dict(start=key.isoformat(),
                               end=(key + timedelta(days=6)).isoformat()), weeks[key]) for key in weekly])


def add_review_insights(folder: Path, rows, normalized, result_root):
    if not any(data.get('upload_id') for _, data in rows):
        return
    aspects = json.loads((folder / 'asp.json').read_text(encoding='utf-8'))['aspects']
    model_path = folder / 'mdl.json'
    model = json.loads(model_path.read_text(encoding='utf-8'))
    model.setdefault('operations', {}).update(build_review_insights(rows, normalized, result_root, {a[0] for a in aspects}))
    model_path.write_text(json.dumps(model, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
