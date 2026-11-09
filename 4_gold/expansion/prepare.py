"""Select real review units and validate independently AI-reviewed supplements."""
import hashlib
import json
from pathlib import Path
import random
import re
from collections import Counter

from bibi_reviews.aspect_schema import aspect_profile
from bibi_reviews.joint_data import normalize_aspect_rows

HERE = Path(__file__).resolve().parent
SEED = 20261104


def protected_purchases(links, review_ids):
    return {r['purchase_id'] for r in links if r['review_id'] in review_ids}


def training_row(candidate, draft, checked, draft_agent, review_agent):
    labels = [a['code'] for a in aspect_profile()['aspects']]
    if draft_agent == review_agent or candidate['id'] != draft['id'] or candidate['id'] != checked['id']:
        raise ValueError('Matching IDs and distinct draft/review agents required')
    states, unknown = checked['s'], set(checked.get('u', []))
    if not unknown <= set(labels) or unknown & set(states):
        raise ValueError('Unknown attributes must be valid and cannot also be labelled')
    row = {**candidate, 'aspects': list(states), 'known_aspects': [a for a in labels if a not in unknown],
           'aspect_sentiments': states, 'aspect_source': 'project_gold', 'aspect_confirmed': True,
           'label_source': 'ai_draft+independent_ai_review', 'human_verified': False,
           'schema_id': aspect_profile()['id'],
           'ai_review': {'draft_agent': draft_agent, 'review_agent': review_agent,
                         'draft': draft, 'final': checked,
                         'changed': draft['s'] != checked['s'] or set(draft.get('u', [])) != unknown}}
    normalize_aspect_rows([row], labels)
    return row


