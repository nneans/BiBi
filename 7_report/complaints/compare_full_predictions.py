"""Replay baseline classifications on the expanded run's identical saved units; do not refit topics."""
import argparse
from collections import Counter
import csv
from datetime import datetime
import hashlib
import importlib.util
import json
from pathlib import Path
import time

from bibi_reviews import paths

ABSENT = 'ABSENT'


def compare_rows(rows, old, labels):
    if (len(rows) != len(old) or len({r['unit_id'] for r in rows}) != len(rows)
            or any(r['unit_id'] != p['unit_id'] for r, p in zip(rows, old))):
        raise ValueError('Paired unit identity mismatch')
    metrics = Counter(units=len(rows), old_negative_units=0, new_negative_units=0)
    negative = {side: {kind: set() for kind in ['reviews', 'purchases']} for side in ['old', 'new']}
    buckets = {a: {side: {'mentioned': set(), 'negative': set(), 'negative_reviews': set(),
                          'units': 0, 'negative_units': 0} for side in ['old', 'new']} for a in labels}
    transitions, examples = Counter(), Counter()
    for row, previous in zip(rows, old):
        before, after = previous['aspect_sentiments'], row['aspect_sentiments']
        if not set(before) | set(after) <= set(labels):
            raise ValueError('Unknown aspect in paired predictions')
        metrics['changed_units'] += before != after
        metrics['newly_assigned_units'] += not before and bool(after)
        metrics['newly_unassigned_units'] += bool(before) and not after
        if before != after:
            examples[row.get('unit', ''), json.dumps(before, sort_keys=True), json.dumps(after, sort_keys=True)] += 1
        for side, opinions in [('old', before), ('new', after)]:
            metrics[f'{side}_unassigned_units'] += not opinions
            if 'NEG' in opinions.values():
                metrics[f'{side}_negative_units'] += 1
                negative[side]['reviews'].add(row['review_id'])
                negative[side]['purchases'].add(row['voice'])
            for aspect, sentiment in opinions.items():
                bucket = buckets[aspect][side]
                bucket['units'] += 1
                bucket['mentioned'].add(row['voice'])
                if sentiment == 'NEG':
                    bucket['negative_units'] += 1
                    bucket['negative'].add(row['voice'])
                    bucket['negative_reviews'].add(row['review_id'])
        for aspect in labels:
            transitions[aspect, before.get(aspect, ABSENT), after.get(aspect, ABSENT)] += 1
    for side in negative:
        for kind, values in negative[side].items():
            metrics[f'{side}_negative_{kind}'] = len(values)
    metrics['added_negative_purchases'] = len(negative['new']['purchases'] - negative['old']['purchases'])
    metrics['removed_negative_purchases'] = len(negative['old']['purchases'] - negative['new']['purchases'])
    aspects = []
    for aspect, both in buckets.items():
        record = {'aspect': aspect}
        for side, bucket in both.items():
            record.update({f'{side}_units': bucket['units'], f'{side}_negative_units': bucket['negative_units'],
                           f'{side}_mentioned_purchases': len(bucket['mentioned']),
                           f'{side}_negative_purchases': len(bucket['negative']),
                           f'{side}_negative_reviews': len(bucket['negative_reviews'])})
        record.update(added_negative_purchases=len(both['new']['negative'] - both['old']['negative']),
                      removed_negative_purchases=len(both['old']['negative'] - both['new']['negative']))
        assert (record['new_negative_purchases'] - record['old_negative_purchases']
                == record['added_negative_purchases'] - record['removed_negative_purchases'])
        aspects.append(record)
    return {'metrics': dict(metrics), 'aspects': aspects,
            'transitions': [{'aspect': a, 'old': o, 'new': n, 'units': count}
                            for (a, o, n), count in sorted(transitions.items())],
            'examples': [{'unit': text, 'old': json.loads(o), 'new': json.loads(n), 'units': count}
                         for (text, o, n), count in examples.most_common(10)]}


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_bytes((json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode())
    temporary.replace(path)


def read_cache(path, provenance):
    result = json.loads(path.read_text(encoding='utf-8'))
    if result['provenance'] != provenance:
        raise ValueError('Restart cache provenance mismatch')
    return result


def write_csv(path, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: "'" + v if isinstance(v, str) and v.startswith(('=', '+', '-', '@', '\t', '\r'))
                             else v for k, v in row.items()})


