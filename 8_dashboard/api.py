"""Dashboard server: the analysis results (6_analysis/results) as JSON, plus the built web page (web/dist).

  GET    /api/products, /api/products/<id>[/image|/graph|/keywords]
  GET    /api/insights, /api/aspects, /api/aspects/<code>
  POST   /api/feedback                 staff report: a shown sentence is not really a complaint / praise (or undo)
  GET    /api/feedback/<id>
  GET    /api/trace/status, POST /api/trace   one review through the framework (분석 과정 page)
  POST   /api/uploads?name=<file>      a new review CSV: saved, previewed (update.py preview)
  POST   /api/uploads/<id>/apply       update.py run, in the background
  POST   /api/uploads/retry            update.py refresh
  GET    /api/uploads/job, /api/uploads/history
  DELETE /api/uploads/<id>

Usage: python -m uvicorn api:app --app-dir 8_dashboard --port 8000
"""
import calendar
import secrets
import json
import math
import os
import subprocess
import sys
import threading
import time
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

import pyarrow.compute as pc
import pyarrow.parquet as pq
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from bibi_reviews.aspect_schema import aspect_profile
from bibi_reviews.paths import CANONICAL_REVIEWS, PRODUCT_NAMES
from bibi_reviews.products import catalogue as read_catalogue
from bibi_reviews.results import current_results

import review_trace

DASHBOARD = Path(__file__).resolve().parent
ROOT = DASHBOARD.parent
# One JSON event per line; the last event per (product, said, text) wins, so a report can be undone.
FEEDBACK = DASHBOARD / 'feedback' / 'misread.jsonl'
WEB = DASHBOARD / 'web' / 'dist'
IMAGES = DASHBOARD / 'product-images'
IMAGE_TYPES = ('.jpg', '.png', '.webp')
PRODUCT_INFO = DASHBOARD / 'product-info.json'
OVERALL = 'overall_satisfaction'  # a verdict on the whole product, not a fixable point
TOP_COMPLAINTS = 8
# Aspect rankings use the Wilson lower bound so few opinions count for less; the minimum stops 3 of 4 (bound 30%)
# from beating 300 of 1000 (bound 27%).
MIN_OPINIONS = 30
# Complaint rates are ranked ("불만 비율이 높은 상품") and tested for a rise only with this many opinions: a product
# with 5 reviews is not news.
MIN_RANKED_OPINIONS = 100
WILSON_Z = 1.96
# Recent = the last 3 complete months; the month the data ends in is partial and left out, or its few days read as
# a collapse.
RECENT_MONTHS = 3
RISING_FDR = 0.05
MIN_RISE = 0.01  # a significant +0.5%p on a big seller is not worth an alarm
MIN_BASELINE_PURCHASES = 100  # same rule and number as build_graph.periods(): summary and map compare the same months
# 3 reviews can be "0.3 -> 9.4 per 100 purchases" on a small product and still pass the test.
MIN_RECENT_GROUP_REVIEWS = 5
NO_NAME = '(대표 문장이 모두 불만 아님으로 신고됨)'

# What each aspect covers, for staff (the config's definitions are written for annotators).
STAFF_DEFINITIONS = {
    'taste': '먹을 때의 맛·간·향, 비린내 같은 이상한 냄새',
    'freshness': '신선한지, 상하거나 변한 데가 없는지',
    'quality': '받았을 때 제품의 상태: 녹음·깨짐·이물 같은 하자',
    'delivery': '도착 속도, 늦은 배송, 배송 과정에서 겪은 일',
    'packaging': '봉지·상자·밀봉·새는 곳, 아이스팩 같은 보냉 포장',
    'price': '가격 수준과 그 가격에 비해 괜찮은지',
    'quantity': '전체 양, 무게, 개수, 크기, 두께',
    'texture': '씹는 느낌: 바삭함, 질김, 치즈가 늘어나는지 같은 식감',
    'ingredient_composition': '속 재료의 양과 비율, 속과 겉(튀김옷 등)의 비율',
    'cooking_convenience': '조리할 때 드는 수고·시간·도구가 얼마나 편한지',
    'cooking_result': '에어프라이어·팬 같은 조리법에 따라 잘 익고 잘 되는지',
    'description_match': '상품 설명·표기·사진과 실제로 받은 것이 같은지',
    'overall_satisfaction': '어느 한 부분을 꼽지 않은 전체적인 만족·불만 ("맛있어요", "별로예요" 같은 말)',
}

app = FastAPI(title='BiBi review dashboard')
app.add_middleware(GZipMiddleware, minimum_size=1000)


_LATEST = {'at': 0.0, 'found': {}}


@lru_cache(maxsize=2)
def _catalogue(mtime):
    return read_catalogue()


def catalogue():
    """bibi_reviews.products.catalogue(), read again only when preprocessing rewrites the product list."""
    return _catalogue(PRODUCT_NAMES.stat().st_mtime)


