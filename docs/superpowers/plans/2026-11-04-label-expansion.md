# Label Expansion Plan

**Goal:** 3,000 new real review units, independently AI reviewed, with protected evaluation data and auditable training output.
**Spec:** ../specs/2026-11-04-label-expansion.md

1. Test candidate/merge invariants (deduplication, held-out exclusion, source spans, human-vs-AI provenance).
2. Build deterministic stratified candidates with Kiwi and existing canonical source data.
3. Split annotation into three disjoint 1,000-unit files; independent agents draft explicit aspect/sentiment judgments.
4. Rotate files to different agents for semantic review; retain original drafts and reviewer corrections, leave uncertain cases masked.
5. Validate exact source alignment and schema; create 3,000-unit supplement and combined training file/audit.
6. Run tests and audit checks; report distribution and limits without claiming measured performance gains.

Completed: all3,000 semantically drafted and independently reviewed;32 fully unresolved excluded;2,968 supplement +530 original =3,498 training units across296 additional products. Review corrections/unknown-mask changes154;48 retained partially uncertain. All82 tests pass; actual merge validated source/full text/spans/IDs, schema and source hashes. Base label values unchanged. No retraining or remote publication.

Final code-review fixes: truthful base/supplement/combined test-text overlap counts (inherited23 types /49 base rows /38 test rows) and correct draft/final unknown-mask comparison; both covered by RED→GREEN regressions. Models/gold source/test sheet remain intact. Local changes remain uncommitted because author identity is not configured.
