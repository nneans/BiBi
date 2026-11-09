"""Product analysis (framework ③-⑥): Kiwi units -> shared LoRA (aspect + per-aspect sentiment) -> per aspect·sentiment
bucket KURE-v1 -> BERTopic.

analysis text (2_preprocessing/preprocess.py) -> Kiwi units (bibi_reviews.units)
-> frozen post-trained KcELECTRA + shared LoRA: which of the 13 aspects each unit mentions, and each aspect's own
   sentiment (POS/NEG/NEUTRAL/NONE/MIXED, REVIEW when unsure or untrained)
-> for every (aspect, POS|NEG) bucket of this product: KURE-v1 sentence embeddings -> BERTopic (UMAP 5D + HDBSCAN)
   = the detailed reasons. No noise reassignment, no group merging: HDBSCAN's groups are reported as they are.
-> report.json: per aspect how often it is mentioned, how positive/negative, and the reason groups on each side.

What is counted is a customer's purchase ('voice' = purchase_id from preprocessing), not a review: an original
review and its 한달사용 follow-up share it. Mention shares, positive/negative shares, group sizes and the rising test
count voices; review totals still count every review. Period prevalence counts purchases with a review in that
period. Independent tests are withheld when a purchase appears in both periods; otherwise Fisher exact tests
and per-product Benjamini-Hochberg flag exploratory increases. Every product_id is analysed on its own.

Scores are uncalibrated (thresholds 0.5).
Usage: python analyze_product.py <product_id> [<product_id> ...] | --all  [--model 5_classifier/model]
Results: results/<checkpoint id>/<product_id>/ (units.jsonl, report.json)
"""
import sys

sys.modules['tensorflow'] = None  # umap imports TensorFlow if it is installed; it is never used here
from bibi_reviews.cpu import pin_to_efficiency_cores  # noqa: E402
pin_to_efficiency_cores()  # before numba/torch load: this PC's P-cores are unstable (see bibi_reviews/cpu.py)

import argparse  # noqa: E402
import csv  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import time  # noqa: E402
import traceback  # noqa: E402
from collections import Counter, defaultdict  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402
import pyarrow as pa  # noqa: E402
import pyarrow.compute as pc  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402
import torch  # noqa: E402
from bertopic import BERTopic  # noqa: E402
from bertopic.backend._sentencetransformers import SentenceTransformerBackend  # noqa: E402
from hdbscan import HDBSCAN  # noqa: E402
from kiwipiepy import Kiwi  # noqa: E402
from sentence_transformers import SentenceTransformer  # noqa: E402
from sklearn.feature_extraction.text import CountVectorizer  # noqa: E402
from umap import UMAP  # noqa: E402

from bibi_reviews.joint_inference import annotate_units, iter_opinions  # noqa: E402
from bibi_reviews.joint_lora import JointModel  # noqa: E402
from bibi_reviews.paths import ANALYSIS_TEXT, CANONICAL_DIR, CANONICAL_REVIEWS, JOINT_MODEL, KURE_V1  # noqa: E402
from bibi_reviews.products import catalogue  # noqa: E402

from bibi_reviews.units import units as kiwi_units  # noqa: E402
from bibi_reviews.complaint_stats import period_context, complaint_counts  # noqa: E402

OUT = Path(__file__).resolve().parent
RESULTS_ROOT = OUT / 'results'
REPORT_VERSION = 4
NO_ASPECT = '(속성 없음)'
SEED = 20261022  # UMAP seed
RISING_FDR = 0.05          # exploratory BH threshold, per product, only for disjoint purchase sets
MIN_DOCS_FOR_TOPICS = 50   # below this many unique texts UMAP/HDBSCAN are not meaningful: the bucket stays one list
KEEP_TAGS = {'NNG', 'NNP', 'VV', 'VA', 'XR', 'MAG'}
HAS_LETTER = re.compile(r'[가-힣A-Za-z]')
# a lone vowel jamo inside the text = a typo like '규ㅐㄴ찮읔듯요' (ㅠ/ㅜ are crying faces, not typos)
GARBLED = re.compile(r'[ㅏ-ㅛㅡ-ㅣ]|[ㄱ-ㅎ](?=[가-힣])')
NAME_CHARS = re.compile(r'[^가-힣A-Za-z0-9]')
NAME_WORDS = re.compile(r'[가-힣A-Za-z0-9]+')
kiwi = Kiwi()
key = lambda r: re.sub(r'\s+', ' ', r['unit']).strip()  # noqa: E731


