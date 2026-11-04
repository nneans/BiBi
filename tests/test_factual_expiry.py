from copy import deepcopy

import pytest

from bibi_reviews.decision_policy import correct_factual_expiry, policy_metadata, validate_policy


def prediction(unit, review=None):
    return {'unit': unit, 'review': review or unit, 'checkpoint_id': 'raw',
            'aspect_sentiments': {'quality': 'NEG', 'price': 'POS'},
            'opinions': [{'aspect': 'quality', 'sentiment': 'NEG', 'sentiment_score': .98},
                         {'aspect': 'price', 'sentiment': 'POS', 'sentiment_score': .96}],
            'aspect_sentiment_scores': {'quality': {'NEG': .98, 'NONE': .01}}}


@pytest.mark.parametrize('text', ['유통기한 5월4일까지고요.', '유통기한은 24일까지네요',
                                  '소비기한: 2026.12.31', '유통기한은 26년 2월 20일까지입니다.'])
def test_date_fact_retains_raw_scores_and_other_opinions(text):
    before = prediction(text)
    saved = deepcopy(before)
    after = correct_factual_expiry(before)
    assert before == saved
    assert after['aspect_sentiments'] == {'quality': 'NONE', 'price': 'POS'}
    assert after['aspect_sentiment_scores'] == before['aspect_sentiment_scores']
    assert after['model_aspect_sentiments'] == before['aspect_sentiments']
    assert after['opinions'][0]['sentiment_score'] is None
    assert after['opinions'][0]['model_sentiment_score'] == .98
    assert after['decision_overrides'][0]['from'] == 'NEG'


@pytest.mark.parametrize('text', ['유통기한이 생각보다 짧음', '유통기한이 임박해 다소 아쉽네요',
                                  '유통기한이 조금 더 넉넉했으면 좋겠어요.',
                                  '유통기한은 9월 18일까지로 넉넉하고',
                                  '유통기한이 지났어요', '유통기한 5월4일까지라 빨리 먹어야겠네요'])
def test_complaints_and_evaluations_are_not_overridden(text):
    before = prediction(text)
    assert correct_factual_expiry(before) == before


def test_same_date_with_uncertain_or_negative_context_is_kept():
    text = '12월 31일까지네요..ㅎㅎ'
    before = prediction(text, '유통기한이 널널한게 맞는지는 모르겠습니다! ' + text + ' 부지런히 먹어야겠어요')
    assert correct_factual_expiry(before) == before
    assert correct_factual_expiry(prediction(text))['aspect_sentiments']['quality'] == 'NEG'
    assert correct_factual_expiry(prediction(text, '유통기한 확인: ' + text))['aspect_sentiments']['quality'] == 'NONE'


def test_unknown_or_modified_policy_is_rejected():
    validate_policy(policy_metadata())
    with pytest.raises(ValueError):
        validate_policy({'id': 'unknown'})
    with pytest.raises(ValueError):
        validate_policy({**policy_metadata(), 'source_sha256': 'wrong'})


@pytest.mark.parametrize('context', ['유통기한이 9월 30일까지네요. 하루에 한개씩은 의무적으로 먹어야할듯',
                                     '배송도 빨랐지만 유통기한이 9월 30일까지네요.',
                                     '유통기한이 9월 30일까지네요. 열심히 먹어야할듯'])
def test_indirect_expiry_pressure_is_preserved_in_v2(context):
    from bibi_reviews import decision_policy_v1
    row = prediction('유통기한이 9월 30일까지네요.', context)
    assert correct_factual_expiry(row) == row
    assert validate_policy(decision_policy_v1.policy_metadata())(row)['aspect_sentiments']['quality'] == 'NONE'
