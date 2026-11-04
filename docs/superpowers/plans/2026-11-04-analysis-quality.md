# Analysis Quality Implementation Plan

> Use superpowers:executing-plans; user said to proceed.

**Goal:** Correct the counting and scoring defects, then deliver reproducible complaint tables from existing predictions.
**Architecture:** One small statistics module shared by live analysis and saved-result exports; preserve model and source files.
**Tech Stack:** Existing Python, scipy, pandas/pyarrow, pytest.
**Spec:** ../specs/2026-11-04-analysis-quality.md

## Global Constraints
- No new dependency, fabricated human answer, inference for missing products, or remote push.
- Keep original predictions/reports and evidence provenance.

## Review Focus
- Follow-up complaints belong to the period where they are stated.
- Same purchase in both periods prevents independent significance claims.
- Empty months and zero denominators remain visible, never converted to zero rates.
- Positive and negative labels may overlap within a purchase.
- Historical reports must not be silently presented as corrected reports.

### Task 1: Correct period counting
Files: src/bibi_reviews/complaint_stats.py, 6_analysis/analyze_product.py, tests/test_complaint_stats.py, tests/test_analyze_product.py.
Produces: period_context(reviews), complaint_counts(rows, context), per-month purchase sets.
- [x] Write failing tests for old purchase/recent follow-up, within-period deduplication, cross-period overlap, missing month, empty comparison.
- [x] Run tests: expected failures before implementation.
- [x] Implement shared calculations, version the live report and document the counting basis.
- [x] Run targeted and full tests: expected passing except explicitly reported environment skips.

### Task 2: Correct F1 and validation counts
Files: 5_classifier/cv.py, saved CV JSON, README files, tests/test_cv.py.
- [x] Test all-missed class gives F1 zero, perfect class gives one, empty class remains undefined.
- [x] Run red, fix count-based F1, run green.
- [x] Recompute only derived F1 and macro summaries from saved TP/FP/FN. Update documentation and distinct human completion count.

### Task 3: Export actionable complaint evidence
Files: 7_report/complaints/export_complaints.py, README, output tables and HTML, tests/test_complaint_export.py.
Consumes: saved units.jsonl/report.json, canonical review metadata, analysis_text purchase links.
Produces: product/aspect counts and denominators, monthly prevalence, high-star complaint evidence, observed linked-review changes, validation progress, provenance.
- [x] Write integration test with linked original/follow-up, mixed labels, no predictions and invalid provenance.
- [x] Run red, implement exporter with safe new-output writes, run green.
- [x] Export actual saved predictions and verify against their counts.
- [x] Run full suite, review diff, retain local branch and changes for user review.