def read_reviews(columns, product_id):
    """Canonical normal reviews of one product; tz-aware timestamps are cast to text (to_pylist on them crashes pyarrow)."""
    table = pq.read_table(CANONICAL_REVIEWS, columns=columns + ['product_id'])
    table = table.filter(pc.equal(table['product_id'], product_id)).drop_columns(['product_id'])
    if 'created_at' in columns:
        table = table.set_column(table.schema.get_field_index('created_at'), 'created_at',
                                 pc.cast(table['created_at'], pa.string()))
    return table.to_pylist()


def product_reviews(product):
    """The product's normal reviews with their analysis text and purchase_id (both made by 2_preprocessing/preprocess.py)."""
    reviews = read_reviews(['review_id', 'product_name', 'rating', 'created_at', 'review_text_raw'], product)
    extra = {r['review_id']: r for r in pq.read_table(ANALYSIS_TEXT, columns=['review_id', 'analysis_text', 'purchase_id'],
                                                      filters=[('product_id', '=', product)]).to_pylist()}
    for r in reviews:
        r.update(product_id=product, analysis_text=extra[r['review_id']]['analysis_text'],
                 purchase_id=extra[r['review_id']]['purchase_id'])
    return reviews


def product_names(product_id):
    """Every name the product was sold under (canonical + original), for dropping units that only repeat it."""
    with (CANONICAL_DIR / 'product_name_aliases.csv').open(encoding='utf-8-sig') as f:
        rows = [r for r in csv.DictReader(f) if r['product_id'] == product_id]
    return {n for r in rows for n in (r['product_name_original'], r['canonical_product_name']) if n}


def is_name_only(unit, names):
    """'손질 생 새우살 900g 깐새우' copied from the title is not an opinion; '... 새우살 좋습니다' keeps its evaluation."""
    flat = NAME_CHARS.sub('', unit)
    if len(flat) < 6:
        return False
    words = set(NAME_WORDS.findall(unit))
    return (any(flat in NAME_CHARS.sub('', n) for n in names)
            or words <= set().union(*(NAME_WORDS.findall(n) for n in names)))


def kiwi_tokens(text):
    return [t.form + ('다' if t.tag in ('VV', 'VA') else '') for t in kiwi.tokenize(text) if t.tag in KEEP_TAGS]


def write_jsonl(path, rows):
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8', newline='\n') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    tmp.replace(path)


def voices_of(reviews):
    """review_id -> voice (one customer's purchase)."""
    return {r['review_id']: r['purchase_id'] for r in reviews}


def units_of(reviews, names):
    """② Kiwi units of the analysis text; a unit repeated inside one review is kept once."""
    rows, voice = [], voices_of(reviews)
    for r in reviews:
        text, seen = r['analysis_text'], set()
        for s, e in kiwi_units(kiwi, text, True):
            unit = text[s:e]
            if HAS_LETTER.search(unit) and not is_name_only(unit, names) and key({'unit': unit}) not in seen:
                seen.add(key({'unit': unit}))
                identity = json.dumps([r.get('product_id'), r['review_id'], text, s, e], ensure_ascii=False)
                rows.append({'review_id': r['review_id'], 'voice': voice[r['review_id']], 'month': r['created_at'][:7],
                             'product_id': r.get('product_id'), 'unit': unit, 'start': s, 'end': e,
                             'offset_basis': 'analysis_text', 'analysis_text': text,
                             'review_text': r.get('review_text_raw'),
                             'unit_id': hashlib.sha256(identity.encode()).hexdigest()})
    return rows