def select_candidates():
    import pandas as pd
    from kiwipiepy import Kiwi
    from bibi_reviews import paths
    from bibi_reviews.units import units

    out = HERE / '2026-11-04'
    if out.exists():
        raise FileExistsError(out)
    reviews = pd.read_parquet(paths.CANONICAL_REVIEWS,
                              columns=['review_id', 'product_id', 'product_name', 'created_at', 'review_text_raw'])
    links = pd.read_parquet(paths.ANALYSIS_TEXT)
    data = reviews.merge(links, on=['review_id', 'product_id'], validate='one_to_one')
    sheet = json.loads((paths.GOLD_DIR / 'test-sheet/sheet.json').read_text(encoding='utf-8'))['items']
    gold = json.loads(paths.GOLD.read_text(encoding='utf-8'))['reviews']
    protected_ids = {str(r['review_id']) for r in gold} | {r['review_id'] for r in sheet}
    # Legacy labels are not in the 13-aspect schema; avoid counting their reviews as newly labelled data.
    legacy = Path.home() / '.graphify/repos/nneans/BiBi/4_정답데이터/추가정답'
    for name in ['candidates.json', 'candidates-2.json']:
        if (legacy / name).exists():
            protected_ids.update(str(r['meta']['review_id']) for r in json.loads((legacy / name).read_text(encoding='utf-8'))['items'])
    blocked = protected_purchases(links.to_dict('records'), protected_ids)
    norm = lambda text: re.sub(r'\s+', ' ', text).strip()
    old_rows = [json.loads(s) for s in (paths.CLASSIFIER / 'data/gold-units.jsonl').read_text(encoding='utf-8').splitlines() if s]
    seen_text = {norm(r['unit']) for r in sheet + old_rows}
    data = data[~data.purchase_id.isin(blocked) & data.analysis_text.str.len().between(4, 700)].copy()
    data = data.sort_values('review_id', kind='stable').reset_index(drop=True)
    strata = [
        ('cooking_result', 300, r'에어.?프라이|에프|후라이|프라이|튀기|조리|전자.?레인지'),
        ('description_match', 250, r'설명|상세|사진|안내|표기|광고|적혀|기재|조리법|원산지'),
        ('ingredient_composition', 200, r'치즈|튀김옷|밀가루|성분|원료|함량|함유|비율'),
        ('cooking_convenience', 250, r'번거|귀찮|간편|간단|편하|손질|소분|해동|떼어|붙어'),
        ('quality', 200, r'녹|터지|터져|부서|이물|불량|검은|깨져|해동'),
        ('freshness', 150, r'신선|싱싱|상했|상한|썩|변질|유통.?기한|소비.?기한'),
        ('texture', 200, r'늘어|바삭|눅눅|쫄깃|질기|질겨|퍽퍽|물컹|딱딱'),
        ('packaging', 150, r'포장|지퍼|봉지|아이스.?팩|드라이.?아이스|보냉|누수'),
        ('delivery', 100, r'배송|택배|도착|지연|늦게|빨리'),
        ('price', 100, r'가격|가성비|비싸|비싼|저렴|할인|원에'),
        ('quantity', 100, r'크기|작아|작네|작고|양이|양은|크네|사이즈'),
        ('context_traps', 250, r'마트|다른.?곳|다른.?데|밖에서|식당|예전|비교|그냥.?그래|보통|받았|샀어요'),
        ('random', 750, None),
    ]
    rng, kiwi = random.Random(SEED), Kiwi()
    selected, used_purchases, product_counts, counts = [], set(), Counter(), Counter()
    for bucket, quota, pattern in strata:
        pool = data if pattern is None else data[data.analysis_text.str.contains(pattern, regex=True)]
        indices = list(pool.index)
        rng.shuffle(indices)
        for index in indices:
            r = data.loc[index]
            if r.purchase_id in used_purchases or product_counts[r.product_id] >= 60:
                continue
            spans = [(s, e) for s, e in units(kiwi, r.analysis_text, True)
                     if 2 <= e - s <= 200 and norm(r.analysis_text[s:e]) not in seen_text
                     and re.search(r'[가-힣A-Za-z]', r.analysis_text[s:e])
                     and (pattern is None or re.search(pattern, r.analysis_text[s:e]))]
            if not spans:
                continue
            start, end = rng.choice(spans)
            unit = r.analysis_text[start:end]
            identity = json.dumps([r.product_id, r.review_id, r.analysis_text, start, end], ensure_ascii=False)
            selected.append({'id': len(selected) + 1, 'product_id': r.product_id, 'product_name': r.product_name,
                'review_id': r.review_id, 'purchase_id': r.purchase_id, 'unit': unit,
                'review_text': r.review_text_raw, 'analysis_text': r.analysis_text, 'start': start, 'end': end,
                'offset_basis': 'analysis_text', 'unit_id': hashlib.sha256(identity.encode()).hexdigest(),
                'sampling_stratum': bucket})
            used_purchases.add(r.purchase_id)
            product_counts[r.product_id] += 1
            seen_text.add(norm(unit))
            counts[bucket] += 1
            if counts[bucket] == quota:
                break
        if counts[bucket] != quota:
            raise ValueError(f'Insufficient eligible examples for {bucket}: {counts[bucket]}/{quota}')
        print(f'{bucket}: {counts[bucket]}', flush=True)
    assert len(selected) == 3000 and not (used_purchases & blocked)
    out.mkdir()
    write_jsonl(out / 'candidates.jsonl', selected)
    for batch in range(3):
        rows = selected[batch * 1000:(batch + 1) * 1000]
        write_jsonl(out / f'input-{batch + 1}.jsonl', [
            {'id': r['id'], 'product': r['product_name'], 'unit': r['unit'], 'review': r['analysis_text']} for r in rows])
    audit = {'seed': SEED, 'candidates': len(selected), 'products': len(product_counts),
             'strata': dict(counts), 'protected_purchases': len(blocked), 'protected_review_ids': len(protected_ids),
             'test_purchase_overlap': 0, 'unit_text_duplicates': 0,
             'selection_is_not_a_label': True, 'legacy_800_relabelled': False}
    (out / 'sampling-audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(audit, ensure_ascii=False))


def write_jsonl(path, rows):
    path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')


def index_labels(rows, expected):
    indexed = {row['id']: row for row in rows}
    if len(indexed) != len(rows) or set(indexed) != set(expected):
        raise ValueError('Every expected annotation ID must appear exactly once, with no extras')
    return indexed


def text_overlap(training, heldout):
    norm = lambda text: re.sub(r'\s+', ' ', text).strip()
    a, b = [norm(r['unit']) for r in training], [norm(r['unit']) for r in heldout]
    shared = set(a) & set(b)
    return {'distinct_texts': len(shared), 'training_rows': sum(x in shared for x in a),
            'test_rows': sum(x in shared for x in b)}


def merge_reviews():
    import pandas as pd
    from bibi_reviews import paths
    from bibi_reviews.joint_data import supervision_counts

    folder = HERE / '2026-11-04'
    supplement = folder / 'supplement-reviewed.jsonl'
    combined = paths.CLASSIFIER / 'data/gold-units-expanded-20261104.jsonl'
    audit_path = combined.with_suffix('.audit.json')
    if any(p.exists() for p in [supplement, combined, audit_path]):
        raise FileExistsError('Expansion outputs already exist; preserve the versioned files')
    read = lambda p: [json.loads(s) for s in p.read_text(encoding='utf-8').splitlines() if s.strip()]
    candidates = read(folder / 'candidates.jsonl')
    if len(candidates) != 3000 or len({r['id'] for r in candidates}) != 3000:
        raise ValueError('Expected exactly 3000 unique candidate IDs')
    links = pd.read_parquet(paths.ANALYSIS_TEXT)
    canonical = pd.read_parquet(paths.CANONICAL_REVIEWS, columns=['review_id', 'product_id', 'review_text_raw'])
    source = links.merge(canonical, on=['review_id', 'product_id'], validate='one_to_one').set_index('review_id').to_dict('index')
    sheet = json.loads((paths.GOLD_DIR / 'test-sheet/sheet.json').read_text(encoding='utf-8'))['items']
    heldout = protected_purchases(links.to_dict('records'), {r['review_id'] for r in sheet})
    norm = lambda text: re.sub(r'\s+', ' ', text).strip()
    protected_texts = {norm(r['unit']) for r in sheet}
    if len({norm(r['unit']) for r in candidates}) != len(candidates):
        raise ValueError('Duplicate candidate unit texts')
    for row in candidates:
        src = source[row['review_id']]
        if (row['purchase_id'] in heldout or norm(row['unit']) in protected_texts
                or src['purchase_id'] != row['purchase_id'] or src['product_id'] != row['product_id']
                or src['analysis_text'] != row['analysis_text'] or src['review_text_raw'] != row['review_text']
                or not 0 <= row['start'] < row['end'] <= len(row['analysis_text'])
                or row['analysis_text'][row['start']:row['end']] != row['unit']):
            raise ValueError('Held-out overlap or source provenance mismatch')
    final, source_files, unresolved = [], [], []
    labels = [a['code'] for a in aspect_profile()['aspects']]
    for batch in range(1, 4):
        group = candidates[(batch - 1) * 1000:batch * 1000]
        expected = {r['id'] for r in group}
        draft_path, checked_path = folder / f'draft-{batch}.jsonl', folder / f'review-{batch}.jsonl'
        drafts, checked = index_labels(read(draft_path), expected), index_labels(read(checked_path), expected)
        for row in group:
            judgement = checked[row['id']]
            if set(judgement.get('u', [])) == set(labels) and not judgement['s']:
                unresolved.append(row['id'])
                continue
            final.append(training_row(row, drafts[row['id']], judgement, f'label_draft_{batch}', f'label_review_{batch}'))
        source_files += [draft_path, checked_path]
    base_path = paths.CLASSIFIER / 'data/gold-units.jsonl'
    base = read(base_path)
    if {r['unit_id'] for r in base} & {r['unit_id'] for r in final}:
        raise ValueError('Supplement duplicates base training data')
    # Recover purchase IDs for grouped validation without changing any original labels or source file.
    base = [{**r, 'product_id': source[r['review_id']]['product_id'],
             'purchase_id': source[r['review_id']]['purchase_id']} for r in base]
    if {r['purchase_id'] for r in base + final} & heldout:
        raise ValueError('Expanded training set overlaps protected test purchases')
    rows = base + final
    normalized = normalize_aspect_rows(rows, labels)
    audit = {'base_units': len(base), 'additional_reviewed_units': len(final), 'combined_units': len(rows),
        'candidates_reviewed': len(candidates), 'unresolved_excluded_ids': unresolved,
        'additional_products': len({r['product_id'] for r in final}),
        'ai_reviewer_changes': sum(r['ai_review']['changed'] for r in final),
        'additional_human_verified': 0, 'label_source': 'ai_draft+independent_ai_review',
        'draft_model': 'gpt-6.1-sol', 'review_model': 'gpt-6-astra',
        'heldout_purchase_overlap': 0,
        'heldout_unit_text_overlap': {'base': text_overlap(base, sheet),
                                     'supplement': text_overlap(final, sheet),
                                     'combined': text_overlap(rows, sheet)},
        'supervision': supervision_counts(normalized, len(labels)),
        'additional_supervision': supervision_counts(normalize_aspect_rows(final, labels), len(labels)),
        'schema': aspect_profile(),
        'input_sha256': {str(p.relative_to(paths.ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in [base_path, folder / 'candidates.jsonl', HERE / 'ANNOTATION.md',
                                   folder / 'annotation-protocol.json', *source_files]},
        'limitations': ['AI-reviewed labels are not human gold and their errors may be correlated.',
                        'Targeted sampling does not estimate production class frequencies.',
                        'The preserved base530 contains common unit texts also present in the test sheet; inherited overlap is disclosed separately.',
                        'No training or independent accuracy evaluation was run in this label-expansion task.']}
    write_jsonl(supplement, final)
    write_jsonl(combined, rows)
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: audit[k] for k in ['base_units', 'additional_reviewed_units', 'combined_units',
                                          'additional_products', 'ai_reviewer_changes']}, ensure_ascii=False))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['select', 'merge'], nargs='?', default='select')
    args = parser.parse_args()
    select_candidates() if args.command == 'select' else merge_reviews()