def latest_results():
    """product_id -> its current result folder (bibi_reviews.results). Cached for 5 s: one request asks many times."""
    if time.monotonic() - _LATEST['at'] < 5:
        return _LATEST['found']
    found = current_results()
    _LATEST.update(at=time.monotonic(), found=found)
    return found


@lru_cache(maxsize=1024)  # every product's report.json: a few MB in all
def read_json(path, mtime):  # mtime in the key: a rerun is picked up without a restart
    return json.loads(Path(path).read_text(encoding='utf-8'))


def load(path):
    return read_json(str(path), path.stat().st_mtime)


def folder_of(product_id):
    folder = latest_results().get(product_id)
    if folder is None:
        raise HTTPException(404, f'No analysis for product {product_id}')
    return folder


def rate(part, whole):
    return round(part / whole, 4) if whole else None


@lru_cache(maxsize=4)
def _data_until(path, mtime):
    table = pq.read_table(path, columns=['created_at'])
    return pc.max(table['created_at']).as_py().date().isoformat()


def data_until():
    """Date of the newest review in the data, e.g. '2026-10-13'."""
    return _data_until(str(CANONICAL_REVIEWS), CANONICAL_REVIEWS.stat().st_mtime)


def last_complete_months(n, until=None):
    """The n complete months up to the data's end ('2026-07', '2026-08', '2026-09' when it ends on 2026-10-13)."""
    until = date.fromisoformat(until or data_until())
    year, month = until.year, until.month
    if until.day < calendar.monthrange(year, month)[1]:  # the last month is partial
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    out = []
    for _ in range(n):
        out.append(f'{year}-{month:02d}')
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return out[::-1]


@lru_cache(maxsize=2)
def _review_counts(path, mtime):
    frame = pq.read_table(path, columns=['product_id', 'created_at']).to_pandas()
    frame['month'] = frame['created_at'].dt.strftime('%Y-%m')
    counts = {}
    for name, months in (('reviews_recent', last_complete_months(RECENT_MONTHS)), ('reviews_year', last_complete_months(12))):
        for pid, n in frame[frame['month'].isin(months)].groupby('product_id').size().items():
            counts.setdefault(pid, {})[name] = int(n)
    return counts


def review_counts():
    """product_id -> {'reviews_recent': reviews in the last 3 complete months, 'reviews_year': in the last 12}: the
    home grid's "top 30" by period."""
    return _review_counts(str(CANONICAL_REVIEWS), CANONICAL_REVIEWS.stat().st_mtime)


def periods(months, until):
    """(partial month or None, recent complete months, earlier complete months). `until` None: today's data."""
    until = date.fromisoformat(until or data_until())
    last_day = calendar.monthrange(until.year, until.month)[1]
    partial = until.strftime('%Y-%m') if until.day < last_day else None
    complete = [m for m in months if m != partial]
    return partial, complete[-RECENT_MONTHS:], complete[:-RECENT_MONTHS]


def baseline(months, recent, purchases):
    """(months, kind) the recent months are compared with. Food reviews are seasonal, so: the same months a year
    earlier if they have MIN_BASELINE_PURCHASES ('last_year'), else the 3 months before ('previous'), else every
    earlier month ('earlier')."""
    def last_year(m):
        y, mm = map(int, m.split('-'))
        return f'{y - 1:04d}-{mm:02d}'
    yoy = [last_year(m) for m in recent]
    if all(m in months for m in yoy) and sum(purchases.get(m, 0) for m in yoy) >= MIN_BASELINE_PURCHASES:
        return yoy, 'last_year'
    first = months.index(recent[0]) if recent and recent[0] in months else len(months)
    before = months[:first]
    if len(before) >= RECENT_MONTHS and sum(purchases.get(m, 0) for m in before[-RECENT_MONTHS:]) >= MIN_BASELINE_PURCHASES:
        return before[-RECENT_MONTHS:], 'previous'
    return before, 'earlier'


def rise_p(k1, n1, k0, n0):
    """One-sided two-proportion z test p that k1/n1 is above k0/n0; 1.0 without data."""
    if not n1 or not n0:
        return 1.0
    pooled = (k1 + k0) / (n1 + n0)
    se = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n0))
    if se == 0:
        return 1.0
    return 0.5 * math.erfc((k1 / n1 - k0 / n0) / se / math.sqrt(2))


def benjamini_hochberg(pvalues):
    order = sorted(range(len(pvalues)), key=lambda i: pvalues[i])
    passed = [False] * len(pvalues)
    cut = max((r for r, i in enumerate(order, 1) if pvalues[i] <= RISING_FDR * r / len(pvalues)), default=0)
    for i in order[:cut]:
        passed[i] = True
    return passed


def clean(text):
    return ' '.join(str(text).split())


FEEDBACK_LOCK = threading.Lock()  # concurrent appends tore lines on Windows


@lru_cache(maxsize=4)
def _misread_all(mtime, size):
    state = {}
    with FEEDBACK.open(encoding='utf-8') as f:
        for line in f:  # not str.splitlines: it would also split at U+2028 inside a text
            try:
                e = json.loads(line)
                state[(e['product_id'], e['said'], e['text'])] = not e.get('undo', False)
            except (ValueError, KeyError, TypeError):
                continue  # a torn line (the PC crashed mid-write)
    return {k for k, on in state.items() if on}


