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
- [ ] Run full per-product analysis persistently, inspect failures and resume completed products safely.
- [ ] Export and validate complete complaint results, source spans, model identity and coverage; update result documentation.
- [ ] Review, run required checks, commit logical increments, push without force and verify remote content.

Ruling: reuse exact-text classifier scores without merging review records. Largest product had189397 units/106313 unique texts (44% repeated); all400 fixed test assignments remained identical for BOTH models after optimization, max aspect-score drift <5e-7. All89 tests passed, then independent review identified interrupted report recovery. Added atomic report writes and a truncated-report regression; also fixed the connected preview CLI's removed per_aspect attribute with a CLI regression. Focused six tests pass.

Ruling: CPU-only run stopped before any product completed. A GPU probe of64x128-token inputs used676MiB allocated/788MiB reserved under a10%-of-GPU PyTorch memory cap. Restarted at19:44KST with classifier CUDA and KURE CPU; the full source/checkpoint/run metadata are recorded in results/7110934fbf36/run.json. Other jobs were not stopped. --embedding-device is a hardware placement setting; labels, thresholds and topic definitions are unchanged.
