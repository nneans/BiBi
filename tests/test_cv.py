import importlib.util
from pathlib import Path

import pytest


@pytest.fixture(scope='module')
def cv():
    spec = importlib.util.spec_from_file_location('classifier_cv', Path(__file__).resolve().parents[1] / '5_classifier/cv.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_supported_but_completely_missed_class_has_zero_f1(cv):
    assert cv.prf(0, 0, 4) == {'precision': None, 'recall': 0, 'f1': 0, 'tp': 0, 'fp': 0, 'fn': 4}


def test_f1_preserves_perfect_and_empty_classes(cv):
    assert cv.prf(4, 0, 0)['f1'] == 1
    assert cv.prf(0, 3, 0)['f1'] == 0
    assert cv.prf(0, 0, 0)['f1'] is None
