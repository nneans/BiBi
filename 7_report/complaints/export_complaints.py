"""Recount saved predictions, preserving their model, group assignments and source reviews."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
from html import escape
import json
from pathlib import Path

import pandas as pd

from bibi_reviews import paths
from bibi_reviews.aspect_schema import aspect_profile
from bibi_reviews.complaint_stats import period_context, complaint_counts
from bibi_reviews.joint_inference import iter_opinions


def export(results, reviews_path, links_path, output):
    if output.exists():
        raise FileExistsError(f'Use a new output directory: {output}')
    reports = sorted(results.glob('*/report.json'))
    if not reports:
        raise ValueError('No saved product reports found')
    reviews = pd.read_parquet(reviews_path)
    links = pd.read_parquet(links_path)
    if not reviews.review_id.is_unique or not links.review_id.is_unique:
        raise ValueError('Duplicate review IDs in source provenance')
    source_review_count = len(reviews)
    reviews = reviews.merge(links[['review_id', 'product_id', 'purchase_id', 'analysis_text']],
                            on=['review_id', 'product_id'], validate='one_to_one')
    if len(reviews) != source_review_count or len(reviews) != len(links) or reviews.purchase_id.isna().any():
        raise ValueError('Incomplete review-link provenance')
    reviews['created_at'] = reviews.created_at.astype(str)
    reviews['month'] = reviews.created_at.str[:7]
    review_of = reviews.set_index('review_id').to_dict('index')
    names = {a['code']: a['name'] for a in aspect_profile()['aspects']}
    names['(미배정)'] = '속성 없음'
    tables = {name: [] for name in ['aspects', 'monthly', 'evidence', 'followup_transitions', 'coverage']}
    analysed, provenance, checkpoints = set(), [], set()
    for report_path in reports:
        report = json.loads(report_path.read_text(encoding='utf-8'))
        product = report['product_id']
        if product in analysed:
            raise ValueError('Duplicate product reports; select one model result directory')
        subset = reviews[reviews.product_id == product]
        unit_path = report_path.with_name('units.jsonl')
        rows = [json.loads(line) for line in unit_path.read_text(encoding='utf-8').splitlines() if line.strip()]
        checkpoint = report['joint_model']['checkpoint_id']
        if len(subset) != report['reviews'] or len(rows) != report['units'] or len({r['unit_id'] for r in rows}) != len(rows):
            raise ValueError('Saved prediction coverage does not match source provenance')
        for row in rows:
            source = review_of.get(row['review_id'], {})
            text = source.get('analysis_text', '')
            if (source.get('product_id') != product or row['product_id'] != product
                    or source.get('purchase_id') != row['voice'] or source.get('month') != row['month']
                    or row.get('analysis_text') != text
                    or (row.get('review_text') is not None and row['review_text'] != source['review_text_raw'])
                    or row['checkpoint_id'] != checkpoint or row['offset_basis'] != 'analysis_text'
                    or not 0 <= row['start'] < row['end'] <= len(text)
                    or text[row['start']:row['end']] != row['unit']):
                raise ValueError(f'Prediction/source provenance mismatch: {row["review_id"]}')
        checkpoints.add(checkpoint)
        analysed.add(product)
        context = period_context(subset.to_dict('records'))
        total = subset.purchase_id.nunique()
        product_name = subset.product_name.iloc[0]
        base = {'product_id': product, 'product_name': product_name, 'purchases': total,
                'recent_months': ','.join(context['recent_months']),
                'recent_denominator': len(context['recent_voices']), 'earlier_denominator': len(context['earlier_voices']),
                'overlapping_period_purchases': len(context['recent_voices'] & context['earlier_voices']),
                'observation_end': subset.created_at.max(), 'model_status': report['joint_model']['status']}
        by_aspect = defaultdict(list)
        by_review = defaultdict(lambda: defaultdict(set))
        for row in rows:
            for aspect, sentiment in iter_opinions(row):
                by_aspect[aspect].append({**row, 'label': sentiment})
                by_review[row['review_id']][aspect].add(sentiment)
                if sentiment == 'NEG':
                    source = review_of[row['review_id']]
                    tables['evidence'].append({**base, 'aspect': aspect, 'aspect_name': names[aspect],
                        'review_id': row['review_id'], 'purchase_id': row['voice'], 'unit_id': row['unit_id'],
                        'rating': source['rating'], 'review_type': source['review_type'], 'month': row['month'],
                        'unit': row['unit'], 'review': source['review_text_raw'],
                        'topic': row['groups'].get(aspect), 'group_status': row['group_status'].get(aspect),
                        'source_units': str(unit_path), 'verification': 'model_prediction_not_human_verified'})
        for aspect, name in names.items():
            if aspect == '(미배정)':
                continue
            selected = by_aspect[aspect]
            negative = [r for r in selected if r['label'] == 'NEG']
            positive = {r['voice'] for r in selected if r['label'] == 'POS'}
            neg_voices = {r['voice'] for r in negative}
            counts = complaint_counts(negative, context)
            high = subset[subset.rating >= 4]
            high_ids = set(high.review_id)
            high_neg = {r['voice'] for r in negative if r['review_id'] in high_ids}
            tables['aspects'].append({**base, 'aspect': aspect, 'aspect_name': name,
                'mentioned_voices': len({r['voice'] for r in selected}), 'negative_voices': len(neg_voices),
                'positive_voices': len(positive), 'mixed_voices': len(positive & neg_voices),
                'negative_per_100_purchases': 100 * len(neg_voices) / total,
                'high_rating_negative_voices': len(high_neg), 'high_rating_denominator': high.purchase_id.nunique(),
                'high_rating_negative_per_100': 100 * len(high_neg) / high.purchase_id.nunique() if len(high) else None,
                'units': len(selected), 'negative_units': len(negative), **counts})
            for month, voices in context['voices_by_month'].items():
                n = len({r['voice'] for r in negative if r['month'] == month})
                tables['monthly'].append({'product_id': product, 'aspect': aspect, 'month': month,
                    'denominator': len(voices), 'negative_voices': n,
                    'negative_per_100_purchases': 100 * n / len(voices) if voices else None})
        for followup in subset[subset.review_type == '한달사용'].to_dict('records'):
            original = review_of.get(followup['related_review_id'])
            if not original or original['product_id'] != product:
                continue
            a, b = by_review[followup['related_review_id']], by_review[followup['review_id']]
            for aspect in sorted(set(a) | set(b)):
                tables['followup_transitions'].append({'product_id': product, 'aspect': aspect,
                    'original_review_id': followup['related_review_id'], 'followup_review_id': followup['review_id'],
                    'original_sentiments': '|'.join(sorted(a.get(aspect, ()))) or 'NOT_OBSERVED',
                    'followup_sentiments': '|'.join(sorted(b.get(aspect, ()))) or 'NOT_OBSERVED',
                    'original_rating': original['rating'], 'followup_rating': followup['rating']})
        provenance.append({'report': str(report_path), 'report_version': report['report_version'],
                           'checkpoint_id': checkpoint, 'units': len(rows),
                           'unassigned_units': sum(not r['aspect_sentiments'] for r in rows),
                           'units_sha256': sha(unit_path), 'report_sha256': sha(report_path)})
    if len(checkpoints) != 1:
        raise ValueError('Select results from one model checkpoint')
    for product, subset in reviews.groupby('product_id', sort=True):
        tables['coverage'].append({'product_id': product, 'product_name': subset.product_name.iloc[0],
            'reviews': len(subset), 'purchases': subset.purchase_id.nunique(),
            'prediction_status': 'available' if product in analysed else 'missing'})
    summary = {'format_version': 1, 'count_basis': 'purchases_with_review_in_each_period',
        'generated_at': datetime.now().astimezone().isoformat(), 'analysed_products': len(analysed),
        'source_products': reviews.product_id.nunique(), 'source_reviews': len(reviews),
        'prediction_reviews': int(reviews.product_id.isin(analysed).sum()), 'sources': provenance,
        'reviews_sha256': sha(reviews_path), 'links_sha256': sha(links_path),
        'exporter_sha256': sha(Path(__file__)), 'human_test': human_progress(),
        'limitations': ['Model predictions and topics are not human-verified; scores are uncalibrated.',
            'Recent window is the last three calendar months ending at each product observation end; last month may be partial.',
            'Cross-period purchase overlap prevents independent significance testing. Changes remain descriptive.',
            'Purchase IDs are derived review groups, including exact-text copy merging; they are not verified orders.',
            'Missing predictions are not zero complaints; absent follow-up mention is not a sentiment judgment.',
            'CSV formula-like text is prefixed with an apostrophe for safe spreadsheet opening.']}
    output.mkdir(parents=True)
    frames = {}
    empty_columns = {
        'evidence': ['product_id', 'product_name', 'aspect', 'aspect_name', 'review_id', 'purchase_id',
                     'unit_id', 'rating', 'review_type', 'month', 'unit', 'review', 'topic', 'group_status',
                     'source_units', 'verification'],
        'followup_transitions': ['product_id', 'aspect', 'original_review_id', 'followup_review_id',
                                'original_sentiments', 'followup_sentiments', 'original_rating', 'followup_rating']}
    for name, records in tables.items():
        frame = pd.DataFrame(records) if records else pd.DataFrame(columns=empty_columns[name])
        frames[name] = frame
        # Reviews are untrusted spreadsheet text; the original remains in units.jsonl.
        safe = frame.map(lambda v: "'" + v if isinstance(v, str) and v.startswith(('=', '+', '-', '@', '\t', '\r')) else v)
        safe.to_csv(output / f'{name}.csv', index=False, encoding='utf-8-sig')
    (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    write_html(output, frames, summary)
    return summary


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def human_progress():
    sheet = json.loads((paths.GOLD_DIR / 'test-sheet/sheet.json').read_text(encoding='utf-8'))
    answers = [json.loads(s) for s in (paths.GOLD_DIR / 'test-sheet/answers.jsonl').read_text(encoding='utf-8').splitlines() if s.strip()]
    latest = {a['id']: a for a in answers}
    return {'saved_rows': len(answers), 'distinct_answered': len(latest), 'total': len(sheet['items']),
            'remaining': len(sheet['items']) - len(latest),
            'sentiments': dict(Counter(a['sentiment'] for a in latest.values()))}


def write_html(output, frames, summary):
    table = frames['aspects'].sort_values(['product_id', 'negative_per_100_purchases'], ascending=[True, False])
    table = table[['product_name', 'aspect_name', 'purchases', 'negative_voices', 'negative_per_100_purchases',
                   'earlier_voices', 'earlier_denominator', 'recent_voices', 'recent_denominator', 'change_pp',
                   'high_rating_negative_voices', 'test_status']].rename(columns={
        'product_name': '상품', 'aspect_name': '속성', 'purchases': '전체 구매 묶음', 'negative_voices': '부정 구매 묶음',
        'negative_per_100_purchases': '전체 대비 부정 %', 'earlier_voices': '이전 부정', 'earlier_denominator': '이전 분모',
        'recent_voices': '최근 부정', 'recent_denominator': '최근 분모', 'change_pp': '증감 %p',
        'high_rating_negative_voices': '4~5점 내 부정', 'test_status': '검정 상태'})
    evidence = frames['evidence']
    if not evidence.empty:
        evidence = evidence.sort_values('unit_id').groupby(['product_id', 'aspect'], sort=False).head(3)
        evidence = evidence[['aspect_name', 'rating', 'month', 'unit', 'review_id', 'verification']]
    links = ' · '.join(f'<a href="{name}.csv">{escape(name)}</a>' for name in frames)
    page = f'''<!doctype html><html lang="ko"><meta charset="utf-8"><title>BiBi 불만 현황</title>
<style>body{{font:15px/1.6 system-ui;margin:32px;color:#172936}}table{{border-collapse:collapse;font-size:13px}}
td,th{{padding:8px;border:1px solid #d5dfe6;text-align:left}}th{{background:#eaf2f6}}.scroll{{overflow:auto}}
.note{{padding:16px;background:#fff4dc}}a{{color:#176084}}h1{{margin-bottom:8px}}</style>
<h1>상품·속성별 불만 현황</h1><p>텍스트 분석 {summary['analysed_products']} / {summary['source_products']}개 상품.
예측이 없는 상품은 불만 0건으로 해석하지 않습니다.</p>
<p class="note">자동 분류 결과이며 원문 검수가 필요합니다. 분모는 해당 기간에 리뷰를 남긴 구매 묶음입니다.
최근은 상품의 마지막 관측 월까지 3개 달력 월이며 마지막 월은 부분 기간일 수 있습니다.
같은 구매가 이전·최근에 모두 있으면 독립 검정을 보류합니다. 아래 증감은 원인을 입증하지 않습니다.
0건도 모델의 미검출이며 불만 없음의 증거가 아닙니다. 속성별 학습 정답 수와 사람 기준 평가 결과를 함께 확인해야 합니다.</p>
<p>{links} · <a href="summary.json">집계 기준·출처·검수 진척</a></p>
<div class="scroll">{table.to_html(index=False, float_format=lambda x: f'{x:.2f}', na_rep='—', escape=True)}</div>
<h2>검수할 원문 예시</h2><p>속성별 문장 ID 순으로 최대 3개. 전체 부정 예측과 원 리뷰는 evidence.csv에 있습니다.</p>
<div class="scroll">{evidence.to_html(index=False, escape=True)}</div></html>'''
    (output / 'index.html').write_text(page, encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', type=Path, required=True, help='One model checkpoint result directory')
    parser.add_argument('--output', type=Path, required=True, help='New output directory; never overwritten')
    args = parser.parse_args()
    summary = export(args.results, paths.CANONICAL_REVIEWS, paths.ANALYSIS_TEXT, args.output)
    print(json.dumps({'analysed_products': summary['analysed_products'], 'output': str(args.output)}, ensure_ascii=False))
