"""Preprocessed review JSONL -> Kiwi units -> shared LoRA -> unit predictions and product totals."""
import argparse
import json
from pathlib import Path

from bibi_reviews.cpu import pin_to_efficiency_cores
pin_to_efficiency_cores()

from bibi_reviews.joint_inference import annotate_units, segment_reviews, summarize_units  # noqa: E402
from bibi_reviews.joint_lora import JointModel  # noqa: E402
from bibi_reviews.paths import BACKBONE_ENCODER, JOINT_MODEL  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, default=JOINT_MODEL)
    parser.add_argument('--input', type=Path, required=True, help='JSONL: product_id, review_id, analysis_text, optional review_text/purchase_id')
    parser.add_argument('--output', type=Path, required=True, help='NEW directory')
    parser.add_argument('--base', type=Path, default=BACKBONE_ENCODER)
    parser.add_argument('--device', default=None)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output exists; use a new directory')
    model = JointModel.load(args.model, base_dir=args.base, device=args.device)
    reviews = [json.loads(line) for line in args.input.read_text(encoding='utf-8').splitlines() if line.strip()]
    rows = annotate_units(segment_reviews(reviews), model)
    args.output.mkdir(parents=True)
    (args.output / 'units.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
    report = {'checkpoint_id': model.checkpoint_id, 'model_status': model.info['status'],
              'format': model.info['format'], 'schema': model.info.get('schema'),
              'prediction_status': 'uncalibrated', 'aspect_threshold': model.info['aspect_threshold'],
              'sentiment_threshold': model.info.get('sentiment_threshold'),
              'sentiment_count_basis': 'aspect_opinions' if model.per_aspect else 'unit_sentiment',
              'buckets': summarize_units(rows)}
    (args.output / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'{len(reviews)} reviews -> {len(rows)} units: {args.output}')


if __name__ == '__main__':
    main()