def topics_for(texts_with_counts, embedder):
    """④⑥ KURE embeddings -> BERTopic (UMAP 5D + HDBSCAN). Keywords may come from one group alone (min_df=1),
    because a bucket is already one aspect and one sentiment and often holds a single group."""
    docs = list(texts_with_counts)
    if len(docs) < MIN_DOCS_FOR_TOPICS:
        return docs, np.full(len(docs), -1), None, 0, None
    emb = embedder.encode(docs, batch_size=128, normalize_embeddings=True, show_progress_bar=False)
    size = max(15, round(0.01 * len(docs)))
    model = BERTopic(
        embedding_model=SentenceTransformerBackend(embedder),
        umap_model=UMAP(n_neighbors=15, n_components=5, min_dist=0.0, metric='cosine', random_state=SEED),
        hdbscan_model=HDBSCAN(min_cluster_size=size, metric='euclidean', cluster_selection_method='eom', prediction_data=True),
        vectorizer_model=CountVectorizer(tokenizer=kiwi_tokens, lowercase=False, min_df=1, token_pattern=None),
        top_n_words=8, nr_topics=None, verbose=False)
    topics, _ = model.fit_transform(docs, emb)
    return docs, np.array(topics), model, size, emb


def central_texts(texts, row_of, emb, k=3):
    """The group's own wording: texts nearest the count-weighted embedding centroid, preferring ones long enough
    to read alone."""
    if emb is None:
        return []
    names = list(texts)
    vecs = emb[[row_of[x] for x in names]]
    centre = (vecs * np.array([texts[x] for x in names])[:, None]).sum(0)
    order = np.argsort(-(vecs @ (centre / np.linalg.norm(centre))))
    readable = [names[i] for i in order if len(names[i].replace(' ', '')) >= 8 and not GARBLED.search(names[i])]
    return (readable or [names[i] for i in order])[:k]


def cluster(sel, embedder):
    """One bucket (units of one aspect and one sentiment) -> groups, and every text's group (-1 = noise)."""
    counts = Counter(key(r) for r in sel)
    docs, topics, model, size, emb = topics_for(counts, embedder)
    row_of = {d: i for i, d in enumerate(docs)}
    members = defaultdict(Counter)
    for d, t in zip(docs, topics.tolist()):
        members[t][d] = counts[d]
    groups = [{'topic': int(t), 'units': sum(texts.values()), 'share': round(sum(texts.values()) / len(sel), 3),
               'unique_texts': len(texts), 'keywords': [w for w, _ in model.get_topic(t)][:8] if t != -1 else [],
               'top_texts': [f'{x} ({n})' for x, n in texts.most_common(5)],
               'representative': central_texts(texts, row_of, emb) if t != -1 else []} for t, texts in members.items()]
    return groups, dict(zip(docs, topics.tolist())), size


def clustering_state(unique_texts, named_groups):
    if unique_texts < MIN_DOCS_FOR_TOPICS:
        return 'insufficient_data'
    return 'clustered' if named_groups else 'no_clusters'


def rows_by_aspect(rows):
    """⑤ (aspect, sentiment) buckets: a unit is copied into every aspect it mentions, with that aspect's sentiment."""
    result = defaultdict(list)
    for row in rows:
        for aspect, sentiment in iter_opinions(row):
            aspect = NO_ASPECT if aspect == '(미배정)' else aspect
            result[aspect].append({**row, 'sentiment': sentiment})
    return result


def benjamini_hochberg(pvalues, fdr):
    order = np.argsort(pvalues)
    n, passed = len(pvalues), np.zeros(len(pvalues), bool)
    ranked = np.array(pvalues)[order]
    below = np.where(ranked <= fdr * np.arange(1, n + 1) / n)[0]
    if len(below):
        passed[order[:below.max() + 1]] = True
    return passed


