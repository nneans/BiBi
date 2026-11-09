"""Full run on a shared 12 GB GPU: stage classifier/KURE separately, with calibrated FP16 embeddings.

Deployment profile: CUDA cap 14%, padded-token budget 8192; see results/7110934fbf36/kure-calibration.json.
For an unconstrained device, analyze_product.py remains the regular entry point.
"""
import argparse
from pathlib import Path
import traceback

import numpy as np
import torch

import analyze_product as analysis
from bibi_reviews.paths import BACKBONE_ENCODER, JOINT_MODEL, KURE_V1


def main(model_path=JOINT_MODEL, *, output=None, base_dir=BACKBONE_ENCODER):
    torch.cuda.set_per_process_memory_fraction(.14, 0)
    classifier = analysis.JointModel.load(model_path, base_dir=base_dir, device='cpu')
    analysis.RESULTS_ROOT = output if output is not None else analysis.OUT / 'results' / classifier.checkpoint_id[:12]

    class StagedKURE(analysis.SentenceTransformer):
        def encode(self, sentences, **kwargs):
            if classifier.device.type == 'cuda':
                classifier.cpu()
                torch.cuda.empty_cache()
            self.to('cuda')
            result = np.empty((len(sentences), 1024), dtype=np.float32)
            if not sentences:
                return result
            tokenized = self.tokenizer(sentences, padding=False, truncation=True,
                                       max_length=self.max_seq_length)['input_ids']
            lengths = [len(ids) for ids in tokenized]
            order = sorted(range(len(sentences)), key=lengths.__getitem__, reverse=True)
            start = 0
            while start < len(order):
                size = min(64, max(1, 8192 // lengths[order[start]]))
                indices = order[start:start + size]
                kwargs['batch_size'] = len(indices)
                result[indices] = super().encode([sentences[i] for i in indices], **kwargs)
                start += len(indices)
            assert classifier.device.type == 'cpu' and self.device.type == 'cuda'
            assert result.shape == (len(sentences), 1024) and np.isfinite(result).all()
            return result

    embedder = StagedKURE(str(KURE_V1), device='cpu', local_files_only=True).half()
    failures = []
    for product, metadata in analysis.catalogue().items():
        try:
            if analysis.completed_result(analysis.RESULTS_ROOT / product, classifier.checkpoint_id,
                                         metadata['reviews']):
                print(f'skip completed {product}', flush=True)
                continue
            embedder.cpu()
            torch.cuda.empty_cache()
            classifier.to('cuda')
            analysis.main(product, classifier, embedder)
        except Exception:
            traceback.print_exc()
            print(f'error {product}', flush=True)
            failures.append(product)
    if failures:
        raise SystemExit(f'Incomplete products: {failures}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, default=JOINT_MODEL)
    parser.add_argument('--backbone', type=Path, default=BACKBONE_ENCODER)
    parser.add_argument('--output', type=Path, help='Separate run directory; defaults to the checkpoint prefix')
    args = parser.parse_args()
    main(args.model, output=args.output, base_dir=args.backbone)
