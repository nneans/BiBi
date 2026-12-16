"""Export authentic upstream results to the existing compact dashboard contract.

No model inference or heavyweight imports at module import time. Current result
folders are supplied explicitly by the private runtime; legacy fixed run paths
from the original extraction scripts are deliberately not used.
"""
from collections import defaultdict
from datetime import date
import importlib.util
import json
from pathlib import Path
import re

from quantity_subreasons import PARENT_LABEL, subtype_snapshot, summarize_quantity
from high_rating_complaints import index_product, product_complaints
from post_review_queue import CACHE_FILE, load_suggestions, product_queue

# Existing dashboard product taxonomy from rules18.json. These rules classify
# product names only; every aspect, sentiment, topic and keyword comes from BiBi.
CATEGORY_RULES = (
    ('젓갈', '젓갈|새우젓|명란|창란|어란|낙지젓|오징어젓|조개젓|날치알'),
    ('육류', '불고기|대창|곱창|막창|삼겹|목살|한우|돼지|소고기|갈비|족발|편육|차돌|양지|우삼겹|오리'),
    ('치킨·닭', '치킨|닭|윙|너겟|가라아게|텐더|근위'),
    ('새우', '새우'), ('게살·맛살', '크래미|맛살|게살|크랩|게맛'),
    ('횟감·초밥', '초밥|횟감|회 |연어회|물회|유부'),
    ('건어물', '반건조|마른|건조|쥐포|진미|황태채|노가리|건어|피데기|과메기|멸치'),
    ('해물', '오징어|문어|쭈꾸미|주꾸미|낙지|전복|가리비|관자|조개|홍합|굴|해물|한치|소라|꼬막|바지락|키조개|해삼|멍게|게장|꽃게|대게|홍게|해산물|백합|우렁|골뱅이|미더덕'),
    ('생선', '고등어|연어|명태|동태|갈치|조기|굴비|꽁치|삼치|가자미|대구|생선|참치|장어|민어|우럭|광어|아귀|코다리|황태|북어|임연수|도미|방어|열기|볼락|홍어|가오리|청어|박대|서대|병어|아구|고니|곤이'),
    ('과일·채소', '아보카도|망고|리치|과일|딸기|블루베리|파인애플|채소|야채|후르츠|람부탄|망고스틴|체리|용과|두리안|베리|키위|자몽|마늘|양파|대파|버섯|옥수수'),
    ('전·튀김', '김치전|부추전|동태전|동그랑땡|전병|부침|고추튀김|모듬전|녹두전|해물전'),
    ('간편식', '튀김|만두|치즈스틱|치즈볼|떡볶이|순대|감자|분식|짬뽕|돈까스|돈가스|핫도그|피자|볶음밥|면|우동|라면|냉면|국수|밀키트|어묵|오뎅|탕|찌개|국'),
)


def product_category(name, category, rules=CATEGORY_RULES):
    if isinstance(category, str) and category.strip() not in ('', '-'):
        return category.strip()
    return next((label for label, pattern in rules if re.search(pattern, name)), '기타')


def product_metadata(pid, name, category, catalogue):
    """Existing dashboard metadata is authoritative; rules apply only to new IDs."""
    products = catalogue.get('products', {})
    if isinstance(products, list):
        products = {str(p['id']): p for p in products}
    known = products.get(str(pid))
    rules = catalogue.get('rules', CATEGORY_RULES)
    if known:
        name = known['name']
        return dict(nm=known.get('short') or name, full=name, c=product_category(name, known.get('cat'), rules), top=True)
    return dict(nm=name, full=name, c=product_category(name, None, rules), top=False)


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def dump(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False), encoding='utf-8')


def _day(value):
    return (date.fromisoformat(value[:10]) - date(2025, 1, 1)).days


