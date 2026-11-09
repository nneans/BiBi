"""Lossless policy overlay on a frozen full corpus; historical topic memberships stay historical."""
from collections import Counter, defaultdict
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from bibi_reviews import paths
from bibi_reviews.decision_policy import validate_policy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evaluation', type=Path, default=paths.CLASSIFIER / 'evaluation/2026-11-05-factual-expiry')
    parser.add_argument('--output', type=Path, default=paths.REPORT / 'complaints/results/2026-11-05-factual-expiry')
    args = parser.parse_args()
    protocol = json.loads((args.evaluation / 'protocol.json').read_text(encoding='utf-8'))
    correct_factual_expiry = validate_policy(protocol['frozen_decision_policy'])
    source = paths.ANALYSIS / 'results/7110934fbf36'
    target = args.output
    assert not target.exists(), 'Use a new result directory'
    target.mkdir(parents=True)
    started = time.time()
    products, overlays, manifests = [], [], []
    totals = Counter()
    for path in sorted(source.glob('*/units.jsonl')):
        digest = hashlib.sha256()
        counts = Counter()
        buckets = {side: defaultdict(set) for side in ['before', 'after']}
        all_reviews, all_purchases = set(), set()
        with path.open('rb') as stream:
            for line in stream:
                digest.update(line)
                row = json.loads(line)
                assert row['checkpoint_id'] == protocol['source_checkpoint']
                review, purchase = str(row['review_id']), str(row['voice'])
                all_reviews.add(review); all_purchases.add(purchase)
                counts['units'] += 1
                after = correct_factual_expiry(row)
                for side, value in [('before', row), ('after', after)]:
                    if 'NEG' in value['aspect_sentiments'].values():
                        counts[side + '_negative_units'] += 1
                        buckets[side]['negative_reviews'].add(review)
                        buckets[side]['negative_purchases'].add(purchase)
                    for aspect, sentiment in value['aspect_sentiments'].items():
                        if sentiment == 'NEG':
                            counts[f'{side}_negative_{aspect}_units'] += 1
                if after is not row:
                    counts['changed_units'] += 1
                    overlays.append({k: after[k] for k in ['unit_id', 'review_id', 'voice', 'product_id', 'unit',
                                                         'aspect_sentiments', 'model_aspect_sentiments', 'opinions', 'decision_overrides']})
        counts.update(unit_bearing_reviews=len(all_reviews), unit_bearing_purchases=len(all_purchases))
        for side in buckets:
            for key, values in buckets[side].items():
                counts[side + '_' + key] = len(values)
        counts['removed_negative_purchases'] = len(buckets['before']['negative_purchases'] - buckets['after']['negative_purchases'])
        counts['removed_negative_reviews'] = len(buckets['before']['negative_reviews'] - buckets['after']['negative_reviews'])
        totals.update(counts)
        products.append({'product_id': path.parent.name, **counts})
        manifests.append({'product_id': path.parent.name, 'sha256': digest.hexdigest()})
    assert len(products) == 539 and totals['units'] == 1373045
    historical = json.loads((paths.REPORT / 'complaints/results/2026-11-04-model-comparison/summary.json').read_text(encoding='utf-8'))['totals']
    for key in ['negative_units', 'negative_reviews', 'negative_purchases']:
        assert totals['before_' + key] == historical['new_' + key], key
    assert totals['after_negative_units'] <= totals['before_negative_units']
    assert totals['before_negative_purchases'] - totals['after_negative_purchases'] == totals['removed_negative_purchases']
    summary = {'source_checkpoint': protocol['source_checkpoint'], 'policy_checkpoint': protocol['policy_checkpoint_id'],
               'policy': protocol['frozen_decision_policy'], 'products': len(products), 'totals': dict(totals),
               'elapsed_seconds': time.time() - started, 'inputs': manifests,
               'representation': 'Frozen source units + unit_id keyed overlay; all neural scores and other fields inherited unchanged',
               'topics': 'Not reclustered after policy; historical topic counts describe pre-policy expanded checkpoint',
               'changed_units_are_not_verified_errors': True}
    summary['full_population'] = {'reviews': historical['reviews'], 'purchases': historical['purchases'],
                                  'note': 'Includes reviews with no analysis units; use these denominators for population rates'}
    for name, value in [('summary.json', summary), ('products.json', products)]:
        (target / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
    (target / 'overrides.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in overlays), encoding='utf-8', newline='\n')
    print(json.dumps({k: summary[k] for k in ['products', 'totals', 'elapsed_seconds']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