def main(product, model, embedder):
    start = time.perf_counter()
    results = RESULTS_ROOT / product
    results.mkdir(parents=True, exist_ok=True)
    meta = catalogue()[product]
    reviews = product_reviews(product)
    rows = annotate_units(units_of(reviews, product_names(product)), model)
    print(f"{meta['name']}: {len(reviews)} reviews -> {len(rows)} units | {(time.perf_counter() - start) / 60:.1f} min", flush=True)
    if not rows:
        write_jsonl(results / 'units.jsonl', rows)
        return write_report(results, product, meta, reviews, rows, {}, {}, model, start)

    context = period_context(reviews)

    buckets = {}
    by_aspect = rows_by_aspect(rows)
    for aspect, sel_all in by_aspect.items():
        for label in ['NEG', 'POS']:
            sel = [r for r in sel_all if r['sentiment'] == label]
            if not sel:
                continue
            groups, text_group, size = cluster(sel, embedder)
            group_rows = defaultdict(list)
            for r in sel:
                g = text_group.get(key(r), -1)
                group_rows[g].append(r)
            bucket_voices = len({r['voice'] for r in sel})
            for g in groups:
                members = group_rows[g['topic']]
                g.update(complaint_counts(members, context), units=len(members))
                g['share'] = round(g['voices'] / bucket_voices, 3)
            unique = len({key(r) for r in sel})
            buckets[f'{aspect}|{label}'] = {
                'aspect': aspect, 'label': label, 'units': len(sel), 'voices': bucket_voices, 'min_cluster_size': size,
                'unique_texts': unique, 'clustering_status': clustering_state(unique, sum(g['topic'] != -1 for g in groups)),
                'groups': sorted(groups, key=lambda g: (g['topic'] == -1, -g['voices'])), 'text_group': text_group}
            print(f"  {aspect}|{label}: {len(sel)} units -> {len([g for g in groups if g['topic'] != -1])} groups", flush=True)

    # rising complaints: every named NEG group of the product tested together
    neg = [g for b in buckets.values() if b['label'] == 'NEG' for g in b['groups']
           if g['topic'] != -1 and g['p_rising'] is not None]
    passed = benjamini_hochberg([g['p_rising'] for g in neg], RISING_FDR) if neg else []
    for g, ok in zip(neg, passed):
        g['rising'] = bool(ok and g['change_pp'] > 0)
    for r in rows:
        selected = [(NO_ASPECT if a == '(미배정)' else a, label) for a, label in iter_opinions(r)]
        r['groups'] = {a: buckets[f'{a}|{label}']['text_group'].get(key(r), -1)
                       for a, label in selected if f'{a}|{label}' in buckets}
        r['group_status'] = {
            a: ('insufficient_data' if buckets[f'{a}|{label}']['clustering_status'] == 'insufficient_data'
                else 'noise' if r['groups'][a] == -1 else 'clustered')
            for a, label in selected if f'{a}|{label}' in buckets}
    write_jsonl(results / 'units.jsonl', rows)
    write_report(results, product, meta, reviews, rows, by_aspect, buckets, model, start)