def map_asset(graph, aspects):
    def mask(codes):
        return sum(1 << aspects[c] for c in set(codes or []) if c in aspects)
    nodes = graph['nodes']
    nix = {n['id']: i for i, n in enumerate(nodes)}
    neighbors = [[] for _ in nodes]
    for link in graph['links']:
        a, b = nix.get(link['source']), nix.get(link['target'])
        if a is not None and b is not None:
            neighbors[a].append((link['sim'], b))
            neighbors[b].append((link['sim'], a))
    clusters = [[c['id'], c['label'], c['reviews'], aspects.get(c['aspect'], -1), int(bool(c.get('rising'))),
                 c.get('recent_per_month'), c.get('earlier_per_month'), round(c['x'], 1), round(c['y'], 1),
                 c.get('examples', [])[:3]]
                for c in sorted(graph['clusters'], key=lambda c: -c['reviews'])]
    nd = [[round(n['x'], 1), round(n['y'], 1), -1 if n['cluster'] is None else n['cluster'],
           _day(n['date']), mask(n['aspects']), n['text'], n['complaint'],
           [j for _, j in sorted(neighbors[i], reverse=True)[:3]]]
          for i, n in enumerate(nodes)]
    quotes = []
    for quote in sorted(graph['quotes'], key=lambda q: q['date'], reverse=True):
        i = nix.get(quote['id'], -1)
        text = quote['text']
        if i >= 0 and text in (' '.join(nodes[i]['complaint']),
                               nodes[i]['complaint'][0] if nodes[i]['complaint'] else None):
            text = None
        quotes.append([_day(quote['date']), -1 if quote['cluster'] is None else quote['cluster'],
                       mask(quote['aspects']), text, i])
    return dict(n=graph['complaint_reviews'], base=graph.get('baseline'), rm=graph.get('recent_months'),
                bm=graph.get('baseline_months'), until=graph.get('data_until'), cl=clusters, nd=nd, q=quotes)


def flow_asset(report, graph, units, aspects):
    """Use exact unit/group and purchase provenance, never a made-up classifier."""
    norm = lambda text: ' '.join(str(text).split())
    by_review, by_voice = defaultdict(list), defaultdict(list)
    voices = {}
    for unit in units:
        rid = unit['review_id']
        voice = unit.get('voice') or 'review:' + rid
        voices[rid] = voice
        for code, sentiment in (unit.get('aspect_sentiments') or {}).items():
            if code not in aspects or sentiment != 'NEG':
                continue
            row = (norm(unit['unit']), aspects[code], unit.get('groups', {}).get(code, -1))
            by_review[rid].append(row)
            by_voice[voice].append(row)
    result = []
    for node in graph['nodes']:
        rid = node['id']
        rows = by_review[rid] + by_voice[voices.get(rid, 'review:' + rid)]
        result.append([[list(pair) for pair in sorted({(a, topic) for text, a, topic in rows
                        if text == norm(complaint)})] for complaint in node['complaint']])
    groups = {}
    for key, bucket in report['buckets'].items():
        code, label = key.rsplit('|', 1)
        if code not in aspects or label not in ('POS', 'NEG'):
            continue
        actual = [[g['topic'], g.get('voices', g.get('units', 0)), g.get('keywords', [])[:5],
                   g.get('representative', [])[:3]] for g in bucket.get('groups', [])
                  if g.get('topic', -1) != -1 and g.get('representative')]
        if actual:
            groups[f"{aspects[code]}{'P' if label == 'POS' else 'N'}"] = actual
    return dict(u=result, g=groups)


def _aspect_product(report, graph, index, api, info, catalogue):
    rows = {}
    for a in report['aspects']:
        code = a['aspect']
        if code not in index:
            continue
        pos = api.report_group(report, code, 'POS')
        neg = api.largest_group(report, code, 'NEG')
        rows[index[code]] = [a['labels'].get('POS', 0), a['labels'].get('NEG', 0),
                             pos['text'] if pos else None, neg['text'] if neg else None]
    metadata = product_metadata(report['product_id'], info.get('store_name') or report['product_name'],
                                info.get('category'), catalogue)
    return dict(v=report['voices'], r=report['reviews'], a=rows, **metadata)