def main(output, device):
    from bibi_reviews.cpu import pin_to_efficiency_cores
    pin_to_efficiency_cores()
    import torch
    from bibi_reviews.joint_inference import annotate_units
    from bibi_reviews.joint_lora import JointModel

    spec = importlib.util.spec_from_file_location('heldout_comparison', paths.CLASSIFIER / 'compare_models.py')
    heldout = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(heldout)
    source = paths.ANALYSIS / 'results/7110934fbf36'
    export = paths.REPORT / 'complaints/results/2026-11-04-expanded'
    manifest = json.loads((export / 'summary.json').read_text(encoding='utf-8'))
    expected = {Path(r['report']).parent.name: r for r in manifest['sources']}
    with (export / 'aspects.csv').open(encoding='utf-8-sig', newline='') as stream:
        published = {(r['product_id'], r['aspect']): r for r in csv.DictReader(stream)}
    if (output / 'summary.json').exists():
        raise FileExistsError('Comparison already complete; select a new output directory')
    output.mkdir(parents=True, exist_ok=True)
    runner_sha = sha(__file__)
    cache = paths.ROOT.parent / 'tmp' / ('bibi-full-comparison-' + runner_sha[:12])
    cache.mkdir(parents=True, exist_ok=True)
    info = json.loads((paths.BASELINE_JOINT_MODEL / 'joint.json').read_text(encoding='utf-8'))
    base = heldout.compatible_backbone(paths.BACKBONE_ENCODER, info['base_fingerprint'],
                                      paths.ROOT.parent / 'tmp/bibi-backbone-compat-old-20261104')
    torch.set_num_threads(4)
    if device == 'cuda':
        torch.cuda.set_per_process_memory_fraction(.14, 0)
    model = JointModel.load(paths.BASELINE_JOINT_MODEL, base_dir=base, device=device)
    assert model.checkpoint_id == '8b1321147cb923d74711ed614e87ba8d1b542832d24ff6441187611095b246e4'
    inference = {'device': str(model.device), 'cuda_memory_cap': .14 if device == 'cuda' else None,
                 'precision': 'bfloat16_autocast' if device == 'cuda' and torch.cuda.is_bf16_supported() else 'float32',
                 'max_length': model.info['max_length'], 'batch_size': 64,
                 'aspect_threshold': model.info['aspect_threshold'], 'sentiment_threshold': model.info['sentiment_threshold']}
    helpers = {str(p.relative_to(paths.ROOT)): sha(p) for p in
               [paths.ROOT / 'src/bibi_reviews/joint_inference.py', paths.ROOT / 'src/bibi_reviews/joint_lora.py']}
    labels = model.info['aspect_labels']
    assert labels == json.loads((paths.JOINT_MODEL / 'joint.json').read_text(encoding='utf-8'))['aspect_labels']
    totals, aspect_totals, transition_totals = Counter(), {a: Counter() for a in labels}, Counter()
    products, aspects, examples, inputs = [], [], [], []
    start = time.perf_counter()
    for index, report_path in enumerate(sorted(source.glob('*/report.json')), 1):
        report = json.loads(report_path.read_text(encoding='utf-8'))
        product = report['product_id']
        unit_path = report_path.with_name('units.jsonl')
        unit_sha = sha(unit_path)
        if unit_sha != expected[product]['units_sha256'] or sha(report_path) != expected[product]['report_sha256']:
            raise ValueError(f'Changed expanded input: {product}')
        key = {'runner_sha256': runner_sha, 'units_sha256': unit_sha, 'baseline_checkpoint_id': model.checkpoint_id,
               'inference': inference, 'helper_sha256': helpers}
        cached = cache / f'{product}.json'
        if cached.exists():
            result = read_cache(cached, key)
        else:
            rows = []
            with unit_path.open(encoding='utf-8') as stream:
                for line in stream:
                    row = json.loads(line)
                    if row['checkpoint_id'] != report['joint_model']['checkpoint_id'] or row['product_id'] != product:
                        raise ValueError('Expanded unit checkpoint/product mismatch')
                    rows.append({k: row[k] for k in ['unit_id', 'review_id', 'voice', 'unit', 'aspect_sentiments']})
            if len(rows) != report['units']:
                raise ValueError('Expanded unit count mismatch')
            texts = list(dict.fromkeys(r['unit'] for r in rows))
            predictions = {}
            for offset in range(0, len(texts), 4096):
                selected = texts[offset:offset + 4096]
                predicted = annotate_units([{'unit': text} for text in selected], model)
                predictions.update((text, p['aspect_sentiments']) for text, p in zip(selected, predicted))
            old = [{'unit_id': r['unit_id'], 'aspect_sentiments': predictions[r['unit']]} for r in rows]
            result = compare_rows(rows, old, labels)
            result['provenance'] = key
            result['historical_baseline'] = None
            historical = paths.ANALYSIS / 'results/8b1321147cb9' / product / 'units.jsonl'
            if historical.exists():
                previous = [json.loads(line) for line in historical.read_text(encoding='utf-8').splitlines()]
                if [r['unit_id'] for r in previous] != [r['unit_id'] for r in old]:
                    raise ValueError('Historical baseline segmentation differs')
                result['historical_baseline'] = {'units': len(old), 'changed_assignments_on_replay':
                    sum(a['aspect_sentiments'] != b['aspect_sentiments'] for a, b in zip(previous, old))}
            write_json(cached, result)
        if result['metrics']['units'] != report['units']:
            raise ValueError('Cached unit count mismatch')
        metadata = {'product_id': product, 'product_name': report['product_name'],
                    'reviews': report['reviews'], 'purchases': report['voices']}
        products.append({**metadata, **result['metrics']})
        totals.update(result['metrics'])
        totals.update(reviews=report['reviews'], purchases=report['voices'])
        for record in result['aspects']:
            a = record['aspect']
            check = published[product, a]
            if (record['new_negative_purchases'] != int(check['negative_voices'])
                    or record['new_negative_units'] != int(check['negative_units'])
                    or report['voices'] != int(check['purchases'])):
                raise ValueError('Expanded comparison differs from published exporter')
            aspects.append({**metadata, **record})
            aspect_totals[a].update({k: v for k, v in record.items() if k != 'aspect'})
        for transition in result['transitions']:
            transition_totals[transition['aspect'], transition['old'], transition['new']] += transition['units']
        examples.extend({'product_id': product, **example} for example in result['examples'])
        inputs.append({'product_id': product, **key, 'historical_baseline': result['historical_baseline']})
        print(json.dumps({'completed': index, 'products': len(expected), 'reviews': totals['reviews'],
                          'seconds': round(time.perf_counter() - start, 1)}, ensure_ascii=False), flush=True)
    assert len(products) == manifest['analysed_products'] == 539
    assert totals['units'] == 1373045 and totals['reviews'] == manifest['source_reviews'] == 642172
    assert totals['new_unassigned_units'] == 364702
    assert sum(transition_totals.values()) == totals['units'] * len(labels)
    assert sha(__file__) == runner_sha and all(sha(paths.ROOT / p) == digest for p, digest in helpers.items())
    write_csv(output / 'products.csv', products)
    write_csv(output / 'product-aspects.csv', aspects)
    aggregate = [{'aspect': a, 'purchases': totals['purchases'], **counts} for a, counts in aspect_totals.items()]
    write_csv(output / 'aspects.csv', aggregate)
    write_csv(output / 'transitions.csv', [{'aspect': a, 'old': o, 'new': n, 'units': count}
                                         for (a, o, n), count in sorted(transition_totals.items())])
    (output / 'changed-examples.jsonl').write_bytes((''.join(json.dumps(r, ensure_ascii=False) + '\n'
                                                          for r in examples)).encode())
    write_json(output / 'summary.json', {
        'generated_at': datetime.now().astimezone().isoformat(), 'products': len(products), 'totals': dict(totals),
        'baseline_checkpoint_id': model.checkpoint_id,
        'expanded_checkpoint_id': '7110934fbf36d081335781b26025ab0d1d8498ec51c677aa8568700aac3fbd85',
        'inference': inference,
        'inputs': inputs, 'seconds_this_execution': time.perf_counter() - start,
        'expanded_export_reconciled': True, 'clusters_refit': False, 'human_verified': False,
        'limitations': ['Counts describe prediction changes, not accuracy changes.',
                        'Purchase groups are derived review groups, not verified orders.',
                        'NEG excludes MIXED; unassigned is not positive.',
                        'Replay uses identical expanded unit boundaries; topic IDs are not compared.',
                        'Changed examples show each product\'s ten most frequent changed phrases.'],
    })


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--device', choices=['cuda', 'cpu'], default='cuda')
    args = parser.parse_args()
    main(args.output, args.device)
