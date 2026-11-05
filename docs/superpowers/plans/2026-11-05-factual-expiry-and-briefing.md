# Factual expiry correction and ecommerce briefing

**Goal:** Reduce expiry-date factual false complaints, compare before/after on frozen references, and deliver an illustrated printable HTML presentation for a nontechnical ecommerce practitioner in10minutes.

**Design:** Preserve the3498-unit raw checkpoint and all past results. Add a conservative, explicitly versioned inference policy for date-only expiry facts; keep genuine evaluation/complaint phrases and uncertain contexts. Package the policy in an immutable release with unchanged neural weights, not a retraining claim. Check existing134 human judgments/398 AI reference plus a separate real-expiry benchmark with AI draft and independent review. Replay policy effects on the entire saved corpus without changing historical predictions or claiming reclustered topic counts.

**Report format:** User explicitly requests HTML PPT for printing, graphs/diagrams first, no introduction/body/conclusion report. Around10 A4-landscape pages, one message per page,10minute speaking sequence, plain operational language and source/limitation notes. No Word or PowerPoint-file substitution.

- [x] Freeze date-case discovery/development/test split by exact unit text and purchase families; exclude training overlap and previously inspected cases from test.
- [x] Independent AI reference draft/review, preserving uncertain cases and human_verified=false; finalize rule on development only.
- [x] Add rule and versioned policy integration with RED->GREEN controls, preserve raw scores and explain overrides; compare held-out target/general results.
- [x] Package validated policy release and replay full-corpus classification impacts with traceable deltas; retain historical clustering snapshots as pre-policy results.
- [x] Build and render/inspect printable HTML slides with cumulative improvements, current error correction, operational examples and limits.
- [x] Independent code/artifact review, publish requested project results using existing GitHub authorization, verify remote files and final deliverable.

Observed root cause:31 expiry-related training rows;29 mask quality as unknown,0 quality NONE rows,1 explicit quality NEG row. Attribute ambiguity and missing factual supervision explain why confident NEG predictions can persist; this is evidence of a coverage gap, not proof of one causal training mechanism. Initial correction targets high-confidence factual wording and uses an explicit policy so the unchanged raw model remains auditable.

Outcome: v1 corrected4scored false positives but independent review found indirect pressure/contrast risks. V2 preserves these cues, retains v1 for reproduction, and uses fresh150cases excluding all prior/development/inspectedoverride text and purchase families. Fresh133scored cases had no rule applications and unchanged F1 62.7%; reused136cases show FP24→20 but are explicitly not fresh evidence. V2 changes84corpus units,78reviews,76purchases.119tests pass. Ten-page HTML/PDF rendered and independently reviewed; noCritical/Important findings. Human verification and post-policy reclustering not performed.

Publication: payload88a0c7cb84add459f4e877e67ed588daa67de89d pushed to private main; all68changed remote tree blobs verified, HTML/PDF downloaded via authenticated GitHubAPI and matched exactSHA256. Receipt inbriefings/publication-verification.json.

Presentation revision requested2026-11-05: compared prior3week deck and4week deck/script (scope30products,412729reviews; prior800is799addedopinionunits). Removed repeated mixed-opinion/workflow/annotation-process/general-usage explanations and standalonecover. Rebuilt10pages as4A4landscape pages with multiple comparison graphs, actual changed classification examples, unchanged evidence and explicit limits. PriorPPTX originals and allanalyses/models untouched. All4PDFpages rendered,4pagecount andsourcehashes checked; finalindependentreview passed with noCritical/Important findings; payload98a87e2 published and all6changed remote blobs plus downloadedHTML/PDF exactbytes verified.