def _model_product(summary, aidx, names, category):
    return dict(r=summary['complaint_rate'], rr=summary['complaint_recent'], re=summary['complaint_earlier'],
        up=int(bool(summary['complaints_rising'])), b=summary['baseline'], bm=summary['earlier_months'],
        rm=summary['recent_months'], op=summary['praise'] + summary['complaints_total'],
        m0=summary['months'][0] if summary['months'] else None, pm=summary['partial_month'],
        rv=summary['reviews_by_month'], pr=summary['praise_by_month'], cp=summary['complaints_by_month'],
        a=[[aidx[a['aspect']], a['pos'], a['neg'], a['complaint_recent'], a['complaint_earlier'],
            int(a['rising']), a['recent_opinions']] for a in summary['aspects'] if a['aspect'] in aidx],
        top=[[c['text'], names.get(c['aspect'], aidx.get(c.get('aspect_code'), -1)),
              c.get('reviews', c.get('voices')), int(bool(c.get('rising')))]
             for c in summary['top_complaints'][:5]], c=category)


def high_rating_index(flows, products, shard_of, analyzed, uploaded_ids):
    summary = dict(schema=1, analyzed=analyzed, uploaded_at_analysis=len(uploaded_ids), products={}, catalogue={})
    seen = set()
    for pid, flow in flows.items():
        entries = index_product(flow['high_rating_complaints'], uploaded_ids)
        if entries:
            category = products[pid]['c']
            if not isinstance(category, str) or category.strip() in ('', '-'):
                raise ValueError('Missing dashboard category for high-rating reviews.')
            ids = {entry[0] for entry in entries}
            if seen.intersection(ids):
                raise ValueError('A high-rating review ID is repeated across products.')
            seen.update(ids)
            summary['products'][pid] = entries
            summary['catalogue'][pid] = [products[pid]['full'], category, shard_of[pid]]
    return summary