def misread(product_id, said):
    """Texts of one product that staff reported as not really `said` ('complaint' or 'praise')."""
    if not FEEDBACK.exists():
        return set()
    st = FEEDBACK.stat()
    return {t for pid, sd, t in _misread_all(st.st_mtime_ns, st.st_size) if pid == product_id and sd == said}


def month_range(first, last):
    y, m = map(int, first.split('-'))
    out = []
    while f'{y:04d}-{m:02d}' <= last:
        out.append(f'{y:04d}-{m:02d}')
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def opinions_by_month(report, names):
    months = month_range(*report['period']) if report.get('period') else sorted(report['voices_by_month'])
    pos, neg = dict.fromkeys(months, 0), dict.fromkeys(months, 0)
    for a in report['aspects']:
        if a['aspect'] in names:
            for m, n in a['months'].get('POS', {}).items():
                pos[m] += n
            for m, n in a['months'].get('NEG', {}).items():
                neg[m] += n
    return months, pos, neg


def complaint_trend(pos, neg, recent, earlier):
    k1, n1 = sum(neg.get(m, 0) for m in recent), sum(pos.get(m, 0) + neg.get(m, 0) for m in recent)
    k0, n0 = sum(neg.get(m, 0) for m in earlier), sum(pos.get(m, 0) + neg.get(m, 0) for m in earlier)
    return {'complaint_recent': rate(k1, n1), 'complaint_earlier': rate(k0, n0), 'p': rise_p(k1, n1, k0, n0)}


def aspect_trends(report, names, recent, earlier):
    """Per aspect: complaint share recent vs earlier, rising after BH over the product's aspects."""
    rows = []
    for a in report['aspects']:
        if a['aspect'] not in names:
            continue
        p_, n_ = a['months'].get('POS', {}), a['months'].get('NEG', {})
        pos, neg = a['labels'].get('POS', 0), a['labels'].get('NEG', 0)
        t = complaint_trend(p_, n_, recent, earlier)
        rows.append({'aspect': a['aspect'], 'name': names[a['aspect']], 'pos': pos, 'neg': neg,
                     'complaint_share': rate(neg, pos + neg),
                     'complaint_recent': t['complaint_recent'], 'complaint_earlier': t['complaint_earlier'],
                     'recent_opinions': sum(p_.get(m, 0) + n_.get(m, 0) for m in recent), 'p': t['p']})
    for row, ok in zip(rows, benjamini_hochberg([r['p'] for r in rows]) if rows else []):
        row['rising'] = bool(ok and (row['complaint_recent'] or 0) - (row['complaint_earlier'] or 0) >= MIN_RISE)
        del row['p']
    return sorted(rows, key=lambda r: -r['neg'])


def built_until(product_id, last_month):
    """The data date recorded in the product's graph.json, if it falls in the report's last month (map and report
    from the same data); else None (the report was rerun on newer data, the map not yet)."""
    folder = latest_results().get(product_id)
    path = folder / 'graph.json' if folder else None
    if path is None or not path.exists():
        return None
    until = graph_head(str(path), path.stat().st_mtime).get('data_until')
    if until and last_month and until[:7] != last_month:
        return None
    return until


def map_complaints(product_id, names):
    """The complaint map's groups as 'top complaints' (largest first), or None without a map. Overall-verdict groups
    ("별로예요") are left out: nothing to fix in them."""
    folder = latest_results().get(product_id)
    if folder is None or not (folder / 'graph.json').exists():
        return None
    path = folder / 'graph.json'
    data = adjust_groups(product_id, graph_head(str(path), path.stat().st_mtime))
    total = data.get('complaint_reviews') or 0
    return [{'aspect': names.get(c['aspect'], c['aspect']), 'aspect_code': c['aspect'], 'text': c['label'],
             'voices': c['reviews'], 'share': rate(c['reviews'], total), 'rising': bool(c.get('rising')),
             'group': c['id'], 'recent_per_month': c.get('recent_per_month'),
             'earlier_per_month': c.get('earlier_per_month'), 'unit': 'complaint_reviews'}
            for c in sorted(data.get('clusters', []), key=lambda c: -c['reviews'])
            if c['aspect'] != OVERALL and not c.get('all_names_reported')]


def short_name(report):
    """The catalogue's short name (reports carry the store's long one)."""
    return catalogue().get(report['product_id'], {}).get('name') or report['product_name']


