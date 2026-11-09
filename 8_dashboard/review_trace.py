"""One review through the framework, step by step, for the dashboard's 분석 과정 page (POST /api/trace).

  ② Kiwi units (bibi_reviews.units, as 6_analysis does)   ③ shared LoRA: aspects + each aspect's sentiment
  ④ KURE-v1 sentence vector, placed on a 2D map of the     ⑥ the nearest BERTopic group of the chosen product's
    product's own sentences                                 (aspect, sentiment) bucket, by cosine to the group's
                                                            representative sentences

The map: a sample of the product's analysed units (a few from every POS/NEG group of units.jsonl, plus some that
no group took), embedded with KURE and laid out with t-SNE; a new sentence goes to the similarity-weighted mean of
its nearest sampled sentences. Built once per product and analysis (about 10-30 s), kept in memory.

Nothing is written. The models load once, in a background thread started by status(), and stay in memory.
"""
import json
import re
import threading
import time
from collections import defaultdict

import numpy as np

HAS_LETTER = re.compile(r'[가-힣A-Za-z]')
CLUSTERED = ('POS', 'NEG')  # the only labels 6_analysis groups
TOP_ASPECTS = 3  # aspect scores shown per unit, selected or not
PER_GROUP = 5  # map: sampled sentences per BERTopic group
MAX_GROUPED = 520
UNGROUPED = 110  # map: sentences no group took, for the grey background
NEIGHBOURS = 8
MEMBERS = 30  # ⑥: sentences of the matched group placed on the map
SEED = 0
# The 분석 과정 page's example reviews, each with the product it reads like (④ its map, ⑥ its groups). The first is
# run on its own when the page opens and is traced before status says ready; the rest right after, so a click on
# any of them answers at once.
EXAMPLES = (
    ('296889036', '배송은 빨라서 좋았는데 치즈가 눅눅해서 아쉬웠어요'),
    ('4320235869', '해동하니 얼음이 반이라 양이 생각보다 적었어요. 그래도 손질이 돼 있어서 요리하기 편해요'),
    ('5114732657', '전복이 살아서 도착했고 정말 싱싱해요. 다만 아이스팩이 다 녹아 있었어요'),
    ('300868056', '한 마리씩 진공포장이라 보관하기 편해요. 근데 가시가 생각보다 많았어요'),
    ('4701892040', '에어프라이어에 돌리니 겉은 바삭한데 너무 매워서 아이들은 못 먹었어요'),
    ('7826600725', '가격 대비 양은 많은데 뼈가 자주 씹혀서 손이 많이 가요'),
    ('296889036', '아직 먹어보지 않았네요'),
)

_lock = threading.Lock()
_map_lock = threading.Lock()
_state = {'status': 'idle', 'error': None, 'seconds': None}
_models = {}
_group_vectors = {}  # (report folder, mtime, bucket) -> (groups, centroid matrix)
_maps = {}  # (units.jsonl, mtime) -> map


def _report(folder):
    return json.loads((folder / 'report.json').read_text(encoding='utf-8'))


def _load(warm):
    try:
        start = time.monotonic()
        from bibi_reviews.cpu import pin_to_efficiency_cores
        pin_to_efficiency_cores()  # this process from now on; the dashboard itself is light
        from kiwipiepy import Kiwi
        from sentence_transformers import SentenceTransformer
        from bibi_reviews.joint_lora import JointModel
        from bibi_reviews.paths import JOINT_MODEL, KURE_V1
        _models.update(kiwi=Kiwi(), model=JointModel.load(JOINT_MODEL, device='cpu'),
                       kure=SentenceTransformer(str(KURE_V1), device='cpu'))
        for k, (folder, text) in enumerate(warm):  # caches only; the results are thrown away
            if k == 1:
                _state.update(status='ready', seconds=round(time.monotonic() - start, 1))
            _trace(text, folder, _report(folder), {})
        _state.update(status='ready', seconds=_state['seconds'] or round(time.monotonic() - start, 1))
        for folder in {f for f, _ in warm}:  # every bucket's group centroids, for reviews typed in
            report = _report(folder)
            for bucket in report['buckets']:
                if bucket.rsplit('|', 1)[-1] in CLUSTERED:
                    _groups(folder, report, bucket)
    except Exception as e:  # noqa: BLE001 - shown on the page instead of a dead thread
        if _state['status'] != 'ready':  # a later warm map failing leaves the page usable
            _state.update(status='failed', error=f'{type(e).__name__}: {e}')


