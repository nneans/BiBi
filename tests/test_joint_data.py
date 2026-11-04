import json
from pathlib import Path

import pytest


def test_profile_has_twelve_attributes_and_a_separate_overall():
    from bibi_reviews.aspect_schema import aspect_profile, GOLD_ASPECTS
    profile = aspect_profile()
    codes = [a['code'] for a in profile['aspects']]
    assert len(codes) == 13 and len(set(codes)) == 13
    assert profile['aspects'][-1]['code'] == 'overall_satisfaction'
    assert profile['aspects'][-1]['aggregation'] == 'non_attribute'
    assert all(a['aggregation'] == 'attribute' for a in profile['aspects'][:-1])
    assert set(GOLD_ASPECTS.values()) == set(codes)
    assert profile['config_sha256']


def test_partial_labels_keep_unknown_and_independent_sentiments():
    from bibi_reviews.joint_data import normalize_aspect_rows
    rows = normalize_aspect_rows([{
        'unit': '신선하지만 비싸요', 'aspects': ['freshness', 'price'],
        'known_aspects': ['freshness', 'price', 'packaging'],
        'aspect_sentiments': {'freshness': 'POS', 'price': 'NEG'},
        'aspect_source': 'human', 'aspect_confirmed': True,
    }], ['freshness', 'price', 'packaging', 'texture'])
    row = rows[0]
    assert row['aspect_target'] == [1., 1., 0., 0.]
    assert row['aspect_mask'] == [1., 1., 1., 0.]
    assert row['aspect_sentiment_target'] == [0, 1, -100, -100]
    assert row['sentiment'] is None


@pytest.mark.parametrize('updates', [
    {'aspect_sentiments': {'texture': 'NEG'}},
    {'aspect_sentiments': {'price': 'REVIEW'}},
    {'sentiment': 'NEG'},
    {'aspect_confirmed': False},
])
def test_invalid_supervision_cannot_be_broadcast(updates):
    from bibi_reviews.joint_data import normalize_aspect_rows
    row = {'unit': '비싸요', 'aspects': ['price'], 'known_aspects': ['price'],
           'aspect_sentiments': {'price': 'NEG'}, 'aspect_source': 'human', 'aspect_confirmed': True}
    with pytest.raises(ValueError):
        normalize_aspect_rows([{**row, **updates}], ['price', 'texture'])


def test_unconfirmed_or_unknown_sources_are_refused():
    from bibi_reviews.joint_data import normalize_aspect_rows
    row = {'unit': '비싸요', 'aspects': ['price'], 'known_aspects': ['price'], 'aspect_source': 'dictionary',
           'aspect_confirmed': True}
    with pytest.raises(ValueError, match='confirmed'):
        normalize_aspect_rows([row], ['price'])


def test_gold_conversion_preserves_source_and_audits_unsafe_opinions():
    from bibi_reviews.joint_data import prepare_aspect_gold
    reviews = [{'review_id': 'r', 'done': True, 'label_source': 'existing-project-provenance',
                'text': '신선하지만 비싸요. 예전 것은 맛있어요. 애매해요. 또 살게요.',
                'opinions': [
                    {'evidence': '신선하지만', 'aspect': '신선도', 'sentiment': '긍정', 'target': '이 상품'},
                    {'evidence': '비싸요.', 'aspect': '가격', 'sentiment': '부정', 'target': '이 상품'},
                    {'evidence': '맛있어요.', 'aspect': '맛', 'sentiment': '긍정', 'target': '다른 상품'},
                    {'evidence': '애매해요.', 'aspect': '품질', 'sentiment': '애매', 'target': '이 상품'},
                    {'evidence': '또 살게요.', 'aspect': '재구매', 'sentiment': '긍정', 'target': '이 상품'},
                ]}]
    rows, audit = prepare_aspect_gold(reviews)
    assert {a for r in rows for a in r['aspects']} == {'freshness', 'price'}
    assert all(r['aspect_source'] == 'project_gold' for r in rows)
    assert all(r['label_source'] == 'existing-project-provenance' for r in rows)
    assert all(r['known_aspects'] == r['aspects'] for r in rows)
    assert audit['excluded']['other_target'] == 1
    assert audit['excluded']['uncertain_sentiment'] == 1
    assert audit['excluded']['non_attribute_purchase_intent'] == 1


