"""Complaint map of one product: one point per purchase with a complaint, similar complaints close together,
groups coloured and named on the map (in the style of DataMapPlot).

Point = mean KURE-v1 embedding of the purchase's NEG units; place = UMAP 2D (cosine); groups = HDBSCAN on the 2D
layout itself, so a group is also one region on screen; name = a short typical complaint sentence of the group.
Trend: the last 3 complete months against the same months a year earlier (as api.py), binomial test, BH 5%.

Reads  6_analysis/results/<model id>/<product_id>/units.jsonl, report.json
Writes 6_analysis/results/<model id>/<product_id>/graph.json
Usage: python 8_dashboard/build_graph.py 296889036 [more ids] [--k 5] [--min-sim 0.5] [--max-nodes 3000]
       python 8_dashboard/build_graph.py --all-analysed --missing   # every current product without a map
"""
import sys
sys.modules['tensorflow'] = None  # umap imports TensorFlow if it is installed; it is never used here
from bibi_reviews.cpu import pin_to_efficiency_cores  # noqa: E402
pin_to_efficiency_cores()

import argparse  # noqa: E402
import traceback  # noqa: E402
import calendar  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
from collections import Counter, defaultdict  # noqa: E402
from functools import lru_cache  # noqa: E402

import numpy as np  # noqa: E402
import pyarrow.compute as pc  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402
import torch  # noqa: E402
from sentence_transformers import SentenceTransformer  # noqa: E402
from scipy.stats import binomtest  # noqa: E402
from sklearn.cluster import HDBSCAN  # noqa: E402
from umap import UMAP  # noqa: E402

from bibi_reviews.paths import CANONICAL_REVIEWS, KURE_V1  # noqa: E402
from bibi_reviews.results import current_results  # noqa: E402

MIN_BASELINE_PURCHASES = 100  # same rule and number as api.py
MIN_LAYOUT = 6               # complaint reviews UMAP needs; fewer are drawn on a circle
MIN_DUPLICATE_CHARS = 20      # a repeated review text this long is one customer posting again, not a new voice


def product_dir(product_id):
    folder = current_results().get(product_id)
    if folder is None or not (folder / 'units.jsonl').exists():
        raise SystemExit(f'No analysis for {product_id}: run 6_analysis/analyze_product.py {product_id} first')
    return folder


def complaints(units_path):
    """One entry per purchase ('voice') with a complaint, keyed by its first review's id: NEG units, aspects, month,
    text. A repeated long text is counted once, so a copy-pasted review cannot make a group look large or rising."""
    by_voice = {}
    for line in units_path.read_text(encoding='utf-8').splitlines():
        u = json.loads(line)
        neg = [a for a, s in (u.get('aspect_sentiments') or {}).items() if s == 'NEG']
        if not neg:
            continue
        key = u.get('voice') or u['review_id']
        r = by_voice.setdefault(key, {'id': u['review_id'], 'units': [], 'aspects': [], 'month': u['month'],
                                      'texts': []})
        if (u['month'], u['review_id']) < (r['month'], r['id']):
            r.update(id=u['review_id'], month=u['month'])
        text = u.get('review_text') or u['analysis_text']
        if text not in r['texts']:
            r['texts'].append(text)
        if u['unit'] not in r['units']:
            r['units'].append(u['unit'])
        r['aspects'] += [a for a in neg if a not in r['aspects']]
    out, seen = {}, set()
    for r in sorted(by_voice.values(), key=lambda r: (r['month'], r['id'])):
        full = ' '.join(' / '.join(r['texts']).split())
        if len(full) >= MIN_DUPLICATE_CHARS and full in seen:  # short ones ("맛없어요") are different people
            continue
        seen.add(full)
        out[r['id']] = {'units': r['units'], 'aspects': r['aspects'], 'month': r['month'], 'text': ' / '.join(r['texts'])}
    return out


def review_facts(product_id):
    """review_id -> 'YYYY-MM-DD' (creation date), and review_id -> star rating, for one product."""
    table = pq.read_table(CANONICAL_REVIEWS, columns=['review_id', 'created_at', 'rating', 'product_id'],
                          filters=[('product_id', '=', product_id)])
    rids = table['review_id'].to_pylist()
    dates = {rid: ts.date().isoformat() for rid, ts in zip(rids, table['created_at'].to_pylist()) if ts is not None}
    return dates, dict(zip(rids, table['rating'].to_pylist()))


