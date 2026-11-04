# Full baseline clustering and complaint-topic comparison

**Goal:** Regenerate the preserved baseline's full539-product clustering and compare complaint themes to the expanded checkpoint on the identical642172 reviews/1373045 units.

**Architecture:** Reuse run_shared_gpu.py with explicit model/backbone/output paths and the existing Kiwi/classifier/KURE/BERTopic definitions. Store baseline results in a new run-specific directory, retaining both previous result sets and the expanded active default. Join old/new NEG groups by unit_id, preserving aspect, topic and noise/insufficient-data states. Report overlap and cross-aspect movement; topic IDs have no cross-run meaning.

**Execution:** Inline in the existing isolated worktree; fresh independent review before publication. Existing GitHub publication authorization applies to these comparison results.

- [x] Test and add explicit model/backbone/output selection to the existing staged runner; freeze inputs and numerical profile.
- [ ] Run full baseline clustering persistently with the same capped shared GPU and pinned embedding revision; leave other jobs running.
- [ ] Validate all539 outputs, source spans/purchase IDs and exact paired unit alignment; reconcile classification counts with the previous baseline replay.
- [ ] Test topic overlap accounting, then compare named groups/noise/insufficient data and cross-aspect complaint movement with source examples.
- [ ] Review artifacts and interpretation, publish full results and comparison to GitHub, verify remote files and LFS availability.

Comparison constraints: NEG only for complaint themes; also regenerate POS buckets through the unchanged full pipeline. Do not interpret an unmatched cluster as a genuinely new customer issue. Cluster count depends on bucket size and density; use explicit shared-unit/purchase counts and representative wording. Multi-aspect edge counts overlap; do not sum them as unique reviews. Thresholds remain uncalibrated; no human full-corpus ground truth exists.

Baseline launched00:30:23KST with source/code/KURE hash freeze, compatible baseline tokenizer/backbone and an independent output directory. Existing staged-run default and explicit path selection passed RED->GREEN; full95 tests passed before launch. The run uses the same adaptive8192-token/max64 FP16 KURE profile and seed20261022. Expanded first two products originally used fixed4 batches; metadata discloses this numerical-profile caveat. Completed raw files are preuploaded to LFS while the remote branch stays unchanged until validation.

Comparison accounting passed3 focused tests (including a RED->GREEN POS membership regression), then the full98-test suite. Fresh-context review found no Critical/Important issues. Actual first product4320235869 passed paired189397-unit provenance and all POS/NEG group memberships, and all13 baseline NEG unit/purchase counts match the previous replay. Its115 old named NEG groups and75 new ones produce1152 overlapping links, including42 same-unit packaging→quality moves. Those counts are one product, not full-corpus conclusions.
