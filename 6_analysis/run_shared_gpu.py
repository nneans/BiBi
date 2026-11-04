"""Full run on a shared 12 GB GPU: stage classifier/KURE separately, with calibrated FP16 embeddings.

Deployment profile: CUDA allocator cap 14%, KURE batch 4; see results/7110934fbf36/kure-calibration.json.
For an unconstrained device, analyze_product.py remains the regular entry point.
"""
import traceback

import numpy as np
import torch

import analyze_product as analysis
from bibi_reviews.paths import JOINT_MODEL, KURE_V1


def main():
    torch.cuda.set_per_process_memory_fraction(.14, 0)
    classifier = analysis.JointModel.load(JOINT_MODEL, device='cpu')
    analysis.RESULTS_ROOT = analysis.OUT / 'results' / classifier.checkpoint_id[:12]

    class StagedKURE(analysis.SentenceTransformer):
        def encode(self, sentences, **kwargs):
            if classifier.device.type == 'cuda':
                classifier.cpu()
                torch.cuda.empty_cache()
            self.to('cuda')
            kwargs['batch_size'] = 4
            result = super().encode(sentences, **kwargs).astype(np.float32)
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
    main()
