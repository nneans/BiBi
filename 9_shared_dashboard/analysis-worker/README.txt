BiBi daily analysis worker - preparation for a later-selected Windows PC
======================================================================

Nothing in this package automatically installs a task, enrolls a PC, or downloads
models. A real end-to-end run and its runtime must be validated on the PC selected later.
The web dashboard remains usable with the previous complete analysis meanwhile.

For optional upload-to-Claude-to-dashboard automation with Claude Code Desktop,
follow Claude_자동_분석.md. The section below describes the default daily mode.

What triggers a run
-------------------
The optional task runs when THIS WINDOWS USER SIGNS IN to Windows. Turning on the
PC without signing in does not trigger it. Logging into the dashboard website does
not trigger it. The task runs interactively as the enrolling Windows user, with no
stored Windows password. Keep the PC awake, online and signed in until publication.
If continuously signed in overnight, the task does not start at midnight; use a
manual run or sign in again the next day.

A kernel-owned local lock prevents overlapping local runs; the server grants only
one active lease. After one successful publication per Asia/Seoul calendar day,
later sign-ins skip work. A failed, interrupted, busy or unconfigured run does not
mark the day complete. --force / -Force bypasses only the local daily success guard;
it cannot bypass a server lease or force a no-backlog server claim.

The run takes all shared uploaded rows, checks a consistent revision, adds the
canonical baseline using the pinned upstream pipeline, and resumes completed
product checkpoints. If uploads change during download, it stops without publishing
and retries later. Uploads arriving after download remain pending for the next run.
SHA256-checked gzip chunks are staged first; only complete publication changes the
live snapshot. Previous live data remains on failures. Heartbeats run every 30s;
the lease expires after 10 minutes without a successful heartbeat.

For optional review using a regular Claude subscription, see Claude_연결과_검증.md.
In manual post-review mode the local model classifies first. Each Claude
request contains up to 25 reviews. Claude checks individual complaint reasons
against the review context. The dashboard review queue shows disagreements
for confirmation. Automatic mode also runs Claude preprocessing before local
classification and routes both phases through the same Claude Desktop inbox.

Setup ON THE LATER-SELECTED PC (PowerShell, same Windows user throughout)
----------------------------------------------------------------------
1. Extract this package into a permanent folder and open PowerShell in the
   analysis-worker folder containing this README. Moving scripts after task
   registration requires registering again. These are instructions to execute
   later on the chosen PC; they have not been executed on the preparation PC.
2. Install Git including Git LFS, and Python 3.11.9. For NVIDIA acceleration,
   install the appropriate NVIDIA driver as well. The upstream reference is
   Windows 11 / RTX 4080 SUPER / CUDA 12.1. The adapter also accepts CPU execution;
   CPU runtime can be substantially longer and has not been measured here.
3. Obtain access to the private upstream repository (it contains private reviews).
   Clone it without initially downloading every historical LFS object, pin the
   exact source, then explicitly fetch the files this worker needs:
     $repo = Join-Path $env:LOCALAPPDATA 'BiBi-source'
     git clone --no-checkout https://github.com/nneans/BiBi.git $repo
     git -C $repo lfs install --local --skip-smudge
     git -C $repo checkout ea4bcfa6a872213e9fefb3a16fd2d19244a22f02
     git -C $repo lfs pull --include="2_preprocessing/output/**,3_kcelectra/frozen-encoder/**,5_classifier/models/expanded-3498-factual-expiry-v2-20261105/**,6_analysis/results/**/units.jsonl" --exclude=""
     git -C $repo status --short
   Stop if any command fails. The final status should show no tracked changes.
   Do not substitute the dashboard repository or modify the pinned source.
   The selective fetch includes the processed canonical baseline and analysis
   parquet files, frozen post-trained encoder, released classifier adapter and
   heads, and original per-product result units used for exact baseline reuse.
   JSON results/maps and tokenizer/config files arrive through normal Git checkout.
   Files must contain real bytes, not Git LFS pointer text. The worker checks this
   and rejects missing weights, baseline data or an incorrect classifier identity.
   Raw delivery CSVs and the PostgreSQL dump are unnecessary for this worker.
4. Create a dedicated environment outside the read-only source checkout:
     $runtime = Join-Path $env:LOCALAPPDATA 'BiBi-runtime'
     py -3.11 -m venv $runtime
     $python = Join-Path $runtime 'Scripts\python.exe'
   Choose ONE PyTorch build. NVIDIA CUDA 12.1 reference build:
     & $python -m pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cu121
   CPU-only alternative, including PCs without an NVIDIA GPU:
     & $python -m pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cpu
   Then install the remaining worker requirements and pinned local package:
     & $python -m pip install -r .\requirements.txt
     & $python -m pip install -e $repo
     & $python -m pip check
   Stop on dependency errors. requirements.txt preserves upstream versions and
   adds fastapi==0.121.3 because the snapshot exporter imports upstream api.py.
   scipy/pytest remain unpinned as upstream left them. Fully resolve and record the
   working environment on the selected PC before trusting scheduled runs.
