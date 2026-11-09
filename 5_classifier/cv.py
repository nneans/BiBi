"""Held-out scores of the shared LoRA model: K folds split by review, each fold trained from scratch.

Scores (on held-out units, known cells only):
  aspect      detection precision/recall/F1 per aspect and micro, at the model's aspect threshold
  sentiment   per-aspect sentiment accuracy on gold-mentioned aspects with a gold sentiment (argmax, no threshold)
  opinion     end-to-end (aspect, sentiment) pairs as the analysis assigns them (supported aspects, REVIEW below
              the sentiment threshold) against the gold pairs
Usage: python 5_classifier/cv.py --data 5_classifier/data/gold-units.jsonl --output 5_classifier/results/cv/<name>.json [--epochs 20 40 ...] [--balance-aspects]
Ablations: --base <encoder dir> (e.g. original KcELECTRA), --no-lora (frozen backbone, heads only).
"""
import argparse
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

from bibi_reviews.cpu import pin_to_efficiency_cores
pin_to_efficiency_cores()

from bibi_reviews.aspect_schema import aspect_profile  # noqa: E402
from bibi_reviews.joint_data import normalize_aspect_rows  # noqa: E402
from bibi_reviews.joint_inference import annotate_units  # noqa: E402
from bibi_reviews.joint_lora import JointModel  # noqa: E402
from bibi_reviews.paths import BACKBONE_ENCODER  # noqa: E402


def folds_by_review(rows, k, seed):
    reviews = sorted({r['review_id'] for r in rows})
    random.Random(seed).shuffle(reviews)
    fold_of = {rid: i % k for i, rid in enumerate(reviews)}
    return [[r for r in rows if fold_of[r['review_id']] == i] for i in range(k)]


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p and r else (0. if p is not None and r is not None else None)
    return {'precision': p, 'recall': r, 'f1': f, 'tp': tp, 'fp': fp, 'fn': fn}


def score(test, predicted, labels):
    aspect = defaultdict(Counter)
    sentiment = Counter()
    opinion = Counter()
    for gold, pred in zip(test, predicted):
        for j, a in enumerate(labels):
            if not gold['aspect_mask'][j]:
                continue
            truth, said = bool(gold['aspect_target'][j]), pred['aspect_scores'][a] >= pred['threshold']
            aspect[a]['tp' if truth and said else 'fp' if said else 'fn' if truth else 'tn'] += 1
            if truth and gold['aspect_sentiment_target'][j] != -100:
                scores = pred['aspect_sentiment_scores'][a]
                sentiment['right' if max(scores, key=scores.get) == gold['aspect_sentiments'][a] else 'wrong'] += 1
        truth = {(a, s) for a, s in gold['aspect_sentiments'].items()}
        said = {(a, s) for a, s in pred['aspect_sentiments'].items()
                if gold['aspect_mask'][labels.index(a)]}
        opinion['tp'] += len(truth & said)
        opinion['fp'] += len(said - truth)
        opinion['fn'] += len(truth - said)
    return aspect, sentiment, opinion


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--folds', type=int, default=5)
    parser.add_argument('--epochs', type=int, nargs='+', default=[3])
    parser.add_argument('--balance-aspects', action='store_true')
    parser.add_argument('--batch-size', type=int, default=16)
    parser.add_argument('--lr', type=float, default=3e-4)
    parser.add_argument('--seed', type=int, default=20261029)
    parser.add_argument('--device', default=None)
    parser.add_argument('--base', type=Path, default=BACKBONE_ENCODER)
    parser.add_argument('--no-lora', action='store_true', help='Train the heads only on the frozen backbone')
    args = parser.parse_args()
    labels = [a['code'] for a in aspect_profile()['aspects']]
    raw = [json.loads(line) for line in args.data.read_text(encoding='utf-8').splitlines() if line.strip()]
    rows = normalize_aspect_rows(raw, labels)
    folds = folds_by_review(rows, args.folds, args.seed)
    report = {'data': str(args.data), 'units': len(rows), 'reviews': len({r['review_id'] for r in rows}),
              'folds': args.folds, 'split': 'by review_id', 'balance_aspects': args.balance_aspects,
              'batch_size': args.batch_size, 'lr': args.lr, 'seed': args.seed,
              'base': str(args.base), 'lora': not args.no_lora, 'runs': {}}
    for epochs in args.epochs:
        aspect, sentiment, opinion = defaultdict(Counter), Counter(), Counter()
        per_fold = []
        for i, test in enumerate(folds):
            train = [r for j, fold in enumerate(folds) if j != i for r in fold]
            model = JointModel.create(args.base, aspect_labels=labels, seed=args.seed, device=args.device,
                                      lora=not args.no_lora)
            model.fit(train, epochs=epochs, batch_size=args.batch_size, lr=args.lr, seed=args.seed,
                      balance_aspects=args.balance_aspects)
            model.checkpoint_id = f'cv-fold-{i}'
            predicted = [{**p, 'threshold': model.info['aspect_threshold']} for p in annotate_units(test, model)]
            a, s, o = score(test, predicted, labels)
            for name, counts in a.items():
                aspect[name].update(counts)
            sentiment.update(s)
            opinion.update(o)
            fold_total = sum(a.values(), Counter())
            per_fold.append({'aspect_micro': prf(fold_total['tp'], fold_total['fp'], fold_total['fn']),
                             'sentiment_accuracy': s['right'] / max(sum(s.values()), 1),
                             'opinion': prf(o['tp'], o['fp'], o['fn'])})
            print(json.dumps({'epochs': epochs, 'fold': i, 'opinion': dict(o)}), flush=True)
        total = sum((aspect[a] for a in labels), Counter())
        per_aspect = {a: prf(aspect[a]['tp'], aspect[a]['fp'], aspect[a]['fn']) for a in labels}
        f1s = [v['f1'] for v in per_aspect.values() if v['f1'] is not None]
        report['runs'][str(epochs)] = {
            'aspect_micro': prf(total['tp'], total['fp'], total['fn']),
            'aspect_macro_f1': sum(f1s) / len(f1s) if f1s else None,
            'aspect': per_aspect,
            'sentiment_accuracy': sentiment['right'] / max(sum(sentiment.values()), 1),
            'sentiment_cells': sum(sentiment.values()),
            'opinion': prf(opinion['tp'], opinion['fp'], opinion['fn']),
            'folds': per_fold}
        print(json.dumps({'epochs': epochs, **{k: v for k, v in report['runs'][str(epochs)].items() if k not in ('aspect', 'folds')}}), flush=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'wrote {args.output}')


if __name__ == '__main__':
    main()
