"""Private bindings and restart behavior for the offline Claude file handoff."""

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest


WORKER = Path(__file__).resolve().parents[1] / 'analysis-worker'
sys.path.insert(0, str(WORKER))
from subscription_exchange import prepare_exchange


def review(index, phrase='상자가 깨져서 왔어요'):
    return dict(
        pid='private-product', rid=f'private-review-{index}',
        text_hash=hashlib.sha256(f'raw-{index}-{phrase}'.encode()).hexdigest(),
        analysis_hash=hashlib.sha256(f'analysis-{index}-{phrase}'.encode()).hexdigest(),
        spans=[[0, len(phrase)]], payload=dict(product='냉동 새우 1kg', units=[dict(id=1, text=phrase)]),
    )


NEGATIVE = dict(unit=1, context=[], scope='own', polarity='negative')


def request_at(path):
    return json.loads((path / 'claude-input.json').read_text(encoding='utf-8'))


def response_to(request, event_lists):
    return dict(schema=request['schema'], batch_id=request['batch_id'], reviews=[
        dict(alias=review['alias'], events=events)
        for review, events in zip(request['reviews'], event_lists, strict=True)
    ])


def write_response(path, value):
    (path / 'claude-output.json').write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8-sig')


class SubscriptionExchangeTest(unittest.TestCase):
    def test_pending_batch_is_stable_and_public_request_excludes_private_identifiers(self):
        items = [review(2), review(1)]
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            path = Path(directory)
            self.assertEqual(prepare_exchange(path, items, max_reviews=1), ({}, True))
            request = request_at(path)
            self.assertEqual(set(request), {'schema', 'batch_id', 'instructions', 'reviews'})
            self.assertEqual(request['reviews'], [dict(alias='R001', **items[1]['payload'])])
            public = json.dumps(request, ensure_ascii=False)
            for item in items:
                for field in ('pid', 'rid', 'text_hash', 'analysis_hash'):
                    self.assertNotIn(item[field], public)
            (path / 'claude-input.json').unlink()
            self.assertEqual(prepare_exchange(path, list(reversed(items)), max_reviews=2), ({}, True))
            self.assertEqual(request_at(path), request)

    def test_full_batch_validation_preserves_legitimate_empty_events_and_resume(self):
        items = [review(1), review(2), review(3)]
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            path = Path(directory)
            prepare_exchange(path, items, max_reviews=2)
            request = request_at(path)
            valid = response_to(request, [[NEGATIVE], []])
            invalid = [
                dict(valid, batch_id='stale'),
                dict(valid, reviews=valid['reviews'][:1]),
                dict(valid, reviews=[valid['reviews'][0], valid['reviews'][0]]),
                response_to(request, [[NEGATIVE], [dict(NEGATIVE, context=[1])]]),
                response_to(request, [[NEGATIVE], [dict(NEGATIVE, aspect='quality')]]),
            ]
            for answer in invalid:
                write_response(path, answer)
                self.assertEqual(prepare_exchange(path, items, max_reviews=2), ({}, True))
                self.assertEqual(request_at(path), request)

            write_response(path, valid)
            resolved, waiting = prepare_exchange(path, items, max_reviews=2)
            self.assertFalse(waiting)
            accepted = resolved['private-product']
            self.assertEqual(set(accepted), {'private-review-1', 'private-review-2'})
            self.assertEqual(accepted['private-review-1'], dict(
                text_hash=items[0]['text_hash'], analysis_hash=items[0]['analysis_hash'], spans=items[0]['spans'],
                events=[NEGATIVE], provider_model='claude-subscription-manual', schema=1,
            ))
            self.assertEqual(accepted['private-review-2']['events'], [])
            self.assertEqual(prepare_exchange(path, items, max_reviews=2), (resolved, False))
            self.assertFalse((path / 'claude-input.json').exists())
            lookup_only = [dict(item, exportable=False) for item in items]
            lookup_only.append(dict(review(9), exportable=False))
            self.assertEqual(prepare_exchange(path, lookup_only), (resolved, False))

            added = review(4, '새로 도착한 제품의 포장이 젖어 있었어요')
            future = [*items, added]
            self.assertEqual(prepare_exchange(path, future, max_reviews=2), (resolved, True))
            next_request = request_at(path)
            self.assertNotEqual(next_request['batch_id'], request['batch_id'])
            self.assertEqual(len(next_request['reviews']), 1)
            self.assertEqual(next_request['reviews'][0]['units'], added['payload']['units'])

            write_response(path, response_to(next_request, [[]]))
            complete, waiting = prepare_exchange(path, future, max_reviews=2)
            self.assertFalse(waiting)
            self.assertEqual(len(complete['private-product']), 3)
            self.assertEqual(prepare_exchange(path, future, max_reviews=2), (complete, False))
            self.assertTrue((path / 'claude-output.json').is_file())

    def test_edited_review_does_not_inherit_previous_batch_output(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            path = Path(directory)
            prepare_exchange(path, [review(1)])
            old = request_at(path)
            write_response(path, response_to(old, [[NEGATIVE]]))
            updated = review(1, '포장이 꼼꼼하게 다시 도착했어요')
            self.assertEqual(prepare_exchange(path, [updated]), ({}, True))
            new = request_at(path)
            self.assertNotEqual(old['batch_id'], new['batch_id'])
            self.assertEqual(new['reviews'][0]['units'], updated['payload']['units'])

    def test_new_review_does_not_replace_valid_pending_batch_or_hold_publication_after_reply(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            path = Path(directory)
            old_items = [review(1), review(2)]
            prepare_exchange(path, old_items, max_reviews=1)
            old = request_at(path)
            current = [*old_items, review(3)]
            self.assertEqual(prepare_exchange(path, current, max_reviews=2), ({}, True))
            self.assertEqual(request_at(path), old)
            write_response(path, response_to(old, [[NEGATIVE]]))
            resolved, waiting = prepare_exchange(path, current, max_reviews=2)
            self.assertFalse(waiting)
            self.assertEqual(set(resolved['private-product']), {'private-review-1'})

    def test_local_only_retires_pending_aliases_and_preserves_accepted_evidence(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            path = Path(directory)
            first, pending = review(1), review(2)
            prepare_exchange(path, [first])
            write_response(path, response_to(request_at(path), [[NEGATIVE]]))
            accepted, waiting = prepare_exchange(path, [first])
            self.assertFalse(waiting)

            self.assertEqual(prepare_exchange(path, [first, pending]), (accepted, True))
            old_request = request_at(path)
            write_response(path, response_to(old_request, [[NEGATIVE]]))
            local_only = [dict(item, exportable=False) for item in [first, pending]]
            self.assertEqual(prepare_exchange(path, local_only), (accepted, False))
            self.assertFalse((path / 'claude-input.json').exists())
            self.assertTrue((path / 'claude-output.json').is_file())
            self.assertEqual(prepare_exchange(path, local_only), (accepted, False))

    def test_cache_only_does_not_create_files_or_consume_pending_reply(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            exchange = Path(directory) / 'exchange'
            items = [review(1)]
            self.assertEqual(prepare_exchange(exchange, items, cache_only=True), ({}, False))
            self.assertFalse(exchange.exists())

            self.assertEqual(prepare_exchange(exchange, items), ({}, True))
            old = request_at(exchange)
            write_response(exchange, response_to(old, [[NEGATIVE]]))
            lookup_only = [dict(items[0], exportable=False)]
            self.assertEqual(prepare_exchange(exchange, lookup_only, cache_only=True), ({}, False))
            self.assertEqual(request_at(exchange), old)

            accepted, waiting = prepare_exchange(exchange, items)
            self.assertFalse(waiting)
            self.assertEqual(accepted['private-product']['private-review-1']['events'], [NEGATIVE])
            self.assertEqual(prepare_exchange(exchange, lookup_only, cache_only=True), (accepted, False))


if __name__ == '__main__':
    unittest.main()
