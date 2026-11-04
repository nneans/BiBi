# Full-corpus prediction comparison

**Goal:** Compare baseline and expanded classifications on the same 539 products,642172 reviews and1373045 saved analysis units.

**Architecture:** Replay the preserved baseline with the existing loader and annotate_units, then compare by unit identity and purchase. Reuse expanded source spans and source hashes; keep the active model and all existing outputs unchanged. Topic IDs are local to each fit, so compare saved cheese-stick topic descriptions separately without treating IDs as matching topics.

**Files:** 7_report/complaints/compare_full_predictions.py; tests/test_full_prediction_comparison.py; a new results comparison directory. Per-product restart caches stay outside the repository.

- [x] Prove paired alignment, repeated-purchase counting and offsetting complaint changes with small tests.
- [x] Replay baseline on all saved units under the existing shared-GPU memory cap; verify checkpoint and input hashes.
- [x] Reconcile expanded totals against the published exporter, summarize full-corpus and product/aspect changes, and inspect changed wording.
- [x] Validate the comparison, document limits and publish the report with existing authorization.

No new training, manual ground-truth claim, default-model switch or clustering experiment is part of this comparison.

Independent review caught a restart-provenance omission: changing device could mix cached numerical profiles. Added actual device/precision/settings and inference-helper hashes to the key, a RED->GREEN cache regression and end-run frozen-code checks. The initial run was stopped after197 products; none of those caches feed the corrected run. Fresh version began23:01:42KST. Three focused tests pass; re-review found no remaining Critical/Important issues.

Completed all539 products/642172 reviews/1373045 units in1196.5seconds. Full95 tests pass, one pinned-dependency deprecation warning. Expanded all7007 product/aspect NEG counts reconcile; independent artifact review additionally reconciled mentioned purchase counts, marginals, churn, rankings, seven selected full-context cases and saved-topic narratives. Plot visually checked. Historical baseline replay differs on35/26555 unit dictionaries; all full-corpus counts use replay values, and historical-batching uncertainty is disclosed. New output sources, model IDs, script/helper hashes and file hashes are recorded; default model and existing outputs remain unchanged. Remote publication verification is the remaining step.

Publication verified at23:27KST: remote main matched efd2dc843b6ac2b5bd54ae70f9fe0677325d134b; all10 comparison files exist on GitHub and the remote summary matches539 products/642172 reviews/345014 changed units/44033 new NEG purchase groups. All10 committed files preserve their audited bytes. No required work remains.