def status(warm=()):
    """Starts loading on the first call. warm: (folder, text) pairs to trace in advance (the first before ready)."""
    with _lock:
        if _state['status'] in ('idle', 'failed'):
            _state.update(status='loading', error=None)
            threading.Thread(target=_load, args=(list(warm),), daemon=True).start()
    return dict(_state)


def _encode(texts):
    return _models['kure'].encode(list(texts), batch_size=64, normalize_embeddings=True, show_progress_bar=False)


def _groups(folder, report, bucket):
    """Groups of one bucket that have representative sentences, and their unit-length centroids."""
    path = folder / 'report.json'
    key = (str(folder), path.stat().st_mtime, bucket)
    if key not in _group_vectors:
        groups = [g for g in report['buckets'].get(bucket, {}).get('groups', [])
                  if g.get('topic', -1) != -1 and g.get('representative')]
        if groups:
            matrix = np.stack([_encode(g['representative']).mean(0) for g in groups])
            matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
        else:
            matrix = np.empty((0, 1024), np.float32)
        _group_vectors[key] = (groups, matrix)
    return _group_vectors[key]


def _map(folder):
    """{'texts', 'keys', 'xy' (0..1), 'vectors'} for the product's sampled sentences; key 'aspect|label|topic'
    for a sentence in a group, '' otherwise."""
    path = folder / 'units.jsonl'
    if not path.exists():
        return None
    cache = (str(path), path.stat().st_mtime)
    with _map_lock:
        if cache in _maps:
            return _maps[cache]
        from sklearn.manifold import TSNE
        grouped, loose = defaultdict(dict), {}
        with path.open(encoding='utf-8') as f:
            for line in f:
                row = json.loads(line)
                text = row['unit'].strip()
                keys = [f'{a}|{row["aspect_sentiments"].get(a)}|{t}' for a, t in (row.get('groups') or {}).items()
                        if t != -1 and row['aspect_sentiments'].get(a) in CLUSTERED]
                if keys:
                    grouped[keys[0]].setdefault(text, None)
                else:
                    loose.setdefault(text, None)
        rng = np.random.default_rng(SEED)
        per = PER_GROUP
        while per > 1 and sum(min(per, len(v)) for v in grouped.values()) > MAX_GROUPED:
            per -= 1
        texts, keys = [], []
        for key in sorted(grouped, key=lambda k: -len(grouped[k])):
            pool = list(grouped[key])
            for i in rng.permutation(len(pool))[:per]:
                texts.append(pool[i])
                keys.append(key)
        pool = list(loose)
        for i in rng.permutation(len(pool))[:UNGROUPED]:
            texts.append(pool[i])
            keys.append('')
        vectors = _encode(texts)
        xy = TSNE(n_components=2, metric='cosine', init='pca', perplexity=min(30, len(texts) - 1),
                  random_state=SEED).fit_transform(vectors)
        lo, hi = xy.min(0), xy.max(0)
        xy = (xy - lo) / np.where(hi > lo, hi - lo, 1)
        members = {k: list(v)[:MEMBERS] for k, v in grouped.items()}
        _maps[cache] = {'texts': texts, 'keys': keys, 'xy': xy, 'vectors': vectors, 'members': members,
                        'placed': {}}
        return _maps[cache]


def _place(m, vec):
    sims = m['vectors'] @ vec
    near = np.argsort(-sims)[:NEIGHBOURS]
    w = np.exp((sims[near] - sims[near].max()) * 20)
    x, y = (m['xy'][near] * w[:, None]).sum(0) / w.sum()
    return {'x': round(float(x), 4), 'y': round(float(y), 4),
            'near': [m['texts'][i] for i in near[:3]]}