def sample(ids, reviews, limit):
    """At most `limit` of `ids`, each main aspect keeping its share; fixed order by hash."""
    if len(ids) <= limit:
        return list(ids)
    by_aspect = defaultdict(list)
    for rid in ids:
        by_aspect[reviews[rid]['aspects'][0]].append(rid)
    keep = set()
    for group in by_aspect.values():
        group.sort(key=lambda rid: hashlib.sha256(rid.encode()).hexdigest())
        keep.update(group[:max(1, round(limit * len(group) / len(ids)))])
    return [rid for rid in ids if rid in keep]


def layout(emb):
    if len(emb) < MIN_LAYOUT:  # too few for UMAP: on a circle, in order
        angle = np.linspace(0, 2 * np.pi, len(emb), endpoint=False)
        return np.stack([np.cos(angle), np.sin(angle)], axis=1) * 250 if len(emb) > 1 else np.zeros((len(emb), 2))
    xy = UMAP(n_neighbors=min(15, len(emb) - 1), min_dist=0.05, metric='cosine', random_state=42).fit_transform(emb)
    xy = xy - np.median(xy, axis=0)
    r = np.linalg.norm(xy, axis=1, keepdims=True)
    edge = np.percentile(r, 95)
    xy = np.where(r > edge, xy / np.maximum(r, 1e-9) * (edge + np.minimum((r - edge) * .15, edge * .1)), xy)
    return xy / np.abs(xy).max() * 500


def pull_islands(xy, group, far=1.4, to=1.25):
    """Move a group lying far out in, unchanged in shape: one remote island would make the rest of the map small."""
    if len(xy) < MIN_LAYOUT:
        return xy
    centre = np.median(xy, axis=0)
    r = np.linalg.norm(xy - centre, axis=1)
    r90 = np.percentile(r, 90)
    xy = xy.copy()
    for g in set(group.tolist()) - {-1}:
        members = group == g
        mid = np.median(xy[members], axis=0) - centre
        dist = np.linalg.norm(mid)
        if dist > far * r90:
            xy[members] -= mid / dist * (dist - to * r90)
    return xy / np.abs(xy).max() * 500


BROKEN = re.compile('[ㄱ-ㅣ]')  # a lone jamo: a typo such as "거ㅐㄴ찮아요" (ㅠㅜㅋㅎ are allowed)


def readable(text):
    return not BROKEN.search(re.sub('[ㅠㅜㅋㅎ]', '', text))


def name_of(members, ids, reviews, unit_emb, row, centre, rating):
    """The group's name and 3 more typical sentences: the shortest readable sentence near the group's centre.
    Sentences of reviews with 3 stars or fewer come first: the classifier sometimes reads praise as a complaint
    ("아이스팩에 얼음도 남아있고"), and low-rated ones are far more often real complaints."""
    worst = {}
    for i in members:
        for t in reviews[ids[i]]['units']:
            worst[t] = min(worst.get(t, 5), rating.get(ids[i]) or 5)
    texts = sorted(worst)
    sims = unit_emb[[row[t] for t in texts]] @ centre
    order = np.argsort(-sims)
    best = sims[order[0]]
    low = [texts[j] for j in order[:25] if sims[j] >= best - .08 and worst[texts[j]] <= 3 and readable(texts[j])]
    near = [texts[j] for j in order[:10] if sims[j] >= best - .05]
    pool = low or [t for t in near if readable(t)] or near
    label = min(pool, key=lambda t: (len(t) if len(t) >= 6 else 99, t))
    rest = [texts[j] for j in order[:25] if texts[j] != label and readable(texts[j])]
    examples = sorted(rest, key=lambda t: worst[t] > 3)[:3]  # low-rated first, closeness kept within each
    return ' '.join(label.split()), [' '.join(e.split()) for e in examples]


def benjamini_hochberg(pvalues, fdr=.05):
    order = np.argsort(pvalues)
    passed = np.zeros(len(pvalues), bool)
    below = np.where(np.array(pvalues)[order] <= fdr * np.arange(1, len(pvalues) + 1) / len(pvalues))[0]
    if len(below):
        passed[order[:below.max() + 1]] = True
    return passed


@lru_cache(maxsize=1)
def data_until():
    table = pq.read_table(CANONICAL_REVIEWS, columns=['created_at'])
    return pc.max(table['created_at']).as_py().date()


