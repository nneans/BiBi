import importlib.util
import json
from pathlib import Path

import pytest


@pytest.fixture
def comparison():
    path = Path(__file__).parents[1] / '7_report/complaints/compare_full_predictions.py'
    spec = importlib.util.spec_from_file_location('full_prediction_comparison', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_purchase_counts_preserve_offsetting_changes_and_multi_aspects(comparison):
    rows = [
        {'unit_id': '1', 'review_id': 'r1', 'voice': 'v1', 'aspect_sentiments': {'taste': 'POS'}},
        {'unit_id': '2', 'review_id': 'r1', 'voice': 'v1', 'aspect_sentiments': {'texture': 'NEG'}},
        {'unit_id': '3', 'review_id': 'r2', 'voice': 'v2', 'aspect_sentiments': {'price': 'NEG', 'taste': 'POS'}},
        {'unit_id': '4', 'review_id': 'r3', 'voice': 'v3', 'aspect_sentiments': {}},
    ]
    old = [
        {'unit_id': '1', 'aspect_sentiments': {'taste': 'NEG'}},
        {'unit_id': '2', 'aspect_sentiments': {'taste': 'NEG'}},
        {'unit_id': '3', 'aspect_sentiments': {}},
        {'unit_id': '4', 'aspect_sentiments': {'price': 'NEG'}},
    ]
    result = comparison.compare_rows(rows, old, ['taste', 'texture', 'price'])
    assert result['metrics']['changed_units'] == 4
    assert result['metrics']['old_negative_units'] == 3
    assert result['metrics']['new_negative_units'] == 2
    assert result['metrics']['old_negative_purchases'] == result['metrics']['new_negative_purchases'] == 2
    taste, _, price = result['aspects']
    assert taste['old_negative_units'] == 2 and taste['old_negative_purchases'] == 1
    assert price['old_negative_purchases'] == price['new_negative_purchases'] == 1
    assert price['added_negative_purchases'] == price['removed_negative_purchases'] == 1
    assert sum(t['units'] for t in result['transitions']) == 12


def test_reordered_or_duplicate_units_are_rejected(comparison):
    rows = [{'unit_id': '1', 'review_id': 'r', 'voice': 'v', 'aspect_sentiments': {}}]
    with pytest.raises(ValueError, match='identity'):
        comparison.compare_rows(rows, [{'unit_id': '2', 'aspect_sentiments': {}}], ['taste'])
    with pytest.raises(ValueError, match='identity'):
        comparison.compare_rows(rows * 2, rows * 2, ['taste'])


def test_restart_cache_rejects_changed_device_or_precision(comparison, tmp_path):
    path = tmp_path / 'product.json'
    key = {'device': 'cuda:0', 'precision': 'bfloat16_autocast', 'helper_sha256': 'frozen'}
    path.write_text(json.dumps({'provenance': key, 'metrics': {'units': 1}}), encoding='utf-8')
    assert comparison.read_cache(path, key)['metrics']['units'] == 1
    for changed in [{'device': 'cpu'}, {'precision': 'float32'}, {'helper_sha256': 'changed'}]:
        with pytest.raises(ValueError, match='provenance'):
            comparison.read_cache(path, {**key, **changed})
