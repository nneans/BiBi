"""Frozen paired decision-policy evaluation; reuse neural outputs to isolate rule effects."""
from collections import Counter
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from bibi_reviews import paths
from bibi_reviews.decision_policy import validate_policy
from compare_models import read_jsonl, reference_rows, score_human, score_reference, sha, unit_sentiment


def binary_score(reference, predictions):
    counts = Counter(tp=0, fp=0, fn=0, tn=0)
    excluded = []
    for row in reference:
        if row['label'] == 'UNCERTAIN':
            excluded.append(row['id'])
            continue
        truth = row['label'] == 'NEG'
        said = unit_sentiment(predictions[row['id']]) == 'NEG'
        counts['tp' if truth and said else 'fp' if said else 'fn' if truth else 'tn'] += 1
    tp, fp, fn = counts['tp'], counts['fp'], counts['fn']
    return {**counts, 'scored': sum(counts.values()), 'excluded_uncertain': excluded,
            'precision': tp / (tp + fp) if tp + fp else None,
            'recall': tp / (tp + fn) if tp + fn else None,
            'f1': 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evaluation', type=Path, default=paths.CLASSIFIER / 'evaluation/2026-11-05-factual-expiry')
    folder = parser.parse_args().evaluation
    protocol = json.loads((folder / 'protocol.json').read_text(encoding='utf-8'))
    correct_factual_expiry = validate_policy(protocol['frozen_decision_policy'])
    for name, digest in protocol['frozen_files_sha256'].items():
        assert sha(folder / name) == digest, f'Frozen input changed: {name}'
    checked, draft = read_jsonl(folder / 'reference-review.jsonl'), read_jsonl(folder / 'reference-draft.jsonl')
    inputs = read_jsonl(folder / 'test-annotation.jsonl')
    ids = {r['id'] for r in inputs}
    assert len(ids) == len(inputs) == len(checked) == len(draft) == 150
    assert {r['id'] for r in checked} == {r['id'] for r in draft} == ids
    draft_map = {r['id']: r for r in draft}
    for row in checked:
        assert row['label'] in {'NEG', 'NOT_NEG', 'UNCERTAIN'} and row['human_verified'] is False
        assert row['draft_label'] == draft_map[row['id']]['label']
        assert row['changed'] == (row['label'] != row['draft_label'])
    before = {r['id']: r for r in read_jsonl(folder / 'test-predictions-before.jsonl')}
    assert set(before) == ids
    after = {key: {**correct_factual_expiry(row), 'checkpoint_id': protocol['policy_checkpoint_id'],
                   'decision_policy': protocol['frozen_decision_policy']['id']} for key, row in before.items()}
    result = {'method': 'Paired cached neural outputs + frozen inference policy; no retraining',
              'human_verified': False, 'target_sampling': protocol['purpose'],
              'reference_counts': dict(Counter(r['label'] for r in checked)),
              'draft_review_agreement': sum(not r['changed'] for r in checked) / len(checked),
              'changed_review_ids': [r['id'] for r in checked if r['changed']],
              'source_checkpoint': protocol['source_checkpoint'], 'policy_checkpoint': protocol['policy_checkpoint_id'],
              'policy': protocol['frozen_decision_policy'],
              'target': {side: binary_score(checked, pred) for side, pred in [('before', before), ('after', after)]},
              'target_changed_ids': [i for i in before if before[i]['aspect_sentiments'] != after[i]['aspect_sentiments']],
              'by_stratum': {}}
    strata = {r['id']: r['stratum'] for r in read_jsonl(folder / 'test.jsonl')}
    for stratum in sorted(set(strata.values())):
        ref = [r for r in checked if strata[r['id']] == stratum]
        result['by_stratum'][stratum] = {side: binary_score(ref, pred) for side, pred in [('before', before), ('after', after)]}
    general = paths.CLASSIFIER / 'evaluation/2026-11-04-expanded'
    raw = {r['id']: r for r in read_jsonl(general / 'comparison/predictions-expanded.jsonl')}
    corrected = {key: correct_factual_expiry(row) for key, row in raw.items()}
    answers = list({r['id']: r for r in read_jsonl(paths.GOLD_DIR / 'test-sheet/answers.jsonl')}.values())
    info = json.loads((paths.CLASSIFIER / 'models/expanded-3498-e60-20261104/joint.json').read_text(encoding='utf-8'))
    raw = {key: {**row, 'threshold': info['aspect_threshold']} for key, row in raw.items()}
    corrected = {key: {**row, 'threshold': info['aspect_threshold']} for key, row in corrected.items()}
    gold, excluded = reference_rows(read_jsonl(general / 'input.jsonl'), read_jsonl(general / 'reference-review.jsonl'), info['aspect_labels'])
    result['general_human'] = {side: score_human(answers, pred) for side, pred in [('before', raw), ('after', corrected)]}
    result['general_ai'] = {side: score_reference(gold, pred, info['aspect_labels']) for side, pred in [('before', raw), ('after', corrected)]}
    result['general_changed_ids'] = [i for i in raw if raw[i]['aspect_sentiments'] != corrected[i]['aspect_sentiments']]
    result['raw_scores_unchanged'] = all(before[i]['aspect_sentiment_scores'] == after[i]['aspect_sentiment_scores'] for i in ids)
    assert result['raw_scores_unchanged']
    result['reference_sha256'] = {name: sha(folder / name) for name in ['reference-draft.jsonl', 'reference-review.jsonl', 'protocol.json']}
    # The target is development-separated; the older general reference is a regression control, not a new test.
    result['limits'] = ['AI target labels are not human gold', 'Stratified expiry sample cannot estimate corpus error prevalence',
                        'Uncertain labels excluded explicitly', 'General reference was used previously',
                        'NONE is a rule decision, not a trained head confidence; raw scores remain unchanged']
    for name, value in [('scores.json', result), ('test-predictions-after.jsonl', list(after.values()))]:
        target = folder / name
        assert not target.exists(), f'Use a new result version: {target}'
        content = '\n'.join(json.dumps(r, ensure_ascii=False) for r in value) if isinstance(value, list) else json.dumps(value, ensure_ascii=False, indent=2)
        target.write_text(content + '\n', encoding='utf-8', newline='\n')
    print(json.dumps({k: result[k] for k in ['target', 'target_changed_ids', 'general_changed_ids', 'reference_counts']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