def month_range(first, last):
    y, m = map(int, first.split('-'))
    out = []
    while f'{y:04d}-{m:02d}' <= last:
        out.append(f'{y:04d}-{m:02d}')
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def last_year(month):
    y, m = map(int, month.split('-'))
    return f'{y - 1:04d}-{m:02d}'


def periods(report):
    """(recent, baseline, kind): the last 3 complete months, and the same months a year earlier ('last_year'), else
    the 3 months before ('previous'), else every earlier month ('earlier'); food reviews are seasonal."""
    until = data_until()
    partial = until.strftime('%Y-%m') if until.day < calendar.monthrange(until.year, until.month)[1] else None
    complete = [m for m in month_range(*report['period']) if m != partial]  # every calendar month, empty ones too
    recent = complete[-3:]
    yoy = [last_year(m) for m in recent]
    if all(m in complete for m in yoy) and sum(report['voices_by_month'].get(m, 0) for m in yoy) >= MIN_BASELINE_PURCHASES:
        return set(recent), set(yoy), 'last_year'
    previous = complete[-6:-3]
    if len(previous) == 3 and sum(report['voices_by_month'].get(m, 0) for m in previous) >= MIN_BASELINE_PURCHASES:
        return set(recent), set(previous), 'previous'
    return set(recent), set(complete[:-3]), 'earlier'


def trend(clusters, members_of, ids, reviews, report):
    recent, earlier, kind = periods(report)
    recent_voices = sum(report['voices_by_month'].get(m, 0) for m in recent)
    earlier_voices = sum(report['voices_by_month'].get(m, 0) for m in earlier)
    share = recent_voices / max(recent_voices + earlier_voices, 1)
    for c in clusters:
        months = [reviews[ids[i]]['month'] for i in members_of[c['id']]]
        k, n0 = sum(m in recent for m in months), sum(m in earlier for m in months)
        n = k + n0
        c.update(recent_reviews=k,
                 per_100_recent=round(100 * k / max(recent_voices, 1), 2),
                 per_100_earlier=round(100 * n0 / max(earlier_voices, 1), 2),
                 recent_per_month=round(k / max(len(recent), 1), 1),
                 earlier_per_month=round(n0 / max(len(earlier), 1), 1),
                 p_rising=float(binomtest(k, n, share, alternative='greater').pvalue) if n else 1.0)
    passed = benjamini_hochberg([c['p_rising'] for c in clusters]) if clusters else []
    for c, ok in zip(clusters, passed):
        c['rising'] = bool(ok and c['per_100_recent'] > c['per_100_earlier']
                           and c['recent_per_month'] > c['earlier_per_month'])  # up in rate AND in plain counts
    return {'recent_months': sorted(recent), 'baseline_months': sorted(earlier), 'baseline': kind}