def test_repeated_evidence_and_unfinished_reviews_are_not_guessed():
    from bibi_reviews.joint_data import prepare_aspect_gold
    rows, audit = prepare_aspect_gold([
        {'review_id': 'r1', 'done': True, 'text': '맛있어요. 맛있어요.',
         'opinions': [{'evidence': '맛있어요.', 'aspect': '맛', 'sentiment': '긍정', 'target': '이 상품'}]},
        {'review_id': 'r2', 'done': False, 'text': '비싸요.',
         'opinions': [{'evidence': '비싸요.', 'aspect': '가격', 'sentiment': '부정', 'target': '이 상품'}]},
    ])
    assert rows == []
    assert audit['excluded']['ambiguous_evidence'] == 1
    assert audit['excluded']['unfinished_review'] == 1


def test_same_aspect_opposing_gold_is_mixed_without_other_aspect_leakage():
    from bibi_reviews.joint_data import prepare_aspect_gold
    rows, _ = prepare_aspect_gold([{'review_id': 'r', 'done': True, 'text': '맛은 좋다 나쁘다.',
        'opinions': [
            {'evidence': '좋다', 'aspect': '맛', 'sentiment': '긍정', 'target': '이 상품'},
            {'evidence': '나쁘다', 'aspect': '맛', 'sentiment': '부정', 'target': '이 상품'},
        ]}])
    assert len(rows) == 1
    assert rows[0]['aspect_sentiments'] == {'taste': 'MIXED'}


def test_conflict_does_not_turn_a_present_aspect_into_a_confirmed_negative():
    from bibi_reviews.joint_data import prepare_aspect_gold
    rows, audit = prepare_aspect_gold([{'review_id': 'r', 'done': True, 'aspects_complete': True,
        'text': '맛은 좋음·보통, 가격은 비쌈.', 'opinions': [
            {'evidence': '좋음', 'aspect': '맛', 'sentiment': '긍정', 'target': '이 상품'},
            {'evidence': '보통', 'aspect': '맛', 'sentiment': '중립', 'target': '이 상품'},
            {'evidence': '비쌈.', 'aspect': '가격', 'sentiment': '부정', 'target': '이 상품'},
        ]}])
    assert audit['excluded']['conflicting_sentiments'] == 1
    assert len(rows) == 1
    assert 'taste' not in rows[0]['known_aspects']
    assert rows[0]['aspect_sentiments'] == {'price': 'NEG'}


def test_ambiguous_opinion_masks_same_aspect_but_keeps_other_safe_targets():
    from bibi_reviews.joint_data import prepare_aspect_gold
    rows, audit = prepare_aspect_gold([{'review_id': 'r', 'done': True, 'aspects_complete': True,
        'text': '맛은 좋다 나쁘다 나쁘다. 가격은 비싸다.', 'opinions': [
            {'evidence': '좋다', 'aspect': '맛', 'sentiment': '긍정', 'target': '이 상품'},
            {'evidence': '나쁘다', 'aspect': '맛', 'sentiment': '부정', 'target': '이 상품'},
            {'evidence': '비싸다.', 'aspect': '가격', 'sentiment': '부정', 'target': '이 상품'},
        ]}])
    assert audit['excluded']['ambiguous_evidence'] == 1
    assert all('taste' not in r['known_aspects'] for r in rows)
    assert any(r['aspect_sentiments'] == {'price': 'NEG'} for r in rows)


def test_assumed_complete_gold_makes_unlabelled_aspects_negative_except_unsafe_units():
    from bibi_reviews.joint_data import prepare_aspect_gold
    review = {'review_id': 'r', 'done': True, 'text': '신선해요. 애매해요.', 'opinions': [
        {'evidence': '신선해요.', 'aspect': '신선도', 'sentiment': '긍정', 'target': '이 상품'},
        {'evidence': '애매해요.', 'aspect': '품질', 'sentiment': '애매', 'target': '이 상품'}]}
    rows, _ = prepare_aspect_gold([review])
    assert [r['known_aspects'] for r in rows] == [['freshness']]
    rows, audit = prepare_aspect_gold([review], assume_complete=True)
    assert len(rows) == 1 and len(rows[0]['known_aspects']) == 13  # the uncertain unit stays out entirely
    assert rows[0]['aspects'] == ['freshness']
    assert 'exhaustively' in audit['absence_policy']
