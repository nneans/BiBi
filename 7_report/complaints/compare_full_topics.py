"""Compare saved NEG topics by identical source units, including cross-aspect moves and unclustered buckets."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
from itertools import zip_longest
import json
from pathlib import Path
import re

from bibi_reviews import paths
from compare_full_predictions import sha, write_csv, write_json

NO_NEG = 'NO_NEG'
EDGE_TRANSITIONS = ['same_aspect_units', 'reassigned_units', 'source_removed_target_retained_units',
                    'source_retained_target_added_units', 'both_aspects_retained_units', 'no_negative_endpoint_units']


def topic_nodes(report, side, label='NEG'):
    nodes = {}
    for bucket in report['buckets'].values():
        if bucket['label'] != label:
            continue
        for group in bucket['groups']:
            topic = group['topic']
            status = ('clustered' if topic >= 0 else 'insufficient_data'
                      if bucket['clustering_status'] == 'insufficient_data' else 'noise')
            key = (bucket['aspect'], status, topic)
            if key in nodes or topic < -1:
                raise ValueError('Invalid reported topic identity')
            nodes[key] = {
                'node_id': f"{side}:{report['product_id']}:{key[0]}:{label}:{status}:{topic}",
                'side': side, 'product_id': report['product_id'], 'product_name': report['product_name'],
                'aspect': key[0], 'sentiment': label, 'topic': topic, 'group_status': status,
                'keywords': json.dumps(group['keywords'], ensure_ascii=False),
                'representative': json.dumps(group['representative'], ensure_ascii=False),
                'top_texts': json.dumps(group['top_texts'], ensure_ascii=False),
                'peer_same_aspect_negative_units': 0, 'peer_other_aspect_negative_units': 0,
                'peer_no_negative_units': 0, 'peer_fully_unassigned_units': 0,
                '_expected': group, '_units': set(), '_voices': set(), '_reviews': set(), '_texts': set(),
            }
    return nodes


def compare_product(old_report, new_report, old_rows, new_rows, labels):
    for key in ['product_id', 'reviews', 'voices', 'units']:
        if old_report[key] != new_report[key]:
            raise ValueError(f'Product alignment mismatch: {key}')
    product = old_report['product_id']
    nodes = {'old': topic_nodes(old_report, 'old'), 'new': topic_nodes(new_report, 'new')}
    positive_nodes = {'old': topic_nodes(old_report, 'old', 'POS'), 'new': topic_nodes(new_report, 'new', 'POS')}
    by_id = {n['node_id']: n for side in nodes.values() for n in side.values()}
    edges, seen = {}, set()
    negative_ids = {s: set() for s in nodes}
    negative_voices = {s: set() for s in nodes}
    negative_reviews = {s: set() for s in nodes}
    metrics = Counter(reviews=old_report['reviews'], purchases=old_report['voices'], units=0, changed_units=0,
                      units_with_negative_aspect_reassignment=0)
    identity_fields = ['unit_id', 'product_id', 'review_id', 'voice', 'month', 'unit', 'start', 'end',
                       'analysis_text', 'review_text', 'offset_basis']
    for line_number, pair in enumerate(zip_longest(old_rows, new_rows), 1):
        before, after = pair
        if (before is None or after is None or any(before.get(k) != after.get(k) for k in identity_fields)
                or before['product_id'] != product or before['unit_id'] in seen):
            raise ValueError(f'Unit alignment mismatch: {product}, line {line_number}')
        text, start, end = before['analysis_text'], before['start'], before['end']
        if before['offset_basis'] != 'analysis_text' or not 0 <= start < end <= len(text) or text[start:end] != before['unit']:
            raise ValueError('Unit source alignment/span mismatch')
        seen.add(before['unit_id'])
        metrics['units'] += 1
        metrics['changed_units'] += before['aspect_sentiments'] != after['aspect_sentiments']
        selected = {}
        for side, row, peer, report in [('old', before, after, old_report), ('new', after, before, new_report)]:
            if row['checkpoint_id'] != report['joint_model']['checkpoint_id']:
                raise ValueError('Unit checkpoint mismatch')
            if not set(row['aspect_sentiments']) <= set(labels):
                raise ValueError('Unknown aspect in source predictions')
            if not set(row['aspect_sentiments'].values()) <= {'POS', 'NEG', 'NEUTRAL', 'NONE', 'MIXED', 'REVIEW'}:
                raise ValueError('Unknown sentiment in source predictions')
            grouped = {a for a, s in row['aspect_sentiments'].items() if s in {'POS', 'NEG'}}
            if set(row['groups']) != grouped or set(row['group_status']) != grouped:
                raise ValueError('Unexpected source group membership keys')
            selected[side] = []
            for aspect, sentiment in row['aspect_sentiments'].items():
                if sentiment not in {'NEG', 'POS'}:
                    continue
                key = (aspect, row['group_status'].get(aspect), row['groups'].get(aspect))
                source_nodes = nodes[side] if sentiment == 'NEG' else positive_nodes[side]
                if key not in source_nodes:
                    raise ValueError('Group membership is missing from report')
                node = source_nodes[key]
                node['_units'].add(row['unit_id'])
                node['_voices'].add(row['voice'])
                node['_reviews'].add(row['review_id'])
                node['_texts'].add(re.sub(r'\s+', ' ', row['unit']).strip())
                if sentiment != 'NEG':
                    continue
                selected[side].append(node['node_id'])
                peer_opinions = peer['aspect_sentiments']
                origin = ('same_aspect' if peer_opinions.get(aspect) == 'NEG'
                          else 'other_aspect' if 'NEG' in peer_opinions.values() else 'no')
                node[f'peer_{origin}_negative_units'] += 1
                node['peer_fully_unassigned_units'] += not peer_opinions
            if selected[side]:
                negative_ids[side].add(row['unit_id'])
                negative_voices[side].add(row['voice'])
                negative_reviews[side].add(row['review_id'])
        if not selected['old'] and not selected['new']:
            continue
        reassigned = False
        for old_id in selected['old'] or [NO_NEG]:
            for new_id in selected['new'] or [NO_NEG]:
                key = (old_id, new_id)
                example = {'product_id': product, 'old_node': old_id, 'new_node': new_id,
                           'unit_line': line_number, 'unit_id': before['unit_id'], 'review_id': before['review_id'],
                           'voice': before['voice'], 'unit': before['unit'],
                           'old_opinions': before['aspect_sentiments'], 'new_opinions': after['aspect_sentiments']}
                edge = edges.setdefault(key, {'shared_units': 0, '_voices': set(), '_example': example,
                    '_transitions': dict.fromkeys(EDGE_TRANSITIONS, 0), '_reassigned_voices': set(), '_reassigned_example': None})
                edge['shared_units'] += 1
                edge['_voices'].add(before['voice'])
                a, b = by_id.get(old_id), by_id.get(new_id)
                if not a or not b:
                    transition = 'no_negative_endpoint_units'
                elif a['aspect'] == b['aspect']:
                    transition = 'same_aspect_units'
                else:
                    removed = after['aspect_sentiments'].get(a['aspect']) != 'NEG'
                    added = before['aspect_sentiments'].get(b['aspect']) != 'NEG'
                    transition = ('reassigned_units' if removed and added
                                  else 'source_removed_target_retained_units' if removed
                                  else 'source_retained_target_added_units' if added else 'both_aspects_retained_units')
                edge['_transitions'][transition] += 1
                if transition == 'reassigned_units':
                    reassigned = True
                    edge['_reassigned_voices'].add(before['voice'])
                    if edge['_reassigned_example'] is None:
                        edge['_reassigned_example'] = example
        metrics['units_with_negative_aspect_reassignment'] += reassigned
    if metrics['units'] != old_report['units']:
        raise ValueError('Paired unit coverage mismatch')
    public_nodes = []
    validated_nodes = list(by_id.values()) + [n for side in positive_nodes.values() for n in side.values()]
    for node in validated_nodes:
        expected = node['_expected']
        actual = (len(node['_units']), len(node['_voices']), len(node['_texts']))
        if actual != (expected['units'], expected['voices'], expected['unique_texts']):
            raise ValueError(f"Reported group membership counts mismatch: {node['node_id']}")
        if node['sentiment'] != 'NEG':
            continue
        assert sum(node[f'peer_{origin}_negative_units'] for origin in ['same_aspect', 'other_aspect', 'no']) == actual[0]
        assert node['peer_fully_unassigned_units'] <= node['peer_no_negative_units']
        public_nodes.append({**{k: v for k, v in node.items() if not k.startswith('_')},
                             'units': actual[0], 'purchases': actual[1], 'reviews': len(node['_reviews']), 'unique_texts': actual[2]})
    public_edges, examples, reassignment_examples = [], [], []
    for (old_id, new_id), edge in sorted(edges.items()):
        a, b = by_id.get(old_id), by_id.get(new_id)
        shared = edge['shared_units']
        assert sum(edge['_transitions'].values()) == shared
        if a and b:
            assert shared == len(a['_units'] & b['_units'])
            purchase_intersection = len(a['_voices'] & b['_voices'])
            unit_jaccard = shared / len(a['_units'] | b['_units'])
            purchase_jaccard = purchase_intersection / len(a['_voices'] | b['_voices'])
        else:
            node, peer = (b, 'old') if b else (a, 'new')
            assert shared == len(node['_units'] - negative_ids[peer])
            purchase_intersection = unit_jaccard = purchase_jaccard = None
        public_edges.append({
            'product_id': product, 'product_name': old_report['product_name'], 'old_node': old_id, 'new_node': new_id,
            'old_aspect': a['aspect'] if a else NO_NEG, 'new_aspect': b['aspect'] if b else NO_NEG,
            'old_status': a['group_status'] if a else NO_NEG, 'new_status': b['group_status'] if b else NO_NEG,
            'old_topic': a['topic'] if a else None, 'new_topic': b['topic'] if b else None,
            'shared_units': shared, 'shared_unit_purchases': len(edge['_voices']),
            **edge['_transitions'], 'reassigned_purchases': len(edge['_reassigned_voices']),
            'old_group_units': len(a['_units']) if a else None, 'new_group_units': len(b['_units']) if b else None,
            'old_group_purchases': len(a['_voices']) if a else None, 'new_group_purchases': len(b['_voices']) if b else None,
            'old_unit_coverage': shared / len(a['_units']) if a else None,
            'new_unit_coverage': shared / len(b['_units']) if b else None,
            'unit_jaccard': unit_jaccard, 'purchase_intersection': purchase_intersection, 'purchase_jaccard': purchase_jaccard,
            'example_unit_id': edge['_example']['unit_id'], 'example_review_id': edge['_example']['review_id'],
        })
        examples.append(edge['_example'])
        if edge['_reassigned_example'] is not None:
            reassignment_examples.append(edge['_reassigned_example'])
    aspect_rows = []
    for aspect in labels:
        row = {'product_id': product, 'product_name': old_report['product_name'], 'aspect': aspect, 'purchases': old_report['voices']}
        for side in nodes:
            selected = [n for n in nodes[side].values() if n['aspect'] == aspect]
            row[f'{side}_negative_units'] = sum(len(n['_units']) for n in selected)
            row[f'{side}_negative_purchases'] = len(set().union(*(n['_voices'] for n in selected)))
            for status in ['clustered', 'noise', 'insufficient_data']:
                subset = [n for n in selected if n['group_status'] == status]
                row[f'{side}_{status}_groups'] = len(subset)
                row[f'{side}_{status}_units'] = sum(len(n['_units']) for n in subset)
        aspect_rows.append(row)
    for side in nodes:
        metrics[f'{side}_positive_opinion_units'] = sum(len(n['_units']) for n in positive_nodes[side].values())
        metrics[f'{side}_negative_units'] = len(negative_ids[side])
        metrics[f'{side}_negative_purchases'] = len(negative_voices[side])
        metrics[f'{side}_negative_reviews'] = len(negative_reviews[side])
        metrics[f'{side}_negative_opinion_units'] = sum(n['units'] for n in public_nodes if n['side'] == side)
        for status in ['clustered', 'noise', 'insufficient_data']:
            subset = [n for n in public_nodes if n['side'] == side and n['group_status'] == status]
            metrics[f'{side}_{status}_negative_groups'] = len(subset)
            metrics[f'{side}_{status}_negative_units'] = sum(n['units'] for n in subset)
    return {'nodes': public_nodes, 'edges': public_edges, 'examples': examples, 'reassignment_examples': reassignment_examples,
            'product_aspects': aspect_rows, 'metrics': dict(metrics)}


def read_rows(path, digest):
    with path.open('rb') as stream:
        for line in stream:
            digest.update(line)
            if line.strip():
                yield json.loads(line)


def main(old_root, new_root, output):
    import csv
    from bibi_reviews.cpu import pin_to_efficiency_cores
    pin_to_efficiency_cores()
    if (output / 'summary.json').exists():
        raise FileExistsError('Comparison already complete; use a new output directory')
    output.mkdir(parents=True, exist_ok=True)
    old_manifest = json.loads((old_root / 'run.json').read_text(encoding='utf-8'))
    if old_manifest.get('analysis_exit_code') != 0 or old_manifest.get('completed_products') != 539:
        raise ValueError('Full baseline execution is incomplete')
    for name, digest in old_manifest['sources_sha256'].items():
        if sha(paths.ROOT / name) != digest:
            raise ValueError(f'Frozen baseline input changed: {name}')
    expanded_export = paths.REPORT / 'complaints/results/2026-11-04-expanded'
    expanded_manifest = json.loads((expanded_export / 'summary.json').read_text(encoding='utf-8'))
    expected = {Path(r['report']).parent.name: r for r in expanded_manifest['sources']}
    def table(path):
        with path.open(encoding='utf-8-sig', newline='') as stream:
            return list(csv.DictReader(stream))
    expanded_counts = {(r['product_id'], r['aspect']): r for r in table(expanded_export / 'aspects.csv')}
    previous = {(r['product_id'], r['aspect']): r for r in table(paths.REPORT / 'complaints/results/2026-11-04-model-comparison/product-aspects.csv')}
    labels = [a['code'] for a in json.loads((paths.ROOT / 'configs/aspects.json').read_text(encoding='utf-8'))['aspects']]
    all_nodes, all_edges, all_examples, all_aspects, products, provenance, replay_deltas = [], [], [], [], [], [], []
    all_reassignment_examples = []
    totals, all_named = Counter(), Counter()
    old_reports = {p.parent.name: p for p in old_root.glob('*/report.json')}
    new_reports = {p.parent.name: p for p in new_root.glob('*/report.json')}
    if set(old_reports) != set(new_reports) or set(old_reports) != set(expected):
        raise ValueError('Full product coverage mismatch')
    for index, product in enumerate(sorted(old_reports), 1):
        a_path, b_path = old_reports[product], new_reports[product]
        a, b = [json.loads(p.read_text(encoding='utf-8')) for p in [a_path, b_path]]
        if (a['joint_model']['checkpoint_id'] != old_manifest['checkpoint_id']
                or b['joint_model']['checkpoint_id'] != old_manifest['reference_checkpoint_id']
                or a['report_version'] != 4 or b['report_version'] != 4
                or sha(b_path) != expected[product]['report_sha256']):
            raise ValueError('Report checkpoint/version/hash mismatch')
        ah, bh = hashlib.sha256(), hashlib.sha256()
        result = compare_product(a, b, read_rows(a_path.with_name('units.jsonl'), ah),
                                 read_rows(b_path.with_name('units.jsonl'), bh), labels)
        if bh.hexdigest() != expected[product]['units_sha256']:
            raise ValueError('Expanded unit hash mismatch')
        for r in result['product_aspects']:
            e, p = expanded_counts[product, r['aspect']], previous[product, r['aspect']]
            if r['new_negative_units'] != int(e['negative_units']) or r['new_negative_purchases'] != int(e['negative_voices']):
                raise ValueError('Expanded NEG counts differ from published export')
            replay_deltas.append({'product_id': product, 'aspect': r['aspect'],
                'previous_negative_units': int(p['old_negative_units']), 'full_negative_units': r['old_negative_units'],
                'negative_units_delta': r['old_negative_units'] - int(p['old_negative_units']),
                'previous_negative_purchases': int(p['old_negative_purchases']), 'full_negative_purchases': r['old_negative_purchases'],
                'negative_purchases_delta': r['old_negative_purchases'] - int(p['old_negative_purchases'])})
        for side, report in [('old', a), ('new', b)]:
            for bucket in report['buckets'].values():
                all_named[f"{side}_{bucket['label']}"] += sum(g['topic'] >= 0 for g in bucket['groups'])
        all_nodes.extend(result['nodes']); all_edges.extend(result['edges']); all_examples.extend(result['examples'])
        all_reassignment_examples.extend(result['reassignment_examples'])
        all_aspects.extend(result['product_aspects'])
        products.append({'product_id': product, 'product_name': a['product_name'], **result['metrics']})
        totals.update(result['metrics'])
        provenance.append({'product_id': product, 'old_units_sha256': ah.hexdigest(), 'new_units_sha256': bh.hexdigest(),
                           'old_report_sha256': sha(a_path), 'new_report_sha256': sha(b_path)})
        print(json.dumps({'completed': index, 'products': 539, 'paired_units': totals['units']}), flush=True)
    assert len(products) == 539 and totals['reviews'] == 642172 and totals['units'] == 1373045
    assert totals['new_negative_opinion_units'] == 68182 and all_named['new_NEG'] == 598 and all_named['new_POS'] == 6250
    write_csv(output / 'topics.csv', all_nodes)
    write_csv(output / 'topic-edges.csv', all_edges)
    write_csv(output / 'product-aspects.csv', all_aspects)
    write_csv(output / 'products.csv', products)
    write_csv(output / 'baseline-replay-deltas.csv', replay_deltas)
    (output / 'edge-examples.jsonl').write_bytes((''.join(json.dumps(r, ensure_ascii=False)+'\n' for r in all_examples)).encode())
    (output / 'reassignment-examples.jsonl').write_bytes((''.join(json.dumps(r, ensure_ascii=False)+'\n' for r in all_reassignment_examples)).encode())
    write_json(output / 'summary.json', {
        'generated_at': datetime.now().astimezone().isoformat(), 'products': len(products), 'totals': dict(totals),
        'all_named_groups': dict(all_named), 'topic_nodes': len(all_nodes), 'overlap_edges': len(all_edges),
        'old_results': str(old_root.relative_to(paths.ROOT)), 'new_results': str(new_root.relative_to(paths.ROOT)),
        'old_checkpoint_id': old_manifest['checkpoint_id'], 'new_checkpoint_id': old_manifest['reference_checkpoint_id'],
        'runner_sha256': sha(__file__), 'inputs': provenance,
        'baseline_replay_nonzero_aspect_deltas': sum(bool(r['negative_units_delta'] or r['negative_purchases_delta']) for r in replay_deltas),
        'all_unit_alignment_and_source_spans_verified': True, 'expanded_published_counts_verified': True,
        'human_verified': False, 'threshold_status': 'uncalibrated',
        'limitations': ['Topics are per product/aspect/NEG; topic IDs are local to each fit.',
                        'Edges require an identical unit in both endpoint nodes; semantic equivalence is not inferred.',
                        'Multi-aspect Cartesian links overlap and cannot be summed as unique reviews.',
                        'A cross-aspect link is not necessarily a move. Reassigned units require source NEG removal and target NEG addition; retained co-mentions and one-sided changes are separate.',
                        'Shared-unit purchases differ from full group purchase intersection/Jaccard.',
                        'NO_NEG means no strict NEG in that unit; it includes POS/NEUTRAL/NONE/MIXED/REVIEW and unassigned, not a positive judgment.',
                        'Noise and insufficient-data buckets are not named topics.',
                        'Group origin counts use unit-aspect memberships; purchase counts across groups overlap.',
                        'No shared-unit predecessor does not establish a genuinely new customer issue.',
                        old_manifest['reference_precision_note']],
    })


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--old', type=Path, default=paths.ANALYSIS / 'results/8b1321147cb9-full-20261105')
    parser.add_argument('--new', type=Path, default=paths.ANALYSIS / 'results/7110934fbf36')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    main(args.old.resolve(), args.new.resolve(), args.output.resolve())