def _members(m, key):
    """Map positions of up to MEMBERS sentences of one group (cached)."""
    if key not in m['placed']:
        texts = m['members'].get(key, [])
        m['placed'][key] = [[p['x'], p['y']] for p in (_place(m, v) for v in _encode(texts))] if texts else []
    return m['placed'][key]


def run(text, folder, report, names):
    if _state['status'] != 'ready':
        raise RuntimeError('models not loaded')
    return _trace(text, folder, report, names)


def _trace(text, folder, report, names):
    from bibi_reviews.joint_inference import annotate_units
    from bibi_reviews.text_clean import clean_review
    from bibi_reviews.units import units
    kiwi, model = _models['kiwi'], _models['model']
    timings = {}

    t = time.perf_counter()
    text = clean_review(text)
    spans = [(s, e) for s, e in units(kiwi, text, True) if HAS_LETTER.search(text[s:e])]
    timings['split'] = time.perf_counter() - t

    t = time.perf_counter()
    rows = annotate_units([{'unit': text[s:e]} for s, e in spans], model) if spans else []
    timings['classify'] = time.perf_counter() - t

    t = time.perf_counter()
    vectors = _encode([r['unit'] for r in rows]) if rows else np.empty((0, 1024))
    timings['embed'] = time.perf_counter() - t

    t = time.perf_counter()
    m = _map(folder) if folder is not None else None
    timings['map'] = time.perf_counter() - t

    t = time.perf_counter()
    out = []
    for (s, e), row, vec in zip(spans, rows, vectors):
        opinions = []
        for o in row['opinions']:
            sentiment = o['sentiment']
            match, reason = None, None
            if report is None:
                reason = 'no_product'
            elif sentiment not in CLUSTERED:
                reason = 'not_clustered'
            else:
                groups, matrix = _groups(folder, report, f"{o['aspect']}|{sentiment}")
                if not groups:
                    reason = 'no_groups'
                else:
                    sims = matrix @ vec
                    i = int(sims.argmax())
                    g = groups[i]
                    match = {'similarity': round(float(sims[i]), 3), 'keywords': g.get('keywords', [])[:5],
                             'representative': g['representative'][:3], 'voices': g.get('voices', g['units']),
                             'groups': len(groups), 'key': f"{o['aspect']}|{sentiment}|{g['topic']}",
                             'points': _members(m, f"{o['aspect']}|{sentiment}|{g['topic']}") if m else [],
                             'others': sorted((round(float(x), 3) for j, x in enumerate(sims) if j != i),
                                              reverse=True)[:4]}
            opinions.append({'aspect': o['aspect'], 'name': names.get(o['aspect'], o['aspect']),
                             'sentiment': sentiment, 'aspect_score': round(o['aspect_score'], 3),
                             'sentiment_score': round(o['sentiment_score'], 3),
                             'sentiment_scores': {k: round(v, 3)
                                                  for k, v in row['aspect_sentiment_scores'][o['aspect']].items()},
                             'group': match, 'no_group': reason})
        top = sorted(row['aspect_scores'].items(), key=lambda kv: -kv[1])[:TOP_ASPECTS]
        out.append({'text': row['unit'], 'start': s, 'end': e, 'opinions': opinions,
                    'top_aspects': [{'aspect': a, 'name': names.get(a, a), 'score': round(v, 3)} for a, v in top],
                    'vector': [round(float(x), 3) for x in vec[:16]], 'dims': int(vectors.shape[1]),
                    'position': _place(m, vec) if m else None})
    timings['group'] = time.perf_counter() - t
    return {'text': text, 'units': out, 'threshold': model.info['aspect_threshold'],
            'ms': {k: round(v * 1000) for k, v in timings.items()},
            'product': report and {'product_id': report['product_id'], 'name': report.get('product_name')},
            'map': m and {'points': [[round(float(x), 4), round(float(y), 4), k]
                                     for (x, y), k in zip(m['xy'], m['keys'])],
                          'texts': m['texts']}}
