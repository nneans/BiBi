import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest


@pytest.fixture(scope='module')
def exporter():
    path = Path(__file__).resolve().parents[1] / '7_report/complaints/export_complaints.py'
    spec = importlib.util.spec_from_file_location('complaint_export', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def source(tmp_path):
    reviews = [
        {'review_id': 'r1', 'product_id': 'p', 'product_name': '상품<script>', 'rating': 5,
         'created_at': '2026-05-01', 'related_review_id': '', 'review_type': '일반', 'review_text_raw': '좋아요'},
        {'review_id': 'r2', 'product_id': 'p', 'product_name': '상품<script>', 'rating': 5,
         'created_at': '2026-08-01', 'related_review_id': 'r1', 'review_type': '한달사용', 'review_text_raw': '비싸요'},
        {'review_id': 'r3', 'product_id': 'p', 'product_name': '상품<script>', 'rating': 2,
         'created_at': '2026-08-02', 'related_review_id': '', 'review_type': '일반', 'review_text_raw': '비싸요'},
        {'review_id': 'r4', 'product_id': 'q', 'product_name': '미분석', 'rating': 5,
         'created_at': '2026-08-01', 'related_review_id': '', 'review_type': '일반', 'review_text_raw': '좋아요'},
    ]
    links = [{'review_id': r['review_id'], 'product_id': r['product_id'],
              'analysis_text': r['review_text_raw'], 'purchase_id': 'a' if r['review_id'] in ['r1', 'r2'] else r['review_id']}
             for r in reviews]
    pd.DataFrame(reviews).to_parquet(tmp_path / 'reviews.parquet')
    pd.DataFrame(links).to_parquet(tmp_path / 'links.parquet')
    results = tmp_path / 'results/p'
    results.mkdir(parents=True)
    rows = [{'review_id': r['review_id'], 'product_id': 'p', 'voice': link['purchase_id'],
             'month': r['created_at'][:7], 'unit_id': r['review_id'], 'unit': r['review_text_raw'],
             'start': 0, 'end': len(r['review_text_raw']), 'offset_basis': 'analysis_text',
             'analysis_text': r['review_text_raw'], 'review_text': r['review_text_raw'],
             'checkpoint_id': 'model', 'aspects': ['price'],
             'aspect_sentiments': {'price': 'POS' if r['review_id'] == 'r1' else 'NEG'},
             'groups': {'price': -1}, 'group_status': {'price': 'insufficient_data'}}
            for r, link in zip(reviews[:3], links[:3])]
    (results / 'units.jsonl').write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows), encoding='utf-8')
    (results / 'report.json').write_text(json.dumps({'product_id': 'p', 'reviews': 3, 'units': 3,
        'joint_model': {'checkpoint_id': 'model', 'status': 'unvalidated'}, 'report_version': 3}), encoding='utf-8')
    return tmp_path


def test_export_uses_period_denominators_preserves_evidence_and_exposes_missing_coverage(exporter, source):
    output = source / 'out'
    exporter.export(source / 'results', source / 'reviews.parquet', source / 'links.parquet', output)
    aspects = pd.read_csv(output / 'aspects.csv')
    price = aspects[aspects.aspect == 'price'].iloc[0]
    assert price.negative_voices == 2
    assert price.negative_per_100_purchases == 100
    assert price.recent_denominator == 2 and price.earlier_denominator == 1
    assert price.recent_voices == 2 and price.earlier_voices == 0
    assert price.change_pp == 100
    assert price.mixed_voices == 1
    assert price.test_status == 'overlapping_purchases'
    coverage = pd.read_csv(output / 'coverage.csv')
    assert coverage.loc[coverage.product_id == 'q', 'prediction_status'].item() == 'missing'
    evidence = pd.read_csv(output / 'evidence.csv')
    assert set(evidence.review_id) == {'r2', 'r3'}
    assert set(evidence[evidence.rating >= 4].review_id) == {'r2'}
    transitions = pd.read_csv(output / 'followup_transitions.csv')
    price = transitions[transitions.aspect == 'price'].iloc[0]
    assert price.original_sentiments == 'POS' and price.followup_sentiments == 'NEG'
    assert price.original_review_id == 'r1' and price.followup_review_id == 'r2'
    page = (output / 'index.html').read_text(encoding='utf-8')
    assert '상품&lt;script&gt;' in page
    assert '조리 편의는 부정 학습 정답이 0개' not in page
    with pytest.raises(FileExistsError):
        exporter.export(source / 'results', source / 'reviews.parquet', source / 'links.parquet', output)


def test_export_rejects_stale_prediction_links_without_creating_output(exporter, source):
    links = pd.read_parquet(source / 'links.parquet')
    links.loc[links.review_id == 'r2', 'purchase_id'] = 'changed'
    links.to_parquet(source / 'links.parquet')
    with pytest.raises(ValueError, match='provenance'):
        exporter.export(source / 'results', source / 'reviews.parquet', source / 'links.parquet', source / 'out')
    assert not (source / 'out').exists()


def test_empty_complaints_and_followups_still_export_readable_tables(exporter, source):
    units = source / 'results/p/units.jsonl'
    rows = [json.loads(s) for s in units.read_text(encoding='utf-8').splitlines()]
    for row in rows:
        row['aspect_sentiments'] = {'price': 'POS'}
    units.write_text('\n'.join(json.dumps(r) for r in rows), encoding='utf-8')
    reviews = pd.read_parquet(source / 'reviews.parquet')
    reviews['review_type'] = '일반'
    reviews['related_review_id'] = ''
    reviews.to_parquet(source / 'reviews.parquet')
    exporter.export(source / 'results', source / 'reviews.parquet', source / 'links.parquet', source / 'out')
    assert pd.read_csv(source / 'out/evidence.csv').empty
    assert pd.read_csv(source / 'out/followup_transitions.csv').empty


def test_missing_review_links_are_rejected_without_silently_dropping_source_rows(exporter, source):
    links = pd.read_parquet(source / 'links.parquet')
    links[links.product_id != 'q'].to_parquet(source / 'links.parquet')
    with pytest.raises(ValueError, match='provenance'):
        exporter.export(source / 'results', source / 'reviews.parquet', source / 'links.parquet', source / 'out')


def test_changed_review_outside_saved_unit_is_rejected_as_stale(exporter, source):
    links = pd.read_parquet(source / 'links.parquet')
    links.loc[links.review_id == 'r2', 'analysis_text'] += ' 이제는 좋아요'
    links.to_parquet(source / 'links.parquet')
    reviews = pd.read_parquet(source / 'reviews.parquet')
    reviews.loc[reviews.review_id == 'r2', 'review_text_raw'] += ' 이제는 좋아요'
    reviews.to_parquet(source / 'reviews.parquet')
    with pytest.raises(ValueError, match='provenance'):
        exporter.export(source / 'results', source / 'reviews.parquet', source / 'links.parquet', source / 'out')
    assert not (source / 'out').exists()


def test_csv_formula_like_product_name_is_exported_as_text(exporter, source):
    reviews = pd.read_parquet(source / 'reviews.parquet')
    reviews.loc[reviews.product_id == 'p', 'product_name'] = '=1+1'
    reviews.to_parquet(source / 'reviews.parquet')
    exporter.export(source / 'results', source / 'reviews.parquet', source / 'links.parquet', source / 'out')
    assert pd.read_csv(source / 'out/aspects.csv').product_name.iloc[0] == "'=1+1"