def build(product_id, embedder, k, min_sim, max_nodes):
    folder = product_dir(product_id)
    report = json.loads((folder / 'report.json').read_text(encoding='utf-8'))
    reviews = complaints(folder / 'units.jsonl')
    ids = sorted(reviews)
    texts = sorted({t for i in ids for t in reviews[i]['units']})
    row = {t: i for i, t in enumerate(texts)}
    unit_emb = embedder.encode(texts, batch_size=128, normalize_embeddings=True, show_progress_bar=False)
    emb = (np.stack([unit_emb[[row[t] for t in reviews[i]['units']]].mean(0) for i in ids]) if ids
           else np.zeros((0, unit_emb.shape[1] if len(texts) else 1024), np.float32))
    emb /= np.maximum(np.linalg.norm(emb, axis=1, keepdims=True), 1e-9)
    xy = layout(emb)

    dates, rating = review_facts(product_id)
    min_size = max(8, round(len(ids) * .015))
    # groups of 1.5%-15% of the reviews: without the cap one dense centre swallows most of the map
    labels = (HDBSCAN(min_cluster_size=min_size, min_samples=5,
                      max_cluster_size=max(round(len(ids) * .15), 2 * min_size)).fit_predict(xy)
              if len(ids) >= 2 * min_size else np.full(len(ids), -1))  # too few complaints for any group
    sizes = Counter(int(c) for c in labels if c >= 0)
    renumber = {c: n for n, (c, _) in enumerate(sizes.most_common())}  # 0 = largest group
    group = np.array([renumber.get(int(c), -1) for c in labels])
    xy = pull_islands(xy, group)
    clusters, members_of = [], {}
    for n in range(len(renumber)):
        members = members_of[n] = np.flatnonzero(group == n)
        centre = emb[members].mean(0)
        centre /= np.linalg.norm(centre)
        label, examples = name_of(members, ids, reviews, unit_emb, row, centre, rating)
        aspect = Counter(reviews[ids[i]]['aspects'][0] for i in members).most_common(1)[0][0]
        clusters.append({'id': n, 'label': label, 'examples': examples, 'reviews': int(len(members)),
                         'share': round(len(members) / len(ids), 4), 'aspect': aspect,
                         'x': round(float(np.median(xy[members, 0])), 1),
                         'y': round(float(np.median(xy[members, 1])), 1)})

    compared = trend(clusters, members_of, ids, reviews, report)

    shown = sample(ids, reviews, max_nodes)
    index = {rid: i for i, rid in enumerate(ids)}
    pick = np.array([index[rid] for rid in shown], dtype=int)
    sim = emb[pick] @ emb[pick].T
    np.fill_diagonal(sim, -1)
    edges = {}
    for a in range(len(pick)):
        for b in np.argsort(-sim[a])[:k]:
            if sim[a, b] >= min_sim:
                edges[tuple(sorted((a, int(b))))] = round(float(sim[a, b]), 3)

    graph = {'product_id': product_id,
             'basis': 'mean KURE-v1 embedding of NEG units per review; UMAP 2D layout; HDBSCAN groups on the layout',
             'k': k, 'min_sim': min_sim, 'complaint_reviews': len(ids), 'shown': len(shown),
             'data_until': data_until().isoformat(), **compared,
             'unclustered': int((group < 0).sum()), 'clusters': clusters,
             'nodes': [{'id': rid, 'cluster': int(group[i]), 'aspects': reviews[rid]['aspects'],
                        'complaint': reviews[rid]['units'], 'text': reviews[rid]['text'],
                        'month': reviews[rid]['month'], 'date': dates.get(rid),
                        'x': round(float(xy[i, 0]), 1), 'y': round(float(xy[i, 1]), 1)}
                       for i in pick.tolist() for rid in [ids[i]]],
             'links': [{'source': shown[a], 'target': shown[b], 'sim': s} for (a, b), s in sorted(edges.items())],
             # every complaint review, newest first, even when the map draws a sample
             'quotes': sorted(({'id': rid, 'cluster': int(group[i]), 'date': dates.get(rid) or reviews[rid]['month'],
                                'aspects': reviews[rid]['aspects'], 'text': ' / '.join(reviews[rid]['units'])}
                               for i, rid in enumerate(ids)), key=lambda q: (q['date'], q['id']), reverse=True)}
    out = folder / 'graph.json'
    out.write_text(json.dumps(graph, ensure_ascii=False) + '\n', encoding='utf-8')
    top = ', '.join(f'{c["label"]} ({c["reviews"]}{" UP" if c["rising"] else ""})' for c in clusters[:5])
    print(f'{out}: {len(shown)} of {len(ids)} complaint reviews, {len(clusters)} groups '
          f'({graph["unclustered"]} in none), {len(graph["links"])} links; largest: {top}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('product_ids', nargs='*')
    parser.add_argument('--all-analysed', action='store_true', help='every product with a current analysis')
    parser.add_argument('--missing', action='store_true', help='skip products that already have graph.json')
    parser.add_argument('--k', type=int, default=5)
    parser.add_argument('--min-sim', type=float, default=.5)
    parser.add_argument('--max-nodes', type=int, default=3000)
    args = parser.parse_args()
    wanted = list(current_results()) if args.all_analysed else args.product_ids
    if not wanted:
        parser.error('give product ids or --all-analysed')
    if args.missing:
        wanted = [p for p in wanted if not (current_results().get(p) and (current_results()[p] / 'graph.json').exists())]
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    embedder = SentenceTransformer(str(KURE_V1), device=device, local_files_only=True)
    failed = []
    for product_id in wanted:
        try:
            build(product_id, embedder, args.k, args.min_sim, args.max_nodes)
        except SystemExit as missing:  # not analysed yet: skip it, keep going
            print(missing)
        except Exception:  # noqa: BLE001 - one product must not stop a run over all of them
            traceback.print_exc()
            failed.append(product_id)
    if failed:
        sys.exit(f'failed: {" ".join(failed)}')


if __name__ == '__main__':
    main()
