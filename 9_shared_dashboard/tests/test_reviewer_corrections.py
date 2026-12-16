"""Human review correction safety with local synthetic sources."""

from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import Mock

WORKER = Path(__file__).resolve().parents[1] / 'analysis-worker'
sys.path.insert(0, str(WORKER))
from production_hybrid import review_key, text_hash
from reviewer_corrections import bind_corrections, install_correction_hook
from quantity_subreasons import summarize_quantity
from pipeline import Pipeline, PRODUCT_ANALYSIS_PLAN, read_json


def clean(value):
    return ' '.join(value.split())


RAW = '맛 괜찮아요.\n양이    적어요.'
TEXT = clean(RAW)
REVIEW = dict(product_id='item', review_id='r1', review_text_raw=RAW, analysis_text=TEXT)
ID = '00000000-0000-4000-8000-000000000001'


def edit(**changes):
    return dict(dict(id=ID, product_id='item', review_id='r1', source_text_sha256=text_hash(RAW),
                     decision='correct', evidence=[dict(aspect='quantity', quote='양이    적어요.')]), **changes)


def fake_unit():
    return dict(dict(REVIEW, start=0, end=8, unit=TEXT[:8]), aspects=['taste'],
                review_text=RAW, aspect_sentiments={'taste': 'NEG'},
                opinions=[dict(aspect='taste', sentiment='NEG')])


