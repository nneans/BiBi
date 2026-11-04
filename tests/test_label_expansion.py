import importlib.util
from pathlib import Path

import pytest


@pytest.fixture(scope='module')
def expansion():
    path = Path(__file__).resolve().parents[1] / '4_gold/expansion/prepare.py'
    spec = importlib.util.spec_from_file_location('label_expansion', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_merge_preserves_ai_provenance_and_masks_uncertain_attributes(expansion):
    candidate = {'id': 1, 'unit_id': 'unit', 'unit': '치즈가 잘 안 늘어나요', 'review_id': 'r',
                 'product_id': 'p', 'purchase_id': 'v', 'review_text': '치즈가 잘 안 늘어나요',
                 'start': 0, 'end': 13, 'offset_basis': 'analysis_text'}
    draft = {'id': 1, 's': {'ingredient_composition': 'NEG'}}
    checked = {'id': 1, 's': {'texture': 'NEG'}, 'u': ['ingredient_composition']}
    row = expansion.training_row(candidate, draft, checked, 'draft_A', 'review_B')
    assert row['aspect_sentiments'] == {'texture': 'NEG'}
    assert 'ingredient_composition' not in row['known_aspects']
    assert row['human_verified'] is False
    assert row['label_source'] == 'ai_draft+independent_ai_review'
    assert row['ai_review']['changed'] is True
    assert row['ai_review']['draft_agent'] != row['ai_review']['review_agent']


def test_training_row_rejects_unknown_sentiment_and_same_reviewer(expansion):
    candidate = {'id': 1, 'unit': '비싸요'}
    with pytest.raises(ValueError):
        expansion.training_row(candidate, {'id': 1, 's': {}}, {'id': 1, 's': {'price': 'REVIEW'}}, 'a', 'b')
    with pytest.raises(ValueError):
        expansion.training_row(candidate, {'id': 1, 's': {}}, {'id': 1, 's': {}}, 'a', 'a')


def test_review_histories_and_followups_are_protected_by_purchase_id(expansion):
    links = [{'review_id': 'exam', 'purchase_id': 'family'},
             {'review_id': 'followup', 'purchase_id': 'family'},
             {'review_id': 'train', 'purchase_id': 'train-family'}]
    assert expansion.protected_purchases(links, {'exam', 'train'}) == {'family', 'train-family'}


def test_annotation_index_refuses_missing_duplicate_and_extra_ids(expansion):
    assert expansion.index_labels([{'id': 1, 's': {}}], {1})[1]['s'] == {}
    for rows in [[], [{'id': 1, 's': {}}, {'id': 1, 's': {}}], [{'id': 2, 's': {}}]]:
        with pytest.raises(ValueError):
            expansion.index_labels(rows, {1})


def test_review_change_flag_compares_both_labels_and_unknown_masks(expansion):
    candidate = {'id': 1, 'unit': '아직 안 먹었어요'}
    draft = {'id': 1, 's': {}, 'u': ['price']}
    assert expansion.training_row(candidate, draft, draft, 'a', 'b')['ai_review']['changed'] is False
    final = {'id': 1, 's': {}}
    assert expansion.training_row(candidate, draft, final, 'a', 'b')['ai_review']['changed'] is True


def test_overlap_audit_discloses_inherited_duplicate_texts_by_rows_and_types(expansion):
    base = [{'unit': '맛있어요'}, {'unit': '맛있어요'}, {'unit': '배송 빨라요'}]
    test = [{'unit': '맛있어요'}, {'unit': '맛없어요'}]
    assert expansion.text_overlap(base, test) == {'distinct_texts': 1, 'training_rows': 2, 'test_rows': 1}
    assert expansion.text_overlap([{'unit': '비싸요'}], test) == {'distinct_texts': 0, 'training_rows': 0, 'test_rows': 0}
