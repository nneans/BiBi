import sys
import tempfile
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'analysis-worker'))
from hybrid_preprocess import HybridSession, LocalRequests
from claude_client import ClaudeError


class Provider:
    model = 'fixture-model'

    def __init__(self):
        self.sent = []

    def extract(self, units, *, classify):
        self.sent.append((units, classify))
        result = dict(unit=2, context=[1], scope='own', polarity='negative')
        if classify:
            result['aspect'] = 'quantity'
        return [result], dict(input_tokens=90, output_tokens=22)


class LocalModel:
    info = dict(aspect_threshold=.5, aspect_labels=['quantity'])
    checkpoint_id = 'fixture-checkpoint'


def evidence_fixture():
    first, second = '배송은 빨랐어요. 010-1234-5678', '해동하고 나니 중량이 많이 부족했어요'
    text = first + '\n' + second
    units = [dict(unit=first, start=0, end=len(first), aspect_sentiments={}),
             dict(unit=second, start=len(first)+1, end=len(text), aspect_sentiments={},
                  aspect_scores={'quantity': .49}, aspect_sentiment_scores={'quantity': {'NEG': .39, 'POS': .15}})]
    return text, units


class HybridTest(unittest.TestCase):
    def test_low_rating_miss_can_be_recovered_with_original_offsets_and_cached(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = Provider()
            session = HybridSession(provider, LocalRequests(Path(folder), 1))
            text, units = evidence_fixture()

            def annotate(rows, model):
                self.assertIn('배송은 빨랐어요', rows[0]['unit'])
                return [dict(aspect_sentiments={'quantity': 'NEG'})]

            first = session.review(text, units, LocalModel(), annotate, rating=3)
            second = session.review(text, units, LocalModel(), annotate, rating=3)
            self.assertEqual(len(provider.sent), 1)
            self.assertNotIn('010-1234-5678', str(provider.sent))
            self.assertEqual(first['candidate'], ['quantity'])
            self.assertEqual(first['evidence'][0]['unit'], units[1]['unit'])
            self.assertEqual(first['usage']['input_tokens'], 90)
            self.assertEqual(second['usage']['requests'], 0)
            self.assertEqual(second['usage']['cache_hits'], 1)

    def test_clear_reviews_and_persistent_budget_avoid_extra_calls(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = Provider()
            cache = Path(folder)
            session = HybridSession(provider, LocalRequests(cache, 1))
            text = '맛있게 잘 먹었습니다'
            units = [dict(unit=text, start=0, end=len(text), aspect_sentiments={'taste': 'POS'})]
            fit = lambda rows, model: []
            result = session.review(text, units, LocalModel(), fit, rating=5)
            self.assertEqual(result['status'], 'local')
            result = session.review(text, units, LocalModel(), fit, mode='claude')
            self.assertEqual(result['usage']['requests'], 1)
            another = HybridSession(provider, LocalRequests(cache, 1))
            text, units = evidence_fixture()
            result = another.review(text, units, LocalModel(), fit, rating=3)
            self.assertEqual(result['status'], 'budget')
            self.assertEqual(len(provider.sent), 1)

    def test_contact_split_between_units_is_masked(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = Provider()
            session = HybridSession(provider, LocalRequests(Path(folder), 2))
            text = '010-1234\n5678'
            units = [dict(unit=text[0:8], start=0, end=8), dict(unit=text[9:], start=9, end=len(text))]
            session.review(text, units, LocalModel(), lambda *_: [], mode='claude')
            self.assertEqual([item['text'] for item in provider.sent[0][0]], ['[가림]', '[가림]'])

    def test_bad_provider_credentials_stop_repeated_attempts(self):
        class Rejected(Provider):
            def extract(self, units, *, classify):
                self.sent.append(units)
                raise ClaudeError('authentication', 401)

        provider = Rejected()
        with tempfile.TemporaryDirectory() as folder:
            session = HybridSession(provider, LocalRequests(Path(folder), 5))
            text, units = evidence_fixture()
            for attempt in range(2):
                result = session.review(text, units, LocalModel(), lambda *_: [], rating=3)
                self.assertEqual(result['status'], 'provider_error')
                self.assertEqual(result['usage']['requests'], int(attempt == 0))
            self.assertEqual(len(provider.sent), 1)


if __name__ == '__main__':
    unittest.main()
