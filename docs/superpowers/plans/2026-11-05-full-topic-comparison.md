# Full baseline clustering and complaint-topic comparison

**Goal:** Regenerate the preserved baseline's full539-product clustering and compare complaint themes to the expanded checkpoint on the identical642172 reviews/1373045 units.

**Architecture:** Reuse run_shared_gpu.py with explicit model/backbone/output paths and the existing Kiwi/classifier/KURE/BERTopic definitions. Store baseline results in a new run-specific directory, retaining both previous result sets and the expanded active default. Join old/new NEG groups by unit_id, preserving aspect, topic and noise/insufficient-data states. Report overlap and cross-aspect movement; topic IDs have no cross-run meaning.

**Execution:** Inline in the existing isolated worktree; fresh independent review before publication. Existing GitHub publication authorization applies to these comparison results.

- [ ] Test and add explicit model/backbone/output selection to the existing staged runner; freeze inputs and numerical profile.
- [ ] Run full baseline clustering persistently with the same capped shared GPU and pinned embedding revision; leave other jobs running.
- [ ] Validate all539 outputs, source spans/purchase IDs and exact paired unit alignment; reconcile classification counts with the previous baseline replay.
- [ ] Test topic overlap accounting, then compare named groups/noise/insufficient data and cross-aspect complaint movement with source examples.
- [ ] Review artifacts and interpretation, publish full results and comparison to GitHub, verify remote files and LFS availability.

Comparison constraints: NEG only for complaint themes; also regenerate POS buckets through the unchanged full pipeline. Do not interpret an unmatched cluster as a genuinely new customer issue. Cluster count depends on bucket size and density; use explicit shared-unit/purchase counts and representative wording. Multi-aspect edge counts overlap; do not sum them as unique reviews. Thresholds remain uncalibrated; no human full-corpus ground truth exists.
