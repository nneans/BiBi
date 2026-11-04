"""Prepare/train the shared LoRA and two heads (aspect detection, per-aspect sentiment).

Use --help for commands. Training reports loss only; held-out scores come from cv.py.
"""
import argparse
import hashlib
import json
from pathlib import Path
import time
from collections import Counter

from bibi_reviews.cpu import pin_to_efficiency_cores
pin_to_efficiency_cores()

from bibi_reviews.joint_data import normalize_aspect_rows, prepare_aspect_gold, supervision_counts  # noqa: E402
from bibi_reviews.joint_lora import JointModel  # noqa: E402
from bibi_reviews.paths import BACKBONE_ENCODER  # noqa: E402
from bibi_reviews.aspect_schema import aspect_profile  # noqa: E402


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line.strip()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    prepare = commands.add_parser('prepare', help='Export existing project gold as masked per-aspect targets + audit')
    prepare.add_argument('--output', type=Path, required=True)
    prepare.add_argument('--supplement', type=Path, help='Additional confirmed canonical JSONL, e.g. checked negative cells')
    prepare.add_argument('--assume-complete', action='store_true',
                         help='Treat every finished gold review as exhaustively labelled: unlabelled aspects become negatives')
    train = commands.add_parser('train', help='Train a NEW joint model on supplied training JSONL')
    train.add_argument('--data', type=Path, required=True)
    train.add_argument('--output', type=Path, required=True)
    train.add_argument('--base', type=Path, default=BACKBONE_ENCODER)
    train.add_argument('--aspect-threshold', type=float, default=.5)
    train.add_argument('--sentiment-threshold', type=float, default=.5, help='Below this score, output REVIEW, not NONE')
    train.add_argument('--balance-aspects', action='store_true', help='Weight sparse positive aspect labels from training data only (cap 20)')
    train.add_argument('--epochs', type=int, default=3)
    train.add_argument('--batch-size', type=int, default=16)
    train.add_argument('--lr', type=float, default=3e-4)
    train.add_argument('--seed', type=int, default=20261029)
    train.add_argument('--device', default=None)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output already exists; choose a new version/path')
    profile = aspect_profile()
    labels = [a['code'] for a in profile['aspects']]
    if args.command == 'prepare':
        audit_path = args.output.with_suffix('.audit.json')
        if audit_path.exists():
            parser.error('Audit output already exists; choose a new output path')
        rows, audit = prepare_aspect_gold(assume_complete=args.assume_complete)
        if args.supplement:
            rows += read_jsonl(args.supplement)
        normalized = normalize_aspect_rows(rows, labels)
        audit['units'] = len(rows)
        audit['supervision'] = supervision_counts(normalized, len(labels))
        audit['schema'] = profile
        audit['missing_negative_supervision'] = [a for a, n in zip(labels, audit['supervision']['aspect_negative_counts']) if not n]
        audit['source_gold_provenance'] = 'Existing project-approved gold; original label_source/user_check_ids retained'
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
        audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({'rows': len(rows), 'output': str(args.output), 'audit': str(audit_path)}, ensure_ascii=False))
        return
    started = time.perf_counter()
    rows = normalize_aspect_rows(read_jsonl(args.data), labels)
    if not 0 <= args.aspect_threshold <= 1 or not 0 <= args.sentiment_threshold <= 1:
        parser.error('Prediction thresholds must be between 0 and 1')
    support = supervision_counts(rows, len(labels))
    if not any(support['aspect_negative_counts']):
        parser.error('Data has no verified negative aspect cells. Missing labels stay unknown; '
                     'add confirmed known_aspects negatives (or prepare --assume-complete) before training.')
    model = JointModel.create(args.base, labels, seed=args.seed, device=args.device)
    model.info['aspect_threshold'] = args.aspect_threshold
    model.info['sentiment_threshold'] = args.sentiment_threshold
    history = model.fit(rows, epochs=args.epochs, batch_size=args.batch_size, lr=args.lr, seed=args.seed,
                        balance_aspects=args.balance_aspects)
    training = {'data_sha256': hashlib.sha256(args.data.read_bytes()).hexdigest(),
                'schema_id': model.info['schema']['id'],
                'epochs': args.epochs, 'lr': args.lr, 'batch_size': args.batch_size, 'seed': args.seed,
                'balance_aspects': args.balance_aspects, 'sampling': 'shuffled-observed-aspect-rows',
                'units': len(rows), 'supervision_sources': dict(Counter(r.get('aspect_source') for r in rows)),
                'history': history, 'seconds': time.perf_counter() - started}
    model.save(args.output, training)
    print(f'Saved joint model: {args.output}', flush=True)


if __name__ == '__main__':
    main()
