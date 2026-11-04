# Retrain3498 and compare

User explicitly requested retraining3498 labels and comparing with current model.

Use same frozen backbone, architecture,seed20261029,60epochs,lr3e-4,batch16,balanced aspects,thresholds0.5. Save a new checkpoint; preserve the original. Hardware-only activation checkpointing is allowed if needed for memory and must be recorded. Do not stop other GPU jobs.

Primary comparison: same134 human-rated held-out units, negative detection precision/recall/F1 and unit POS/NEG/NONE aggregate. Human aspects are incomplete/legacy taxonomy, so do not invent fully human13-aspect F1.
Auxiliary: fully held-out400-unit fixed sheet, semantically labelled with same13 taxonomy by independent AI draft/review, preserved apart from human labels. Report AI reference F1 separately, including text-unseen subset; AI reference may share teacher bias. Freeze choices before viewing scores.
Do not mix oldCV and new direct-test scores. No automatic replacement/deployment/push.
