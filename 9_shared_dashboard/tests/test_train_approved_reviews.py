"""Approved review training contracts with no customer data or network."""

from pathlib import Path
import sys
import unittest

WORKER = Path(__file__).resolve().parents[1] / 'analysis-worker'
sys.path.insert(0, str(WORKER))
from reviewer_corrections import correction_digest, text_hash
from train_approved_reviews import build_examples, metrics, prepare_dataset, replay_rows, split_examples


def clean(text):
    return '\n'.join(' '.join(line.split()) for line in text.splitlines())


def segment(text):
    start = 0
    for line in text.splitlines():
        if line:
            yield start, start + len(line)
        start += len(line) + 1


def item(n, body, *, pid=None, related='', verdict='correct', evidence=()):
    rid = f'fixture-{n}'
    pid = pid or f'product-{n}'
    raw = [f'#{rid}', dict(pid=pid, name='Synthetic item', t=1791936000000, r=3, m1=int(bool(related)),
                         photo=0, rel=int(bool(related)), related_review_id=related, raw_txt=body)]
    correction = dict(id=f'00000000-0000-4000-8000-{n:012d}', review_id=rid, product_id=pid,
                      source_text_sha256=text_hash(body), decision=verdict,
                      evidence=[dict(aspect=aspect, quote=quote) for aspect, quote in evidence])
    return raw, correction


def sealed(items):
    rows, corrections = map(list, zip(*items)) if items else ([], [])
    return dict(revision=9, rows=rows), dict(revision=9, corrections=corrections,
        corrections_sha256=correction_digest([c['id'] for c in corrections]))


def prepared(items, prior=()):
    return prepare_dataset(*sealed(items), list(prior), clean, segment)


