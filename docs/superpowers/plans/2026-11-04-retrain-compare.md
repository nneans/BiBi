# Retrain and Compare Plan

Spec:../specs/2026-11-04-retrain-compare.md
1. Verify3498 training rows,source models,fingerprints,CUDA and worst-case batch memory; record frozen protocol.
2. Reuse train.py for a new60-epoch checkpoint,matching current model settings; keep original intact.
3. Independently label/review400 fixed held-out units for auxiliary13-aspect evaluation; keep human134 labels unchanged.
4. Add and test a paired evaluation script using existing inference/CV scoring; account for NONE/REVIEW,unknown masks,paired IDs and text overlap.
5. Evaluate both checkpoints on identical inputs,produce per-aspect and human negative-detection comparisons plus original evidence/predictions.
6. Validate source hashes,model artifacts,tests and independent code review; report outcome and limits.

Completed 2026-11-04: saved all60 epochs of3498-unit model in the prescribed path and evaluated both checkpoints on the same400 inputs. Human134 NEG F1 .6667 -> .7826 (9TP/7FP/2FN ->9TP/3FP/2FN); human unit agreement .7836 -> .7910. Separate AI398 pair F1 .6957 -> .8059; text-unseen360 pair F1 .6585 -> .7808. Human134 has only11 negatives. Paired human changes:10 corrected,9 regressions. No model replacement,threshold tuning,newCV or full-corpus inference.

First training process ended after46 epochs without final save. Retried from original initialization with unchanged protocol in a detached hidden process; first46 loss records matched exactly. Preserved both logs. Windows newline-only backbone differences were restored in a separate scratch folder only when exact stored SHA256 matched; original backbone and strict loading checks remained intact. Baseline checkpoint identity and400-input tokenizer equivalence were verified. Independent code review found no Critical/Important issues; all87 tests passed before final artifact validation.
