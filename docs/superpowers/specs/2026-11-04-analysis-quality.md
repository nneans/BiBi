# Analysis quality and complaint overview

User approved proceeding from the 2026-11-04 review.

- Fix recent complaint prevalence using purchases with reviews in each comparison period; count a purchase once per period and a complaint only if mentioned in that period. Repeated purchases across periods invalidate the independent test: show descriptive changes and mark the test unavailable. Use Fisher exact plus existing per-product BH only for disjoint nonempty comparison sets. Never claim guaranteed individual false-positive rates.
- Use consecutive calendar months, including empty months. Mark the last observed month as potentially partial and the period anchor as the product observation end.
- Fix F1 for missed supported classes to zero; regenerate derived CV summaries from saved counts without training.
- Report distinct latest human answers, preserve their history and avoid manufacturing labels.
- Reuse saved unit predictions and groups to export a product/aspect complaint table, recent change, high-rating complaints, monthly counts, linked-review transitions and original evidence. Include denominator, coverage and unvalidated model status. Keep predictions and old reports intact.
- No new runtime dependency, model retraining, remote push, or review claims from unverified labels. No analysis for products without predictions.

## Verification record

- Baseline: 61 tests passed.
- Period integration regression and F1 regressions failed on original code, passed after correction.
- New exporter integration tests cover provenance, missing source links, empty output tables and preservation of original predictions.
- Full command: `python -m pytest tests 3_kcelectra/test_rtd_core.py -q`: 76 passed.
- Actual output checks: 13 aspects; 539-product coverage with one model result; 3,192 negative opinion evidence rows; 286 monthly rows. Recent/earlier denominators 456/8,937 overlap in 86 purchase groups; all independent tests withheld.
- Historical balanced 10/20-epoch macro F1 cannot be reconstructed because per-aspect counts were not saved; retained and explicitly excluded from corrected macro comparison.
- HTML content and escaping verified by automated checks; browser visual inspection unavailable because local browser access is disabled in Work settings.
- No retraining, new predictions, human label completion, remote push or merge.

- Independent final review: one Important full-text provenance defect reproduced and fixed with a failing regression followed by green tests; no remaining Critical/Important or Minor findings.
- Final suite: 76 passed in 50.74 seconds. Final output/source hashes reconciled.
- Git commit was not created because the local repository has no author identity configured. No identity was invented and no shared/global setting was changed. All task edits are staged and a portable patch is supplied.
