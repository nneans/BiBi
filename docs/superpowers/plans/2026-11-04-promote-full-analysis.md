# Promote and rerun implementation plan

> **For agentic workers:** Use superpowers:executing-plans to execute in this existing isolated worktree.

**Goal:** Activate the3498-unit checkpoint, analyse642172 reviews across539 products, and publish verified results to GitHub.

**Architecture:** Reuse the existing pipeline and exporter. Keep immutable model versions and checkpoint-specific results; change the shared default path once. Use a local persistent runner for this long analysis and record source/model provenance.

**Tech Stack:** Python3.11, PyTorch, Kiwi, KURE, BERTopic, Git/LFS.

**Spec:** ../specs/2026-11-04-promote-full-analysis.md

## Constraints and review focus

- Preserve baseline model/results and fixed evaluation references.
- Retain all539 products, including tiny or empty-opinion products; no missing predictions interpreted as zero complaints.
- Preserve source text, purchase IDs, spans, report version4 and uncalibrated status.
- Use the pinned embedding revision; avoid GPU OOM and disruption of other jobs.
- Confirm complete output coverage and remote LFS objects before reporting completion.

## Tasks

- [x] Verify repository/authentication, catalogue/source counts and model fingerprints; prepare the pinned KURE cache.
- [x] Switch shared default, preserve comparison baseline and correct model-dependent report notes; run targeted tests.
- [x] Run full per-product analysis persistently, inspect failures and resume completed products safely.
- [x] Export and validate complete complaint results, source spans, model identity and coverage; update result documentation.
- [x] Review, run required checks, commit logical increments, push without force and verify remote content.

Ruling: reuse exact-text classifier scores without merging review records. Largest product had189397 units/106313 unique texts (44% repeated); all400 fixed test assignments remained identical for BOTH models after optimization, max aspect-score drift <5e-7. All89 tests passed, then independent review identified interrupted report recovery. Added atomic report writes and a truncated-report regression; also fixed the connected preview CLI's removed per_aspect attribute with a CLI regression. Focused six tests pass.

Ruling: CPU-only run stopped before any product completed. A GPU probe of64x128-token inputs used676MiB allocated/788MiB reserved under a10%-of-GPU PyTorch memory cap. Restarted at19:44KST with classifier CUDA and KURE CPU; the full source/checkpoint/run metadata are recorded in results/7110934fbf36/run.json. Other jobs were not stopped. --embedding-device is a hardware placement setting; labels, thresholds and topic definitions are unchanged.

Ruling: CPU KURE was the observed bottleneck. Calibrated CUDA FP16 against CPU FP32 on32 fixed units (minimum cosine .99999714); longest actual source3334 tokens x4 fit1377.9MiB allocated/1638MiB reserved under14% cap. Added run_shared_gpu.py to stage one model at a time, keep output vectors float32 and resume matching completed products. Hardware calibration is stored with the results. Initial staged attempt exposed BERTopic's type-name fallback for a SentenceTransformer subclass; fixed by explicitly wrapping SentenceTransformerBackend, with a RED->GREEN regression. Actual product7445648831 completed497 reviews/1096 units with real KURE/BERTopic clusters, then passed source/provenance export. Regression suite passed. Corrected full execution began20:09KST; earlier unsuccessful attempts produced no complete product outputs and their logs remain local.

Ruling: preserve completed checkpoints and improve short-text throughput with length-sorted KURE chunks bounded by8192 padded tokens/max64 texts, below the calibrated13336-token worst case. Mixed100/6000/100-token test proves per-chunk budget and original order (RED->GREEN); independent review found no Critical/Important. Largest product4320235869 completed83185 reviews/189397 units before handover at20:32. New profile passed actual product4483859229 (475 reviews/1089 units) and CPU FP32 calibration(min cosine .99999785). Regression suite passed after the change. Resumed at20:35KST; fixed4 and adaptive execution segments are recorded separately. Completed outputs are preuploaded to Git LFS without updating the remote branch until full validation.

Full analysis completed22:09KST with exit0:539 products,642172 source reviews,1373045 analysis units. Final source/span/purchase/checkpoint validation and full complaint export completed22:13KST with exit0. Reloaded default model and schema match, frozen input/code/KURE hashes match. Unassigned364702 units;6848 named topic groups. Source links and all539 product IDs match, no missing product. Five CSV files plus HTML/summary and browsable per-product Markdown index generated. No CSV exceeds50MB; raw units use existing Git LFS attributes. All results remain automatic and uncalibrated. Remote publication verification remains the final step.

Publication data commit3b5899b reached remote main and all540 new LFS objects were verified available for authenticated download. Final byte audit found Git text normalization changed committed model/result/label bytes despite matching semantics. Added narrowly scoped -text rules for frozen model/config/data/results, retained strict hash guards, and verified603 regular frozen files against the Git index. Both original8b132114... and new7110934... checkpoint IDs reconstruct exactly from Git objects; expanded backbone and training hashes also match. No weights, labels, predictions or statistics were recomputed or altered.

Final verification: remote main at ec8da6e1580a21d9e0561af3c8e7eda6b80d135a contains all539 report/unit pairs and the expanded default; all540 new LFS objects are available. Fresh default pytest run:82 passed,1 dependency deprecation warning in61.77s. The earlier92-test command also included10 RTD tests in3_kcelectra/test_rtd_core.py; the default testpaths command covers82 tests. Committed key model/result bytes and all export SHA256 hashes match the validated runtime files. Publication evidence is saved as results/7110934fbf36/publication.json. No required task remains.
