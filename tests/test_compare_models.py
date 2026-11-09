import importlib.util
from pathlib import Path
import hashlib

import pytest


@pytest.fixture(scope='module')
def comparison():
    path = Path(__file__).resolve().parents[1] / '5_classifier/compare_models.py'
    spec = importlib.util.spec_from_file_location('compare_models', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_human_comparison_counts_all_negative_errors_and_keeps_paired_ids(comparison):
    answers = [{'id': 'a', 'sentiment': 'NEG'}, {'id': 'b', 'sentiment': 'POS'},
               {'id': 'c', 'sentiment': 'NONE'}, {'id': 'd', 'sentiment': 'SKIP'}]
    predictions = {'a': {'aspect_sentiments': {'taste': 'NEG'}},
                   'b': {'aspect_sentiments': {'price': 'NEG'}},
                   'c': {'aspect_sentiments': {}}, 'd': {'aspect_sentiments': {}}}
    result = comparison.score_human(answers, predictions)
    assert result['units'] == 3 and result['excluded'] == ['d']
    assert result['negative']['tp'] == 1 and result['negative']['fp'] == 1 and result['negative']['fn'] == 0
    assert result['negative']['precision'] == .5 and result['negative']['recall'] == 1
    assert result['unit_accuracy'] == pytest.approx(2 / 3)
    with pytest.raises(ValueError, match='missing'):
        comparison.score_human(answers, {'a': predictions['a']})


def test_unknown_reference_masks_are_preserved_and_all_unknown_rows_excluded(comparison):
    labels = ['price', 'texture']
    inputs = [{'id': 'a', 'unit': '비싸요'}, {'id': 'b', 'unit': '뭔지 몰라요'}]
    checked = [{'id': 'a', 's': {'price': 'NEG'}, 'u': ['texture']},
               {'id': 'b', 's': {}, 'u': labels}]
    rows, excluded = comparison.reference_rows(inputs, checked, labels)
    assert excluded == ['b'] and len(rows) == 1
    assert rows[0]['aspect_mask'] == [1, 0]
    assert rows[0]['human_verified'] is False
    with pytest.raises(ValueError, match='ID'):
        comparison.reference_rows(inputs, checked[:1], labels)


def test_unit_projection_does_not_turn_review_only_predictions_into_fact(comparison):
    assert comparison.unit_sentiment({'aspect_sentiments': {}}) == 'NONE'
    assert comparison.unit_sentiment({'aspect_sentiments': {'taste': 'REVIEW'}}) == 'ABSTAIN'
    assert comparison.unit_sentiment({'aspect_sentiments': {'taste': 'POS', 'price': 'NEG'}}) == 'NEG'
    assert comparison.unit_sentiment({'aspect_sentiments': {'delivery': 'NONE'}}) == 'NONE'


def test_wrong_training_data_or_changed_threshold_is_rejected(comparison):
    protocol = {'epochs': 60, 'batch_size': 16, 'lr': .0003, 'seed': 20261029,
                'balance_aspects': True, 'aspect_threshold': .5, 'sentiment_threshold': .5}
    info = {'training': {**{k: v for k, v in protocol.items() if 'threshold' not in k},
                          'units': 3498, 'data_sha256': 'correct'},
            'aspect_threshold': .5, 'sentiment_threshold': .5}
    comparison.check_model_protocol(info, protocol, 3498, 'correct')
    with pytest.raises(ValueError, match='protocol'):
        comparison.check_model_protocol(info, protocol, 3498, 'wrong')
    with pytest.raises(ValueError, match='protocol'):
        comparison.check_model_protocol({**info, 'aspect_threshold': .8}, protocol, 3498, 'correct')
    with pytest.raises(ValueError, match='protocol'):
        comparison.check_model_protocol(info, protocol, 530)


def test_backbone_compat_restores_only_proven_newline_differences(comparison, tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    (source / 'vocab.txt').write_bytes(b'hello\r\nworld\r\n')
    (source / 'config.json').write_bytes(b'{\r\n"x": 1\r\n}')
    expected_bytes = {'vocab.txt': b'hello\nworld\n', 'config.json': b'{\r\n"x": 1\r\n}'}
    expected = {name: hashlib.sha256(data).hexdigest() for name, data in expected_bytes.items()}
    target = comparison.compatible_backbone(source, expected, tmp_path / 'fixed')
    assert target != source
    assert (target / 'vocab.txt').read_bytes() == b'hello\nworld\n'
    assert (source / 'vocab.txt').read_bytes() == b'hello\r\nworld\r\n'
    assert comparison.compatible_backbone(source, expected, target) == target
    with pytest.raises(ValueError, match='fingerprint'):
        comparison.compatible_backbone(source, {'vocab.txt': 'invalid'}, tmp_path / 'bad')
