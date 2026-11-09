import numpy as np

from bibi_reviews.joint_inference import annotate_units, segment_reviews, summarize_units


class AspectModel:
    info = {'format': 'bibi-joint-lora',
            'sentiment_labels': ['POS', 'NEG', 'NEUTRAL', 'NONE', 'MIXED'],
            'aspect_labels': ['freshness', 'price', 'texture'], 'aspect_threshold': .5,
            'sentiment_threshold': .5, 'status': 'unvalidated',
            'training': {'aspect_positive_counts': [3, 3, 0],
                         'aspect_negative_counts': [2, 2, 3],
                         'aspect_sentiment_counts': [[3, 1, 1, 1, 1], [1, 3, 1, 1, 1], [0, 0, 0, 0, 0]]}}
    checkpoint_id = 'example'

    def predict(self, texts):
        return {'aspect': np.tile([.9, .9, .99], (len(texts), 1)),
                'sentiment': np.tile([[[.96, .01, .01, .01, .01], [.01, .96, .01, .01, .01],
                                       [.96, .01, .01, .01, .01]]], (len(texts), 1, 1))}


def test_one_unit_can_be_positive_freshness_and_negative_price():
    source = [{'product_id': 'p', 'review_id': 'r', 'unit': '신선하지만 비싸요', 'start': 0, 'end': 9}]
    result = annotate_units(source, AspectModel())
    assert result[0]['aspect_sentiments'] == {'freshness': 'POS', 'price': 'NEG'}
    assert result[0]['sentiment'] is None  # no misleading global polarity
    assert result[0]['unsupported_aspects'] == ['texture']  # negatives alone are not support
    assert 'aspect_sentiments' not in source[0]
    totals = summarize_units(result + result)
    assert {(r['aspect'], r['sentiment']) for r in totals} == {('freshness', 'POS'), ('price', 'NEG')}
    assert all(r['units'] == 2 and r['reviews'] == 1 and r['purchases'] == 1 for r in totals)


def test_repeated_text_is_inferred_once_without_merging_reviews():
    class CountingModel(AspectModel):
        def predict(self, texts):
            assert texts == ['first', 'second']
            scores = super().predict(texts)
            scores['aspect'][0, 0] = .1
            return scores
    rows = [{'unit': text, 'review_id': str(i), 'product_id': 'p'}
            for i, text in enumerate(['first', 'second', 'first'])]
    result = annotate_units(rows, CountingModel())
    assert [r['review_id'] for r in result] == ['0', '1', '2']
    assert result[0]['aspect_sentiments'] == result[2]['aspect_sentiments'] == {'price': 'NEG'}
    assert result[1]['aspect_sentiments'] == {'freshness': 'POS', 'price': 'NEG'}


def test_low_scores_and_untrained_states_are_review_not_none():
    model = AspectModel()
    model.info = {**model.info, 'sentiment_threshold': .99}
    result = annotate_units([{'unit': 'x', 'review_id': 'r', 'product_id': 'p'}], model)
    assert set(result[0]['aspect_sentiments'].values()) == {'REVIEW'}
    model.info = {**model.info, 'sentiment_threshold': .5,
                  'training': {**model.info['training'], 'aspect_sentiment_counts': [[0] * 5] * 3}}
    result = annotate_units([{'unit': 'x', 'review_id': 'r', 'product_id': 'p'}], model)
    assert set(result[0]['aspect_sentiments'].values()) == {'REVIEW'}


def test_unassigned_does_not_inherit_a_random_global_sentiment():
    model = AspectModel()
    model.info = {**model.info, 'aspect_threshold': 1.}
    result = annotate_units([{'unit': 'x', 'review_id': 'r', 'product_id': 'p'}], model)
    assert result[0]['aspect_sentiments'] == {}
    assert result[0]['unit_status'] == 'unassigned'
    assert summarize_units(result)[0]['sentiment'] == 'REVIEW'


def test_positive_only_detection_is_not_ready_to_assign_an_aspect():
    model = AspectModel()
    model.info = {**model.info, 'training': {**model.info['training'], 'aspect_negative_counts': [0, 2, 3]}}
    result = annotate_units([{'unit': 'x', 'review_id': 'r', 'product_id': 'p'}], model)
    assert result[0]['aspects'] == ['price']
    assert set(result[0]['unsupported_aspects']) == {'freshness', 'texture'}


def test_segments_keep_original_text_and_analysis_offsets():
    reviews = [{'product_id': 'p', 'review_id': 'r', 'review_text': '  신선해요! 가격은 비싸네요.  ',
                'analysis_text': '신선해요! 가격은 비싸네요.'}]
    rows = segment_reviews(reviews)
    assert len(rows) >= 2
    for row in rows:
        assert row['unit'] == reviews[0]['analysis_text'][row['start']:row['end']]
        assert row['review_text'] == reviews[0]['review_text']
        assert row['offset_basis'] == 'analysis_text'
    assert len({r['unit_id'] for r in rows}) == len(rows)


def test_null_purchase_ids_fall_back_without_collapsing_distinct_reviews():
    rows = [{'product_id': 'p', 'review_id': 'r1', 'purchase_id': None, 'aspect_sentiments': {'price': 'NEG'}},
            {'product_id': 'p', 'review_id': 'r2', 'purchase_id': None, 'aspect_sentiments': {'price': 'NEG'}}]
    assert summarize_units(rows)[0]['purchases'] == 2
    for row in rows:
        row['voice'] = 'same-purchase'
    assert summarize_units(rows)[0]['purchases'] == 1


def test_versioned_policy_is_applied_per_context_after_text_deduplication():
    from bibi_reviews.decision_policy import policy_metadata

    class DateModel(AspectModel):
        info = {**AspectModel.info, 'aspect_labels': ['price', 'quality', 'texture'],
                'decision_policy': policy_metadata()}

        def predict(self, texts):
            assert texts == ['유통기한 5월4일까지고요.']
            return super().predict(texts)

    rows = [{'unit': '유통기한 5월4일까지고요.', 'review': context}
            for context in ['유통기한 5월4일까지고요. 맛있어요', '유통기한 5월4일까지고요. 너무 짧아요']]
    after = annotate_units(rows, DateModel())
    assert after[0]['aspect_sentiments']['quality'] == 'NONE'
    assert after[1]['aspect_sentiments']['quality'] == 'NEG'
    assert after[0]['aspect_sentiment_scores'] == after[1]['aspect_sentiment_scores']