def summary(report):
    names = aspect_names()
    months, pos, neg = opinions_by_month(report, names)
    until = built_until(report['product_id'], report['period'][1])
    partial, recent, _ = periods(months, until)
    earlier, kind = baseline(months, recent, report['voices_by_month'])

    def satisfaction(selected):
        p, n = sum(pos[m] for m in selected), sum(neg[m] for m in selected)
        return rate(p, p + n)

    complaints = []
    for key, bucket in report['buckets'].items():
        aspect, label = key.split('|')
        if label != 'NEG' or aspect == OVERALL:
            continue
        for g in bucket.get('groups', []):
            if g.get('representative'):
                complaints.append({'aspect': names[aspect], 'aspect_code': aspect, 'text': g['representative'][0],
                                   'voices': g['voices'], 'share': rate(g['voices'], report['voices']),
                                   'rising': bool(g.get('rising'))})
    complaints.sort(key=lambda c: -c['voices'])
    from_map = map_complaints(report['product_id'], names)
    if from_map:  # an empty map (too few complaints for groups) keeps the report's groups
        complaints = from_map
    unique, seen = [], set()
    hidden = misread(report['product_id'], 'complaint')
    for c in complaints:  # the same sentence can head groups of two aspects: show it once
        text = clean(c['text'])
        if text not in seen and text not in hidden:
            seen.add(text)
            unique.append({**c, 'text': text})
    total_pos, total_neg = sum(pos.values()), sum(neg.values())
    trend = complaint_trend(pos, neg, recent, earlier)
    return {
        'product_id': report['product_id'], 'name': short_name(report), 'category': report['category'],
        'reviews': report['reviews'], 'purchases': report['voices'], 'period': report['period'],
        'data_until': until or data_until(), 'partial_month': partial if partial in months else None,
        'recent_months': recent, 'earlier_months': earlier, 'baseline': kind,
        'months': months, 'reviews_by_month': [report['voices_by_month'].get(m, 0) for m in months],
        'praise_by_month': [pos[m] for m in months], 'complaints_by_month': [neg[m] for m in months],
        'satisfaction': rate(total_pos, total_pos + total_neg),
        'satisfaction_recent': satisfaction(recent),
        'satisfaction_earlier': satisfaction(earlier),
        'complaint_rate': rate(total_neg, total_pos + total_neg),
        'complaint_recent': trend['complaint_recent'], 'complaint_earlier': trend['complaint_earlier'],
        'complaints_rising': rising_products().get(report['product_id'], False),
        'praise': total_pos, 'complaints_total': total_neg,
        'top_complaints': unique[:TOP_COMPLAINTS],
        'aspects': aspect_trends(report, names, recent, earlier),
        'aspect_names': names,
    }


def rising_products():
    """product_id -> complaints significantly up lately (BH over the analysed products with MIN_RANKED_OPINIONS)."""
    return _rising_products(results_stamp(), data_until())


@lru_cache(maxsize=4)
def _rising_products(stamp, until):  # the arguments only key the cache
    tests = []
    names = aspect_names()
    for pid, _, report in top_analysed():
        months, pos, neg = opinions_by_month(report, names)
        if sum(pos.values()) + sum(neg.values()) < MIN_RANKED_OPINIONS:
            continue  # too few opinions to call a rise: a product with 5 reviews swings by tens of %p
        _, recent, _ = periods(months, built_until(pid, report['period'][1]))
        earlier, _ = baseline(months, recent, report['voices_by_month'])
        tests.append((pid, complaint_trend(pos, neg, recent, earlier)))
    passed = benjamini_hochberg([t['p'] for _, t in tests]) if tests else []
    return {pid: bool(ok and (t['complaint_recent'] or 0) - (t['complaint_earlier'] or 0) >= MIN_RISE)
            for (pid, t), ok in zip(tests, passed)}


def wilson_lower(k, n):
    if not n:
        return None
    z, p = WILSON_Z, k / n
    centre, margin = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return round((centre - margin) / (1 + z * z / n), 4)


def aspect_names():
    return {a['code']: a['name'] for a in aspect_profile()['aspects']}


def top_analysed():
    """(product_id, catalogue info, report) of every analysed product, most reviews first."""
    done = latest_results()
    return [(pid, info, load(done[pid] / 'report.json'))
            for pid, info in catalogue().items() if pid in done]


def largest_group(report, aspect, label):
    """Biggest group of one aspect: for complaints the complaint map's (same names and counts as the map), else the
    report's biggest reason group."""
    if label == 'NEG':
        groups = [c for c in (map_complaints(report['product_id'], aspect_names()) or []) if c['aspect_code'] == aspect]
        if groups:
            g = groups[0]
            return {'text': g['text'], 'voices': g['voices'], 'rising': g['rising'], 'group': g['group']}
    return report_group(report, aspect, label)


def report_group(report, aspect, label):
    hidden = misread(report['product_id'], 'complaint' if label == 'NEG' else 'praise')
    groups = [g for g in report['buckets'].get(f'{aspect}|{label}', {}).get('groups', [])
              if any(clean(t) not in hidden for t in g.get('representative', []))]
    if not groups:
        return None
    g = max(groups, key=lambda g: g['voices'])
    text = next(t for t in g['representative'] if clean(t) not in hidden)
    return {'text': text, 'voices': g['voices'], 'rising': bool(g.get('rising'))}