def write_report(results, product, meta, reviews, rows, by_aspect, buckets, model, start):
    voice = voices_of(reviews)
    n_voices = len(set(voice.values()))
    context = period_context(reviews)
    aspects = []
    for aspect, sel_all in by_aspect.items():
        c = Counter(label for _, label in {(r['voice'], r['sentiment']) for r in sel_all})  # each customer once per label
        rated = c['POS'] + c['NEG']
        months = defaultdict(Counter)
        for _, label, m in {(r['voice'], r['sentiment'], r['month']) for r in sel_all}:
            months[label][m] += 1
        aspects.append({'aspect': aspect, 'voices': len({r['voice'] for r in sel_all}),
                        'voices_share': round(len({r['voice'] for r in sel_all}) / max(n_voices, 1), 4),
                        'units': len(sel_all), 'labels': dict(c),
                        'pos_share': round(c['POS'] / rated, 3) if rated else None,
                        'neg_share': round(c['NEG'] / rated, 3) if rated else None,
                        'months': {label: dict(sorted(ms.items())) for label, ms in months.items()}})
    aspects.sort(key=lambda a: (a['aspect'] == NO_ASPECT, -a['voices_share']))
    months = sorted({r['created_at'][:7] for r in reviews})
    report = {'product_id': product, 'product_name': meta['name'], 'category': meta['category'], 'reviews': len(reviews),
              'voices': n_voices, 'voices_by_month': {m: len(v) for m, v in context['voices_by_month'].items()},
              'period_count_basis': 'purchases_with_review_in_each_period',
              'period_anchor': 'product_last_observed_review_month_may_be_partial',
              'units': len(rows),
              'sentiment_labels': dict(Counter(label for r in rows for _, label in iter_opinions(r))),
              'sentiment_count_basis': 'aspect_opinions',
              'schema': model.info.get('schema'),
              'period': [months[0], months[-1]] if months else None, 'recent_months': context['recent_months'],
              'recent_voices': len(context['recent_voices']),
              'earlier_voices': len(context['earlier_voices']),
              'overlapping_period_voices': len(context['recent_voices'] & context['earlier_voices']),
              'thresholds': {'aspect': model.info['aspect_threshold'], 'sentiment': model.info['sentiment_threshold'],
                             'status': 'uncalibrated', 'rising_fdr': RISING_FDR},
              'joint_model': {'checkpoint_id': model.checkpoint_id, 'status': model.info['status'],
                              'training': {k: model.info.get('training', {}).get(k)
                                           for k in ['data_sha256', 'epochs', 'units', 'aspect_positive_counts',
                                                     'aspect_negative_counts']}},
              'aspects': aspects,
              'buckets': {k: {x: v[x] for x in v if x != 'text_group'} for k, v in buckets.items()},
              'report_version': REPORT_VERSION, 'seconds': time.perf_counter() - start}
    report_tmp = results / 'report.tmp'
    report_tmp.write_text(json.dumps(report, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    report_tmp.replace(results / 'report.json')
    print(f"done {meta['name']} | {(time.perf_counter() - start) / 60:.1f} min", flush=True)


def completed_result(folder, checkpoint_id, expected_reviews):
    report_path, units_path = folder / 'report.json', folder / 'units.jsonl'
    if not report_path.exists() or not units_path.exists():
        return False
    try:
        report = json.loads(report_path.read_text(encoding='utf-8'))
        identity = report['joint_model']['checkpoint_id'], report['report_version'], report['reviews']
        expected_units = report['units']
    except (json.JSONDecodeError, KeyError):
        return False
    if identity != (checkpoint_id, REPORT_VERSION, expected_reviews):
        raise ValueError(f'Resume checkpoint, version or reviews mismatch: {folder}')
    with units_path.open(encoding='utf-8') as stream:
        return sum(bool(line.strip()) for line in stream) == expected_units


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Per-product aspect·sentiment analysis with the shared LoRA model')
    parser.add_argument('product', nargs='*', default=['296889036'])
    parser.add_argument('--all', action='store_true')
    parser.add_argument('--model', type=Path, default=JOINT_MODEL)
    parser.add_argument('--device', default=None, help='cpu or cuda; default follows torch availability')
    parser.add_argument('--embedding-device', default=None, help='Embedding device; defaults to --device, use cpu when GPU memory is limited')
    parser.add_argument('--resume', action='store_true', help='Skip complete matching product outputs; provenance is checked by the exporter')
    args = parser.parse_args()
    device = args.device or ('cuda' if torch.cuda.is_available() else 'cpu')
    model = JointModel.load(args.model, device=device)
    RESULTS_ROOT = OUT / 'results' / model.checkpoint_id[:12]
    embedder = SentenceTransformer(str(KURE_V1), device=args.embedding_device or device, local_files_only=True)
    products, failures = catalogue(), []
    for product in (list(products) if args.all else args.product):
        try:
            if args.resume and completed_result(RESULTS_ROOT / product, model.checkpoint_id, products[product]['reviews']):
                print(f'skip completed {product}', flush=True)
                continue
            main(product, model, embedder)
        except Exception:
            traceback.print_exc()
            print(f'error {product}', flush=True)
            failures.append(product)
    if failures:
        raise SystemExit(f'Incomplete products: {failures}')