class PreparationTests(unittest.TestCase):
    def test_maps_two_explicit_reasons_and_leaves_unlabelled_units_unknown(self):
        row = item(1, '포장도   찢겨 있고 양도 적어요.\n맛은 어땠는지 모릅니다.',
                   evidence=(('packaging', '포장도   찢겨 있고'), ('quantity', '양도 적어요.')))
        dataset, counts = prepared([row])
        self.assertEqual(counts['eligible_reviews'], 1)
        units = dataset[0]['units']
        self.assertEqual(units[0]['aspect_sentiments'], {'packaging': 'NEG', 'quantity': 'NEG'})
        self.assertEqual(units[1]['aspect_sentiments'], {})

    def test_dismissal_only_reduces_existing_negative_never_creates_positive(self):
        dataset, _ = prepared([item(1, '불만으로 오해한 구절', verdict='dismiss')])
        examples, seen, _ = build_examples(dataset, lambda rows: [{'taste': 'NEG', 'price': 'POS'}],
                                          lambda rows, labels: rows, ['taste', 'price'])
        self.assertEqual(len(examples), 1)
        example = examples[0]
        self.assertEqual(example['suppress_negative'], [True, False])
        self.assertEqual(example['aspect_sentiment_target'], [-100, -100])
        self.assertFalse(seen)

    def test_approved_evidence_must_be_visible_to_the_parent_tokenizer(self):
        too_long = item(1, '앞 문장이 매우 깁니다 가상 포장 파손 불만입니다.',
                        evidence=(('packaging', '포장 파손 불만입니다.'),))
        ordinary = item(2, '가상 수량이 적습니다.', evidence=(('quantity', '수량이 적습니다.'),))
        control = item(3, '앞 문장이 길어도 부정 극성만 낮추는 별도 자료입니다.', verdict='dismiss')
        data, counts = prepare_dataset(*sealed([too_long, ordinary, control]), [], clean, segment,
                                       evidence_visible=lambda unit: not unit.startswith('앞 문장'))
        self.assertEqual({row['review_id'] for row in data}, {'fixture-2', 'fixture-3'})
        self.assertEqual(counts['overlength_evidence_review'], 1)

    def test_preparation_rejects_mixed_revisions_and_wrong_text(self):
        pair = item(1, '가짜 리뷰 불만', verdict='dismiss')
        sources, approvals = sealed([pair])
        with self.assertRaisesRegex(ValueError, 'revision'):
            prepare_dataset(sources, dict(approvals, revision=99), [], clean, segment)
        approvals['corrections'][0]['source_text_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'source'):
            prepare_dataset(sources, approvals, [], clean, segment)

    def test_keeps_original_supervised_text_for_training_and_excludes_cross_unit_evidence(self):
        rows = [item(1, '가짜 리뷰 불만', verdict='dismiss'),
                item(2, '첫 문장.\n둘째 문장.', evidence=(('taste', '첫 문장.\n둘째 문장.'),))]
        original = dict(review_id='old', purchase_id='review:old', product_id='old-product',
                        review_text='가짜 리뷰 불만', unit='가짜 리뷰 불만')
        dataset, counts = prepared(rows, [original])
        self.assertEqual(len(dataset), 1)
        self.assertTrue(dataset[0]['train_only'])
        self.assertEqual(counts['prior_supervised_overlap'], 1)
        self.assertEqual(counts['unmappable_quote_review'], 1)

    def test_existing_corrected_review_trains_but_an_independent_group_is_held_out(self):
        previous = dict(review_id='fixture-1', purchase_id='review:fixture-1', product_id='product-1',
                        review_text='기존 판정 문장', unit='기존 판정 문장')
        other = dict(review_id='old-independent', purchase_id='review:old-independent', product_id='other',
                     review_text='유지한 기존 학습 문장', unit='유지한 기존 학습 문장')
        source = [item(1, '수정된 원문은 너무 짭니다.', evidence=(('taste', '너무 짭니다.'),)),
                  item(2, '구매와 연결된 독립 문장', related='fixture-1', verdict='dismiss'),
                  item(3, '다른 상품 포장이 찢어졌어요.', evidence=(('packaging', '포장이 찢어졌어요.'),))]
        data, _ = prepared(source, [previous, other])
        splits = split_examples(data, 10)
        self.assertEqual({r['review_id'] for r in splits['train']}, {'fixture-1', 'fixture-2'})
        self.assertEqual({r['review_id'] for r in splits['test']}, {'fixture-3'})
        self.assertEqual(replay_rows([previous, other], splits, 10, 10, clean), [other])

    def test_normalized_quote_failure_is_counted_without_losing_other_reviews(self):
        source = [item(1, '짠   맛과 짠 맛이 있습니다.', evidence=(('taste', '짠   맛'),)),
                  item(2, '정확히 확인한 수량 불만입니다.', evidence=(('quantity', '수량 불만입니다.'),))]
        data, counts = prepared(source)
        self.assertEqual({row['review_id'] for row in data}, {'fixture-2'})
        self.assertEqual(counts['unmappable_normalized_quote_review'], 1)

    def test_legacy_source_metadata_is_counted_without_admitting_wrong_source(self):
        old = item(1, '유효한 구절이지만 구매 연결을 알 수 없습니다.', verdict='dismiss')
        old[0][1]['rel'] = 1
        no_date = item(2, '가상 상품 날짜 누락', verdict='dismiss')
        del no_date[0][1]['t']
        sound = item(3, '가상 리뷰의 포장이 터졌습니다.', evidence=(('packaging', '포장이 터졌습니다.'),))
        data, counts = prepared([old, no_date, sound])
        self.assertEqual({row['review_id'] for row in data}, {'fixture-3'})
        self.assertEqual(counts['unresolved_source_metadata'], 2)
        old[0][1]['raw_txt'] = '다른 원문입니다.'
        with self.assertRaisesRegex(ValueError, 'source'):
            prepared([old, sound])

    def test_dedup_excludes_conflicting_labels_for_normalized_copies(self):
        rows = [item(1, '크기가 너무 작아요.', evidence=(('quantity', '크기가 너무 작아요.'),)),
                item(2, '크기가    너무 작아요.', verdict='dismiss')]
        dataset, counts = prepared(rows)
        self.assertEqual(dataset, [])
        self.assertEqual(counts['conflicting_duplicate_reviews'], 2)

    def test_product_purchase_and_unit_links_never_cross_splits(self):
        source = [item(n, f'의미 있는 불만 fixture {n}.', pid=f'product-{n % 5}',
                       evidence=(('quality', f'의미 있는 불만 fixture {n}.'),)) for n in range(1, 9)]
        source += [item(9, '연결된 후기 fixture 새 문장', related='fixture-1', verdict='dismiss'),
                   item(10, '추가된 독립 대조 자료', verdict='dismiss')]
        dataset, _ = prepared(source)
        splits = split_examples(dataset, seed=10)
        self.assertEqual(sum(map(len, splits.values())), 10)
        self.assertEqual(splits, split_examples(list(reversed(dataset)), seed=10))
        claimed = {}
        for name, rows in splits.items():
            for row in rows:
                for key in row['split_keys']:
                    self.assertEqual(claimed.setdefault(tuple(key), name), name)

    def test_one_sided_and_small_inputs_qualify_as_training_rows(self):
        dataset, _ = prepared([item(1, '가상 불만은 맛이 짭니다.', evidence=(('taste', '맛이 짭니다.'),))])
        splits = split_examples(dataset, seed=10)
        self.assertEqual(splits['train'], dataset)
        self.assertEqual(metrics({}, {}), {'status': 'unavailable', 'reviews': 0})
        one_sided = metrics({'fixture-1': ({'taste'}, set())},
                            {'fixture-1': ({'taste'}, {'taste'})})
        self.assertEqual(one_sided['status'], 'partial')
        self.assertEqual(one_sided['recovered'], 1)
        self.assertIsNone(one_sided['fp_before'])
        self.assertIsNone(one_sided['new_false_positives'])
        self.assertIsNone(one_sided['recovered_false_positives'])

    def test_metrics_distinguish_swapped_false_positives_and_reason_errors(self):
        baseline = {
            'old-fp': (set(), {'quality'}), 'new-fp': (set(), set()),
            'missing-delivery': ({'quality', 'delivery'}, {'quality', 'packaging'}),
            'new-wrong-reasons': ({'price'}, {'price'}),
        }
        candidate = {
            'old-fp': (set(), set()), 'new-fp': (set(), {'packaging'}),
            'missing-delivery': ({'quality', 'delivery'}, {'quality', 'delivery'}),
            'new-wrong-reasons': ({'price'}, {'price', 'taste', 'quantity'}),
        }
        report = metrics(baseline, candidate)
        self.assertEqual((report['fp_before'], report['fp_after']), (1, 1))
        self.assertEqual((report['new_false_positives'], report['recovered_false_positives']), (1, 1))
        self.assertEqual((report['reason_omissions_before'], report['reason_omissions_after']), (1, 0))
        self.assertEqual((report['spurious_reasons_before'], report['spurious_reasons_after']), (1, 2))
        controls_only = metrics({'old-fp': baseline['old-fp']}, {'old-fp': candidate['old-fp']})
        for field in ('reason_omissions_before', 'reason_omissions_after', 'spurious_reasons_before', 'spurious_reasons_after'):
            self.assertIsNone(controls_only[field])


if __name__ == '__main__':
    unittest.main()