def aspect_row(pid, info, report, code):
    entry = next((a for a in report['aspects'] if a['aspect'] == code), {})
    labels = entry.get('labels', {})
    pos, neg = labels.get('POS', 0), labels.get('NEG', 0)
    return {'product_id': pid, 'name': info['name'] or report.get('product_name'), 'category': info['category'],
            'purchases': report['voices'], 'mentions': entry.get('voices', 0), 'pos': pos, 'neg': neg,
            'opinions': pos + neg, 'mention_share': rate(entry.get('voices', 0), report['voices']),
            'pos_share': rate(pos, pos + neg), 'neg_share': rate(neg, pos + neg),
            'pos_lower': wilson_lower(pos, pos + neg), 'neg_lower': wilson_lower(neg, pos + neg),
            'enough_data': pos + neg >= MIN_OPINIONS,
            'top_praise': largest_group(report, code, 'POS'), 'top_complaint': largest_group(report, code, 'NEG')}


def opinions_on(report, code):
    labels = next((a for a in report['aspects'] if a['aspect'] == code), {}).get('labels', {})
    return labels.get('POS', 0) + labels.get('NEG', 0)


@app.get('/api/aspects')
def aspects():
    return _aspects(results_stamp())


@lru_cache(maxsize=2)
def _aspects(stamp):
    products_ = top_analysed()
    rows = []
    for a in aspect_profile()['aspects']:
        enough = sum(opinions_on(r, a['code']) >= MIN_OPINIONS for _, _, r in products_)
        rows.append({'code': a['code'], 'name': a['name'], 'definition': STAFF_DEFINITIONS.get(a['code'], a.get('definition', '')),
                     'verdict': a['code'] == OVERALL, 'products_with_data': enough})
    return {'analysed_products': len(products_), 'min_opinions': MIN_OPINIONS, 'aspects': rows}


@app.get('/api/aspects/{code}')
def aspect(code: str):
    names = aspect_names()
    if code not in names:
        raise HTTPException(404, f'Unknown aspect {code}: one of {", ".join(names)}')
    rows = [aspect_row(pid, info, r, code) for pid, info, r in top_analysed()]
    ranked = [r for r in rows if r['enough_data']]
    return {'code': code, 'name': names[code], 'verdict': code == OVERALL, 'min_opinions': MIN_OPINIONS,
            'products': sorted(rows, key=lambda r: -r['opinions']),
            'most_praised': [r['product_id'] for r in sorted(ranked, key=lambda r: (-r['pos_lower'], -r['opinions']))],
            'most_complained': [r['product_id']
                                for r in sorted(ranked, key=lambda r: (-r['neg_lower'], -r['opinions']))]}


@lru_cache(maxsize=2)
def _homepage(mtime):
    return json.loads(PRODUCT_INFO.read_text(encoding='utf-8'))


def homepage():
    return _homepage(PRODUCT_INFO.stat().st_mtime) if PRODUCT_INFO.exists() else {}


def image_file(product_id):
    return next((f for f in (IMAGES / f'{product_id}{e}' for e in IMAGE_TYPES) if f.exists()), None)


@app.get('/api/products')
def products():
    # photos are looked up per request so a new one shows without a restart; ?v= lets the browser cache it long
    rows, pages = [], homepage()
    for r in _products(results_stamp()):
        f = image_file(r['product_id'])
        rows.append({**r, 'image': f and f"/api/products/{r['product_id']}/image?v={int(f.stat().st_mtime)}",
                     'homepage': pages.get(r['product_id'])})
    return rows


@app.get('/api/products/{product_id}/image')
def product_image(product_id: str):
    f = image_file(product_id)
    if f is None:
        raise HTTPException(404, f'No photo: 8_dashboard/product-images/{product_id}.jpg')
    return FileResponse(f, headers={'Cache-Control': 'public, max-age=604800'})


@lru_cache(maxsize=2)
def _products(stamp):
    done = latest_results()
    counts = review_counts()
    rows = []
    for pid, info in catalogue().items():
        row = {'product_id': pid, **info, 'reviews_recent': 0, 'reviews_year': 0, **counts.get(pid, {}),
               'analyzed': pid in done, 'opinions': 0, 'satisfaction': None,
               'complaint_rate': None,
               'complaint_recent': None, 'complaint_earlier': None, 'complaints_rising': False, 'top_complaint': None,
               'baseline': None, 'baseline_months': []}
        if pid in done:
            s = summary(load(done[pid] / 'report.json'))
            top = s['top_complaints'][0] if s['top_complaints'] else None
            row.update(name=s['name'], opinions=s['praise'] + s['complaints_total'],
                       satisfaction=s['satisfaction'], complaint_rate=s['complaint_rate'],
                       complaint_recent=s['complaint_recent'], complaint_earlier=s['complaint_earlier'],
                       complaints_rising=s['complaints_rising'], baseline=s['baseline'],
                       baseline_months=s['earlier_months'],
                       top_complaint=top and {'aspect': top['aspect'], 'text': top['text']})
        rows.append(row)
    return rows


_STAMP = {'at': 0.0, 'stamp': None}


