import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

from test_joint_inference import AspectModel


@pytest.fixture(scope='module')
def product_module():
    path = Path(__file__).resolve().parents[1] / '6_analysis/analyze_product.py'
    spec = importlib.util.spec_from_file_location('analyze_product', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cluster_keeps_noise_and_hdbscan_groups_as_they_are(product_module, monkeypatch):
    module = product_module
    class TopicModel:
        def get_topic(self, topic):
            return [('포장', 1.)]
    monkeypatch.setattr(module, 'topics_for', lambda *args: (['좋아요', '애매해요'], np.array([0, -1]),
                                                           TopicModel(), 15, np.eye(2)))
    groups, assignment, size = module.cluster([{'unit': '좋아요'}, {'unit': '애매해요'}], None)
    assert assignment == {'좋아요': 0, '애매해요': -1}
    assert len(groups) == 2 and size == 15


def test_insufficient_data_and_noise_have_distinct_status(product_module):
    assert product_module.clustering_state(49, 0) == 'insufficient_data'
    assert product_module.clustering_state(50, 0) == 'no_clusters'
    assert product_module.clustering_state(50, 2) == 'clustered'


def test_product_report_uses_each_aspects_own_sentiment(product_module, monkeypatch, tmp_path):
    module = product_module
    monkeypatch.setattr(module, 'RESULTS_ROOT', tmp_path)
    monkeypatch.setattr(module, 'catalogue', lambda: {'p': {'name': '새우', 'category': '새우'}})
    reviews = [{'review_id': 'r', 'purchase_id': 'purchase', 'created_at': '2026-10-01'}]
    monkeypatch.setattr(module, 'product_reviews', lambda *args: reviews)
    monkeypatch.setattr(module, 'product_names', lambda *args: [])
    monkeypatch.setattr(module, 'units_of', lambda *args: [{'product_id': 'p', 'review_id': 'r', 'voice': 'purchase',
                                                         'month': '2026-10', 'unit': '신선하지만 비싸요'}])
    class NoEmbeddingNeeded:
        def encode(self, *args, **kwargs):
            pytest.fail('Tiny buckets should be marked insufficient, not embedded/clumped together')
    module.main('p', AspectModel(), NoEmbeddingNeeded())
    report = json.loads((tmp_path / 'p/report.json').read_text(encoding='utf-8'))
    assert set(report['buckets']) == {'freshness|POS', 'price|NEG'}
    assert all(b['clustering_status'] == 'insufficient_data' for b in report['buckets'].values())
    assert report['sentiment_count_basis'] == 'aspect_opinions'
    assert report['sentiment_labels'] == {'POS': 1, 'NEG': 1}
    by_aspect = {a['aspect']: a for a in report['aspects']}
    assert by_aspect['freshness']['labels'] == {'POS': 1}
    assert by_aspect['price']['labels'] == {'NEG': 1}
    unit = json.loads((tmp_path / 'p/units.jsonl').read_text(encoding='utf-8').splitlines()[0])
    assert unit['group_status'] == {'freshness': 'insufficient_data', 'price': 'insufficient_data'}
