import importlib.util
from pathlib import Path
import sys

folder = Path(__file__).resolve().parents[1] / '5_classifier'
sys.path.insert(0, str(folder))
spec = importlib.util.spec_from_file_location('expiry_evaluation', folder / 'evaluate_expiry.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_uncertain_cases_are_preserved_but_excluded_from_binary_counts():
    reference = [{'id': 'a', 'label': 'NEG'}, {'id': 'b', 'label': 'NOT_NEG'}, {'id': 'c', 'label': 'UNCERTAIN'}]
    predictions = {i: {'aspect_sentiments': {'quality': 'NEG'}} for i in ['a', 'b', 'c']}
    score = module.binary_score(reference, predictions)
    assert (score['tp'], score['fp'], score['fn'], score['tn'], score['scored']) == (1, 1, 0, 0, 2)
    assert score['excluded_uncertain'] == ['c']