def results_stamp():
    """Changes whenever any result file or the staff feedback changes: the key of the list caches. Checked at most
    every 5 s (over 1,000 files; summary() asks once per product)."""
    if time.monotonic() - _STAMP['at'] < 5:
        return _STAMP['stamp']
    folders = latest_results().values()
    files = [*(f / 'report.json' for f in folders), *(f / 'graph.json' for f in folders), FEEDBACK]
    stamp = tuple((str(f), f.stat().st_mtime) for f in files if f.exists()), data_until()
    _STAMP.update(at=time.monotonic(), stamp=stamp)
    return stamp


@app.get('/api/insights')
def insights():
    return _insights(results_stamp())


@lru_cache(maxsize=2)
def _insights(stamp):
    """What got worse lately across all analysed products: rising products, map groups and aspects, and the 3
    products with the highest complaint rate (among those with MIN_RANKED_OPINIONS opinions)."""
    names = aspect_names()
    rising = rising_products()
    products_, groups, aspects_ = [], [], {}
    recent = None
    for pid, _, report in top_analysed():
        s = summary(report)
        recent = recent or s['recent_months']
        if rising.get(pid):
            top = s['top_complaints'][0] if s['top_complaints'] else None
            products_.append({'product_id': pid, 'name': s['name'], 'complaint_earlier': s['complaint_earlier'],
                              'baseline': s['baseline'], 'baseline_months': s['earlier_months'],
                              'complaint_recent': s['complaint_recent'],
                              'top_complaint': top and {'aspect': top['aspect'], 'text': top['text']}})
        for a in s['aspects']:
            if a['rising']:
                aspects_.setdefault(a['aspect'], []).append(
                    {'product_id': pid, 'name': s['name'], 'complaint_earlier': a['complaint_earlier'],
                     'complaint_recent': a['complaint_recent']})
        path = latest_results()[pid] / 'graph.json'
        if path.exists():
            head = adjust_groups(pid, graph_head(str(path), path.stat().st_mtime))
            for c in head['clusters']:
                if c['rising'] and not c.get('all_names_reported'):
                    groups.append({'product_id': pid, 'name': s['name'], 'group': c['id'], 'label': c['label'],
                                   'baseline': head.get('baseline'), 'baseline_months': head.get('baseline_months'),
                                   'aspect': c['aspect'], 'aspect_name': names.get(c['aspect'], c['aspect']),
                                   'reviews': c['reviews'], 'recent_reviews': c.get('recent_reviews'),
                                   'per_100_recent': c.get('per_100_recent'),
                                   'per_100_earlier': c.get('per_100_earlier'),
                                   'recent_per_month': c.get('recent_per_month'),
                                   'earlier_per_month': c.get('earlier_per_month')})
    groups.sort(key=lambda g: -((g['per_100_recent'] or 0) - (g['per_100_earlier'] or 0)))
    products_.sort(key=lambda p: -(p['complaint_recent'] or 0))  # the worst now first, not the biggest seller
    highest = sorted((r for r in _products(results_stamp())
                      if r['complaint_rate'] is not None and r['opinions'] >= MIN_RANKED_OPINIONS),
                     key=lambda r: -r['complaint_rate'])[:3]
    return {'data_until': data_until(), 'recent_months': recent or [],
            'rising_products': products_, 'rising_groups': groups,
            'highest': [{'product_id': r['product_id'], 'name': r['name'], 'complaint_rate': r['complaint_rate'],
                         'top_complaint': r['top_complaint']} for r in highest],
            'rising_aspects': sorted(({'aspect': k, 'name': names[k], 'products': v} for k, v in aspects_.items()),
                                     key=lambda a: -len(a['products']))}


@app.get('/api/products/{product_id}')
def product(product_id: str):
    return summary(load(folder_of(product_id) / 'report.json'))


@app.get('/api/products/{product_id}/graph')
def graph(product_id: str):
    path = folder_of(product_id) / 'graph.json'
    if not path.exists():
        raise HTTPException(404, f'No complaint map yet: python 8_dashboard/build_graph.py {product_id}')
    return adjust_groups(product_id, load(path))