5. WHILE ONLINE, BEFORE enrollment, explicitly download the fixed outside models:
     & $python (Join-Path $repo 'scripts\setup_models.py')
   This is the pinned upstream setup script, not an automatic worker download.
   It fetches KURE-v1 at 8b418a58414668e75532ed045c22d9ca018ae2b2 and the original
   KcELECTRA at 568fe985a10c013c8f605e3c80a199413bbe9d00. Allow network access for
   this setup step and wait for successful completion. Run it under the same
   Windows user who will run analysis, using the default Hugging Face cache:
     %USERPROFILE%\.cache\huggingface\hub
   Upstream paths use that exact user cache. Avoid redirecting HF_HOME/HF_HUB_CACHE
   for setup. If HF_HUB_OFFLINE or TRANSFORMERS_OFFLINE is set in your shell, unset
   it during this deliberate setup download. The scheduled worker forces offline
   Hugging Face/model loading and does not download models during analysis; an
   incomplete cache makes preflight fail. A source clone alone is insufficient.
6. The site administrator must configure a SEPARATE BIBI_WORKER_TOKEN server
   secret and enable worker enrollment. This is not the dashboard password and
   is not bundled here. Run:
     .\configure.ps1 -RepoPath $repo -PythonPath $python -Device auto
   Enter the separate worker token only at the secure prompt. The defaults use:
     https://bibi.company-host-code-only.workers.dev
     %LOCALAPPDATA%\BiBiAnalysisWorker\config.json
     %LOCALAPPDATA%\BiBiAnalysisWorker\cache
   To connect a new PC to an approved company hosting address instead:
     $siteOrigin = Read-Host 'Company dashboard HTTPS origin'
     .\configure.ps1 -RepoPath $repo -PythonPath $python -Device auto -ApiUrl $siteOrigin
   Use the HTTPS origin without any path or query. The existing-PC steps in
   다른_PC_인계.md describe updating only api_url while retaining the enrollment.
   Config has api_url/repo_path/python_path/cache_dir/token_path/device. Device
   auto chooses available CUDA, otherwise CPU. Use -Device cpu to force CPU or
   -Device cuda to require usable CUDA. The choice is passed as BIBI_DEVICE only
   into the analysis child environment. This changes the execution device, while
   retaining the original classifier, KURE, BERTopic and map pipeline.
   The token is
   stored separately with Windows DPAPI (ConvertFrom-SecureString), bound to this
   Windows user on this PC. It is decrypted only into the Python child environment.
   Re-enroll on another PC/account. Do not copy enrollment files into shared ZIPs.
7. Check local setup without starting a dashboard run:
     .\run-once.ps1 -Check
   A ready result reports the local checkpoint and selected device. Then test
   the complete run manually with pending uploaded reviews:
     .\run-once.ps1
   Only after checking the dashboard publication/progress, opt into sign-in runs:
     .\register-startup.ps1
   This creates current-user task BiBiReviewDailyAnalysis, IgnoreNew, with up to
   three restarts at 5-minute intervals after failures. A run may span two days;
   task execution limit is 48 hours. It does not start a run immediately. CPU
   completion within this limit remains a measurement for the selected PC.

Dependency setup sources (version presence verified; no packages installed here):
  https://pypi.org/project/fastapi/0.121.3/
  https://pytorch.org/get-started/previous-versions/#v251

Manual operation and recovery
-----------------------------
  .\run-once.ps1 -Check             verify the local setup before claiming any work
  .\run-once.ps1                    normal Seoul day guard
  .\run-once.ps1 -Force             intentional extra run, if server has backlog
  .\unregister-startup.ps1          remove sign-in task; keep cache/enrollment

After sleep, shutdown, network failure or interrupted inference, rerun or sign in
again. Product checkpoints remain in cache\pipeline. Input snapshots contain
private uploaded reviews; keep the cache private and never include it in a shared
package. The setup restricts enrollment and cache folders to the current user.
Do not delete checkpoints while a worker is active. DPAPI does not protect raw
input snapshots/model outputs in the cache. Console output deliberately excludes
review text, bearer secrets and arbitrary dependency exception messages.

Changing the site origin or worker token requires running configure.ps1 again.
HTTP 503 means the worker may not be enrolled/configured, or the service is
unavailable; no daily success marker is written. HTTP 409 stops publication because
the lease or downloaded revision is stale. A failed publication is retried with
the same run/manifest during bounded network retries; server publication is
idempotent. Daily success is recorded only after the server accepts publication.

Verification here uses fake APIs/pipelines and Python standard-library unittest;
it never downloads models or runs inference:
  python -m unittest discover -s tests -p test_daily_runner.py
Run that command from the dashboard source root containing tests, if included.