def export_runtime(runtime, output, checkpoint_id):
    """Use upstream api.py summary/insights functions against an explicit current run."""
    import api
    import pandas as pd
    from bibi_reviews.results import current_results

    runtime, output = Path(runtime), Path(output)
    catalogue_path = Path(__file__).with_name('catalogue.json')
    if not catalogue_path.is_file():
        raise RuntimeError('Required catalogue.json is missing; restore the complete analysis worker package.')
    dashboard_catalogue = load(catalogue_path)
    results = current_results()
    catalog = api.catalogue()
    expected = set(load(runtime / 'input-index.json')['products'])
    if set(results) != expected:
        raise ValueError('Cannot export an incomplete product set')
    post_cache = load_suggestions(runtime.parent / 'hybrid' / CACHE_FILE)
    columns = ['review_id','product_id','rating','created_at','review_text_raw']
    if post_cache:
        columns.append('product_name')
    source = pd.read_parquet(runtime / '2_preprocessing/output/canonical_products/reviews_normal_canonical.parquet',
                             columns=columns)
    originals = source.groupby('product_id', sort=False)
    uploaded_ids = {str(row['review_id']) for row in load(runtime / 'uploads.json')}
    requests = runtime / 'reviewer-requests.json'
    approved_ids = {row['review_id'] for row in load(requests)} if post_cache and requests.exists() else set()
    if post_cache:
        from bibi_reviews.text_clean import clean_review
    if (set(originals.groups) != expected or source['review_id'].isna().any() or source['review_id'].duplicated().any()
            or int(source['review_id'].isin(uploaded_ids).sum()) != len(uploaded_ids)):
        raise ValueError('The merged review source differs from the model export scope.')
    # Bind explicitly, including the API's cached discovery function. No fallback to old results.
    api.latest_results = lambda: results
    schema = api.aspect_profile()['aspects']
    index = {a['code']: i for i, a in enumerate(schema)}
    names = {a['name']: i for i, a in enumerate(schema)}
    order = [pid for pid in catalog if pid in results]
    asp, model, maps, flows, keywords, subreasons = {}, {}, {}, {}, {}, {}
    for pid in order:
        folder = results[pid]
        report, graph, kw = (load(folder / name) for name in ('report.json', 'graph.json', 'keywords.json'))
        units = [json.loads(line) for line in (folder / 'units.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
        maps[pid] = map_asset(graph, index)
        flows[pid] = flow_asset(report, graph, units, index)
        product_source = originals.get_group(pid)
        if len(product_source) != report['reviews']:
            raise ValueError('High-rating source and product model have different review counts.')
        original_rows = product_source.to_dict('records')
        flows[pid]['high_rating_complaints'] = product_complaints(pid, original_rows, units, index)
        if pid in post_cache:
            proposals = product_queue(post_cache[pid], original_rows, units, uploaded_ids, approved_ids,
                                      checkpoint_id, clean_review)
            if proposals:
                flows[pid]['post_review'] = proposals
        asp[pid] = _aspect_product(report, graph, index, api, catalog[pid], dashboard_catalogue)
        _, subtype_counts, _ = summarize_quantity(units)
        if subtype_counts:
            subreasons[pid] = subtype_counts
        model[pid] = _model_product(api.summary(report), index, names, asp[pid]['c'])
        def side(words, sentiment):
            return [[w['label'], w['purchases'], w[sentiment],
                    [e['text'] for e in w.get('examples', {}).get(sentiment, [])[:3]]] for w in words[:40]]
        keywords[pid] = dict(n=side(kw.get('negative', []), 'neg'), p=side(kw.get('positive', []), 'pos'))
    shard_of, shards, shard, size = {}, defaultdict(dict), 0, 0
    for pid in order:
        n = max(len(json.dumps(payload[pid], ensure_ascii=False, separators=(',', ':')).encode())
                for payload in (maps, flows, keywords))
        if size and size + n > 1_500_000:
            shard, size = shard + 1, 0
        shard_of[pid] = shard
        size += n
        shards[shard][pid] = maps[pid]
    for number, payload in shards.items():
        dump(output / f'm/s{number:02d}.json', payload)
        dump(output / f'mk/s{number:02d}.json', {pid: keywords[pid] for pid in payload})
        dump(output / f'fl/s{number:02d}.json', {pid: flows[pid] for pid in payload})
    info_path = runtime / '8_dashboard/product-info.json'
    product_info = load(info_path) if info_path.exists() else {}
    home = {pid: [v['name'], v.get('price'), v['url'], int(bool(v.get('same_item')))]
            for pid, v in product_info.items() if pid in expected}
    dump(output / 'asp.json', dict(aspects=[[a['code'], PARENT_LABEL if a['code']=='quantity' else a['name'],
        api.STAFF_DEFINITIONS.get(a['code'], '')] for a in schema], p=asp, order=order, shard=shard_of, home=home,
        quantity_subtypes=subtype_snapshot(subreasons, len(order), len(expected))))
    insights = api.insights()
    post_index = [dict(product_id=pid, review_id=rid, shard=shard_of[pid], text_hash=suggestion['text_hash'])
                  for pid, flow in flows.items() for rid, suggestion in flow.get('post_review', {}).items()]
    ops = {}
    if post_index:
        # Canonical data is in chronological order inside each product; sort all products together.
        dates = source.set_index('review_id')['created_at']
        post_index.sort(key=lambda item: (dates[item['review_id']],item['review_id']), reverse=True)
        ops['operations'] = dict(schema=1, files=[], weeks=[], post_review=dict(schema=1,items=post_index))
    from pipeline import SOURCE_COMMIT
    dump(output / 'mdl.json', dict(until=insights['data_until'], recent=insights['recent_months'],
        minOp=api.MIN_RANKED_OPINIONS,
        rising=[[p['product_id'], p['complaint_recent'], p['complaint_earlier'], p['baseline']]
                for p in insights['rising_products']],
        highest=[[p['product_id'], p['complaint_rate']] for p in insights['highest']],
        groups=[[g['product_id'], g['group'], g['label'], index.get(g['aspect'], -1), g['reviews'],
                 g['recent_per_month'], g['earlier_per_month']] for g in insights['rising_groups'][:40]],
        aspects=[[index[a['aspect']], [[p['product_id'], p['complaint_recent'], p['complaint_earlier']]
                 for p in a['products']]] for a in insights['rising_aspects'] if a['aspect'] in index],
        p=model, checkpoint_id=checkpoint_id, source_commit=SOURCE_COMMIT,
        high_rating_complaints=high_rating_index(flows, asp, shard_of, len(source), uploaded_ids),
        provenance=load(runtime / 'provenance.json'), **ops))


def validate_snapshot(folder, expected):
    """No subset or mismatched shard set is publishable, even after a child exit 0."""
    folder = Path(folder)
    asp, model = load(folder / 'asp.json'), load(folder / 'mdl.json')
    if set(asp['p']) != expected or set(model['p']) != expected or set(asp['shard']) != expected:
        raise ValueError('Incomplete model/aspect snapshot')
    high = model.get('high_rating_complaints')
    post = model.get('operations', {}).get('post_review', {'schema':1,'items':[]})
    if post['schema'] != 1 or not isinstance(post['items'], list):
        raise ValueError('Invalid Claude post-review index')
    proposals = {item['review_id']:item for item in post['items']}
    if len(proposals) != len(post['items']):
        raise ValueError('Repeated Claude post-review suggestion')
    if high is not None and (high.get('schema') != 1 or set(high['products']) - expected
                             or set(high['catalogue']) != set(high['products'])):
        raise ValueError('Incomplete high-rating complaint index')
    found = {'m': set(), 'mk': set(), 'fl': set()}
    for kind in found:
        for path in (folder / kind).glob('s*.json'):
            payload = load(path)
            for pid in payload:
                if pid in found[kind] or path.name != f"s{asp['shard'][pid]:02d}.json":
                    raise ValueError(f'Invalid or duplicate {kind} shard for {pid}')
                found[kind].add(pid)
            if kind == 'fl':
                mapped = load(folder / 'm' / path.name)
                for pid, flow in payload.items():
                    for rid, suggestion in flow.get('post_review', {}).items():
                        ref = dict(product_id=pid, review_id=rid, shard=asp['shard'][pid],
                                   text_hash=suggestion['text_hash'])
                        if proposals.pop(rid, None) != ref:
                            raise ValueError('Claude post-review suggestion does not match its index')
                    if len(flow['u']) != len(mapped[pid]['nd']):
                        raise ValueError(f'Flow/map node mismatch for {pid}')
                    if high is not None:
                        entries = high['products'].get(pid, [])
                        uploaded = {row[0] for row in entries if row[5]}
                        rows = flow.get('high_rating_complaints')
                        if (not isinstance(rows, list) or index_product(rows, uploaded) != entries
                                or any(row['pid'] != pid or row['rating'] not in (4, 5)
                                       or not isinstance(row['text'], str) or not row['text'].strip() for row in rows)):
                            raise ValueError('Incomplete high-rating review originals or reasons')
                        if entries and high['catalogue'][pid] != [asp['p'][pid]['full'],asp['p'][pid]['c'],asp['shard'][pid]]:
                            raise ValueError('Invalid high-rating product metadata')
        if found[kind] != expected:
            raise ValueError(f'Incomplete {kind} snapshot')
    if proposals:
        raise ValueError('Missing Claude post-review suggestion')
    return True