@lru_cache(maxsize=1024)
def graph_head(path, mtime):
    """A graph.json without its 1-4 MB of points: what the summaries need."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    return {'clusters': data.get('clusters', []), 'complaint_reviews': data.get('complaint_reviews'),
            'data_until': data.get('data_until'), 'baseline': data.get('baseline'),
            'baseline_months': data.get('baseline_months')}


def adjust_groups(product_id, data):
    data = {**data, 'clusters': [{**c, 'rising': bool(c.get('rising'))
                                  and (c.get('recent_reviews') or 0) >= MIN_RECENT_GROUP_REVIEWS}
                                 for c in data.get('clusters', [])]}
    hidden = misread(product_id, 'complaint')
    if not hidden:
        return data
    # a group named by a reported sentence takes its next typical sentence as name; reported examples go
    clusters = []
    for c in data.get('clusters', []):
        names = [t for t in [c['label'], *c.get('examples', [])] if clean(t) not in hidden]
        clusters.append({**c, 'label': names[0] if names else NO_NAME, 'examples': names[1:],
                         'label_reported': clean(c['label']) in hidden, 'all_names_reported': not names})
    return {**data, 'clusters': clusters, 'misread': sorted(hidden)}


@app.get('/api/products/{product_id}/keywords')
def keywords(product_id: str):
    path = folder_of(product_id) / 'keywords.json'
    if not path.exists():
        raise HTTPException(404, f'No keywords yet: python 8_dashboard/build_keywords.py {product_id}')
    data = load(path)
    hidden = {'neg': misread(product_id, 'complaint'), 'pos': misread(product_id, 'praise')}
    if not hidden['neg'] and not hidden['pos']:
        return data

    def strip(words):
        return [{**w, 'examples': {side: [e for e in ex if clean(e['text']) not in hidden[side]]
                                   for side, ex in w.get('examples', {}).items()}} for w in words]
    return {**data, **{k: strip(data[k]) for k in ('top', 'positive', 'negative') if k in data}}


class Misread(BaseModel):
    product_id: str = Field(max_length=40)
    text: str = Field(min_length=1, max_length=2000)
    said: str = Field(pattern='^(complaint|praise)$')  # what the model said the sentence was
    where: str = Field(default='', max_length=40)       # which card it was reported from
    undo: bool = False


UPLOADS = DASHBOARD / 'uploads'
PENDING = UPLOADS / 'pending'
JOB = UPLOADS / 'job.json'
UNFINISHED = UPLOADS / 'unfinished.json'  # written by update.py; exists while an update is not finished
UPDATE = DASHBOARD / 'update.py'
MAX_UPLOAD = 1 << 30  # the full 2025-2026 export is 225 MB
JOB_LOCK = threading.Lock()


def _env():
    return {**os.environ, 'PYTHONIOENCODING': 'utf-8'}


def pending_file(upload_id):
    path = PENDING / upload_id
    if Path(upload_id).name != upload_id or path.suffix.lower() != '.csv' or not path.exists():
        raise HTTPException(404, 'No such upload (already applied or dropped?)')
    return path


def read_job():
    for _ in range(10):
        try:
            return json.loads(JOB.read_text(encoding='utf-8'))
        except (ValueError, OSError):  # being replaced right now
            time.sleep(0.1)
    return json.loads(JOB.read_text(encoding='utf-8'))


def job_status():
    if not JOB.exists():
        return None
    job = read_job()
    if job['state'] == 'running':
        import psutil
        started = datetime.fromisoformat(job['started']).timestamp()
        try:
            proc = psutil.Process(job['pid'])
            # a pid reused by another program after a restart started later than the job
            alive = proc.is_running() and proc.create_time() <= started + 5
        except psutil.Error:
            alive = False
        if not alive:  # the PC was switched off or the process killed mid-way
            for step in job['steps']:
                if step['state'] == 'running':
                    step['state'] = 'failed'
            job.update(state='failed', error='작업이 중간에 멈췄습니다 (PC가 꺼졌거나 프로그램이 종료됨).')
    job['can_retry'] = job['state'] != 'running' and UNFINISHED.exists()
    return job


@app.post('/api/uploads')
async def upload(request: Request, name: str):
    bad = set('\\/:*?"<>|')  # not allowed in Windows file names
    stem = ''.join('_' if c in bad or ord(c) < 32 else c for c in Path(name).stem).strip()[:80] or 'reviews'
    if Path(name).suffix.lower() != '.csv':
        raise HTTPException(400, 'CSV 파일만 올릴 수 있습니다')
    PENDING.mkdir(parents=True, exist_ok=True)
    for old in PENDING.glob('*.csv'):  # uploaded but never applied nor cancelled (the page was closed)
        if time.time() - old.stat().st_mtime > 86400:
            old.unlink(missing_ok=True)
    # store exports are all named alike: time and a random tag keep the names in 1_ingest/raw/ apart
    path = PENDING / f"{stem}_{datetime.now().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}.csv"
    size = 0
    with path.open('wb') as f:
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_UPLOAD:
                f.close()
                path.unlink()
                raise HTTPException(413, '파일이 너무 큽니다 (1GB까지)')
            f.write(chunk)
    done = await run_in_threadpool(subprocess.run, [sys.executable, str(UPDATE), 'preview', str(path)], cwd=ROOT,
                                   capture_output=True, text=True, encoding='utf-8', env=_env(), timeout=1800)
    try:
        result = json.loads(done.stdout)
    except ValueError:
        path.unlink(missing_ok=True)
        raise HTTPException(500, f'미리보기 실패: {(done.stderr or done.stdout)[-400:]}') from None
    if not result.get('ok'):
        path.unlink(missing_ok=True)
        return result
    return {'upload_id': path.name, **result}


def start_job(args, name):
    """update.py in its own process, one at a time. Its own hidden console: closing the server window or Ctrl+C
    there does not stop it."""
    with JOB_LOCK:
        job = job_status()
        if job and job['state'] == 'running':
            raise HTTPException(409, '다른 반영 작업이 진행 중입니다')
        flags = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0) | getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        proc = subprocess.Popen([sys.executable, str(UPDATE), *args], cwd=ROOT, env=_env(), creationflags=flags,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # a first status at once (update.py replaces it within seconds), so the page never shows the previous job
        job = {'file': name, 'pid': proc.pid, 'state': 'running', 'started': datetime.now().isoformat(timespec='seconds'),
               'finished': None, 'steps': [], 'counts': None, 'products': [], 'products_done': 0, 'error': None,
               'missing_photos': []}
        UPLOADS.mkdir(exist_ok=True)
        JOB.write_text(json.dumps(job, ensure_ascii=False), encoding='utf-8')
    return job_status()


@app.post('/api/uploads/{upload_id}/apply')
def apply_upload(upload_id: str):
    path = pending_file(upload_id)
    return start_job(['run', str(path)], path.name)


@app.post('/api/uploads/retry')
def retry_upload():
    job = job_status()
    if not UNFINISHED.exists() or (job and job['state'] == 'running'):
        raise HTTPException(409, '다시 할 작업이 없습니다')
    name = job['file'] if job else '(남은 단계 다시 하기)'
    return start_job(['refresh', '--name', name], name)


@app.get('/api/uploads/job')
def upload_job():
    return job_status()


@app.get('/api/uploads/history')
def upload_history():
    deliveries = ROOT / '1_ingest' / 'raw' / 'deliveries.json'
    rows = json.loads(deliveries.read_text(encoding='utf-8')) if deliveries.exists() else []
    return [{'file': d['file'], 'added': d['added'][:10], 'rows': d['rows'], 'reviews_from': d['reviews_from'][:10],
             'reviews_to': d['reviews_to'][:10], **{k: d['db_import'].get(k, 0) for k in ('new', 'updated', 'unchanged')}}
            for d in reversed(rows)]


@app.delete('/api/uploads/{upload_id}')
def drop_upload(upload_id: str):
    pending_file(upload_id).unlink()
    return {'ok': True}


@app.post('/api/feedback')
def report_misread(event: Misread):
    if event.product_id not in latest_results():
        raise HTTPException(404, f'No analysis for product {event.product_id}')
    FEEDBACK.parent.mkdir(parents=True, exist_ok=True)
    row = {'at': datetime.now().isoformat(timespec='seconds'), **event.model_dump(),
           'text': clean(event.text), 'where': clean(event.where)}
    with FEEDBACK_LOCK, FEEDBACK.open('a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')
        f.flush()
    return {'ok': True, 'reported': sorted(misread(event.product_id, event.said))}


@app.get('/api/feedback/{product_id}')
def feedback(product_id: str):
    return {'complaint': sorted(misread(product_id, 'complaint')), 'praise': sorted(misread(product_id, 'praise'))}


class TraceIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    product_id: str | None = Field(default=None, max_length=40)  # whose BERTopic groups step ⑥ looks in


@app.get('/api/trace/status')
def trace_status():
    """The 분석 과정 page's models: the first call starts loading them (about a minute)."""
    results = latest_results()
    examples = [(p, text) for p, text in review_trace.EXAMPLES if p in results]
    return {**review_trace.status([(results[p], text) for p, text in examples]),
            'examples': [{'text': text, 'product': p} for p, text in examples]}