class ReviewerCorrectionsTests(unittest.TestCase):
    def test_explicit_subreasons_follow_exact_evidence_and_only_one_parent_reason(self):
        quote = '양이    적어요.'
        proposed = edit(evidence=[dict(aspect='quantity', quote=quote, subreason=code) for code in ('size', 'weight')])
        by_product = bind_corrections([proposed], [REVIEW], clean)['item']
        key = review_key('item', 'r1', TEXT)
        self.assertEqual({row['subreason'] for row in by_product[key]['evidence']}, {'size', 'weight'})
        analyzer = SimpleNamespace(annotate_units=lambda rows, model: rows)
        install_correction_hook(analyzer, {}, {}, by_product)
        result = analyzer.annotate_units([fake_unit()], object())
        self.assertEqual(result[1]['aspect_sentiments'], {'quantity': 'NEG'})
        self.assertEqual(result[1]['quantity_subreasons'], ['size', 'weight'])
        repeated_purchase = {**result[1], 'review_id': 'followup', 'voice': 'same'}
        result[1]['voice'] = 'same'
        self.assertEqual(summarize_quantity([result[1], repeated_purchase]),
                         ([1, 0], {'size': [1, 0], 'weight': [1, 0]}, 2))
        for evidence in ([dict(aspect='taste', quote=quote, subreason='size')],
                         [dict(aspect='quantity', quote=quote, subreason='guess')]):
            with self.assertRaisesRegex(ValueError, 'subreason'):
                bind_corrections([edit(evidence=evidence)], [REVIEW], clean)

    def test_exact_raw_quote_becomes_an_exact_normalized_span_and_replaces_existing_reason(self):
        by_product = bind_corrections([edit()], [REVIEW], clean)
        self.assertEqual(set(by_product), {'item'})
        manual = by_product['item']
        key = review_key('item', 'r1', TEXT)
        expected = dict(start=TEXT.index('양이'), end=len(TEXT), aspect='quantity')
        self.assertEqual(manual[key]['evidence'], [expected])
        self.assertEqual(manual[key]['review_id'], 'r1')
        analyzer = SimpleNamespace(annotate_units=lambda rows, model: rows)
        install_correction_hook(analyzer, {}, {}, manual)
        result = analyzer.annotate_units([fake_unit()], object())
        self.assertEqual(result[0]['aspect_sentiments'], {'taste': 'NONE'})
        self.assertEqual(result[1]['aspect_sentiments'], {'quantity': 'NEG'})
        self.assertEqual(result[1]['unit'], '양이 적어요.')

    def test_dismissal_wins_over_any_previous_audit_correction(self):
        manual = bind_corrections([edit(decision='dismiss', evidence=[])], [REVIEW], clean)['item']
        key = review_key('item', 'r1', TEXT)
        audit = {key: {'analysis_hash': text_hash(TEXT), 'evidence': [dict(start=0, end=8, aspect='taste')]}}
        analyzer = SimpleNamespace(annotate_units=lambda rows, model: rows)
        install_correction_hook(analyzer, {}, audit, manual)
        result = analyzer.annotate_units([fake_unit()], object())
        self.assertEqual(result[0]['aspect_sentiments'], {'taste': 'NONE'})

    def test_stale_hash_unknown_review_or_ambiguous_quote_blocks_application(self):
        cases = (
            (edit(source_text_sha256='0' * 64), [REVIEW]),
            (edit(product_id='different'), [REVIEW]),
            (edit(evidence=[dict(aspect='taste', quote='not a quote')]), [REVIEW]),
            (edit(evidence=[dict(aspect='not-known', quote=RAW)]), [REVIEW]),
            (edit(decision='dismiss'), [REVIEW]),
            (edit(), []),
        )
        for record, rows in cases:
            with self.subTest(record=record), self.assertRaises(ValueError):
                bind_corrections([record], rows, clean)
        repeated = dict(REVIEW, review_text_raw='a  b a b', analysis_text='a b a b')
        with self.assertRaisesRegex(ValueError, 'normalized'):
            bind_corrections([edit(source_text_sha256=text_hash('a  b a b'),
                                   evidence=[dict(aspect='taste', quote='a  b')])], [repeated], clean)

    def test_expected_review_that_classifier_does_not_emit_cannot_publish(self):
        manual = bind_corrections([edit()], [REVIEW], clean)['item']
        analyzer = SimpleNamespace(annotate_units=lambda rows, model: [])
        install_correction_hook(analyzer, {}, {}, manual)
        with self.assertRaisesRegex(ValueError, 'not applied'):
            analyzer.annotate_units([fake_unit()], object())

    def test_checks_raw_binding_even_when_clean_text_matches(self):
        manual = bind_corrections([edit()], [REVIEW], clean)['item']
        analyzer = SimpleNamespace(annotate_units=lambda rows, model: rows)
        install_correction_hook(analyzer, {}, {}, manual)
        with self.assertRaisesRegex(ValueError, 'source text changed'):
            analyzer.annotate_units([dict(fake_unit(), review_text=TEXT)], object())

    def test_product_cache_never_falls_back_to_uncorrected_output(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as folder:
            runtime = Path(folder)
            adapter = Pipeline(runtime / 'repo', runtime / 'cache', lambda *args: None)
            manual = bind_corrections([edit()], [REVIEW], clean)['item']
            original = dict(fingerprint='original', unchanged=True)
            index = {'products': {'item': original, 'other': original}}
            cache = SimpleNamespace(get=Mock(return_value=None), put=Mock())
            checked = []

            def analyze(*args):
                plan = read_json(runtime / PRODUCT_ANALYSIS_PLAN)['plan']
                checked.append(plan)
                self.assertEqual(plan['reviewer_corrections'], manual)
                self.assertNotEqual(index['products']['item']['fingerprint'], 'original')
                self.assertEqual(index['products']['other'], original)
                raise RuntimeError('Fixture inference failure.')

            adapter._child = analyze
            with self.assertRaisesRegex(RuntimeError, 'Fixture inference failure'):
                adapter._product_boundary(runtime, index, 'item', runtime / 'target', cache,
                                          'policy', {'other-review': 'provider context'}, {}, reviewer=manual)
            self.assertEqual([bool(plan['preprocessed']) for plan in checked], [True, False])
            cache.put.assert_not_called()


if __name__ == '__main__':
    unittest.main()