@app.post('/api/trace')
async def trace_review(body: TraceIn):
    """One review through ②-⑥ with the real models; nothing is saved."""
    if review_trace.status()['status'] != 'ready':
        raise HTTPException(503, 'Models are still loading')
    folder = latest_results().get(body.product_id) if body.product_id else None
    if body.product_id and folder is None:
        raise HTTPException(404, f'No analysis for product {body.product_id}')
    report = load(folder / 'report.json') if folder else None
    trace = await run_in_threadpool(review_trace.run, body.text, folder, report, aspect_names())
    if trace['product']:
        trace['product']['name'] = short_name(report)
    return trace


class WebPage(StaticFiles):
    """The built page; a client-side route such as /aspects (no file extension) gets index.html, not a 404.
    Everything but the hashed bundles (assets/) is revalidated on every load, or a browser keeps an old logo or
    index.html after a rebuild."""
    async def get_response(self, path, scope):
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as e:
            if e.status_code != 404 or '.' in Path(path).name or path.startswith('api'):
                raise
            response = await super().get_response('index.html', scope)
        if not path.startswith('assets/'):
            response.headers['Cache-Control'] = 'no-cache'
        return response


if WEB.exists():
    app.mount('/', WebPage(directory=WEB, html=True), name='web')


def _warm():
    try:  # the first screen's two lists take 1-3 s cold: compute them once at start-up
        products()
        insights()
        aspects()
    except Exception as e:  # noqa: BLE001 - a cold cache is not worth failing the server for
        print('cache warm-up failed:', e)


threading.Thread(target=_warm, daemon=True).start()
