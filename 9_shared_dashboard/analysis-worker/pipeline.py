"""Pinned BiBi adapter. Importing this module needs only Python's standard library.

Heavy dependencies and real inference are loaded only by explicit child commands
on the enrolled analysis PC. The source checkout and its original data are read-only.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

SOURCE_COMMIT = 'ea4bcfa6a872213e9fefb3a16fd2d19244a22f02'
MODEL = '5_classifier/models/expanded-3498-factual-expiry-v2-20261105'
CANONICAL = '2_preprocessing/output/canonical_products/reviews_normal_canonical.parquet'
ADAPTER_VERSION = 1
KURE_SNAPSHOT = '8b418a58414668e75532ed045c22d9ca018ae2b2'
SEOUL = timezone(timedelta(hours=9))
HYBRID_TIMEOUT_SECONDS = 180
PRODUCTION_CORRECTIONS = 'production-corrections.json'
REVIEWER_REQUESTS = 'reviewer-requests.json'
REVIEWER_BOUND = 'reviewer-corrections-bound.json'
PRODUCTION_PREPROCESSED = 'production-preprocessed.json'
PRODUCT_ANALYSIS_PLAN = 'product-analysis-plan.json'
SUBSCRIPTION_PREPROCESS_STATE = 'subscription-preprocess-state.json'
SUBSCRIPTION_POST_STATE = 'subscription-post-state.json'


class ClaudeEvidencePending(Exception):
    """The current input revision has a local packet awaiting manual evidence."""


class ClaudePostEvidencePending(ClaudeEvidencePending):
    """The post-classification packet awaits Claude on the analysis PC."""


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False), encoding='utf-8')
    tmp.replace(path)


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def file_hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def require_actual_file(path):
    path = Path(path)
    if not path.is_file():
        raise RuntimeError(f'Missing required BiBi file: {path}. Enroll a full pinned checkout on the analysis PC.')
    with path.open('rb') as stream:
        head = stream.read(120)
    if head.startswith(b'version https://git-lfs.github.com/spec/v1'):
        raise RuntimeError(f'Git LFS pointer instead of actual data/model: {path}. Run git lfs pull on the analysis PC.')
    if not head:
        raise RuntimeError(f'Empty required BiBi file: {path}')
    return path


def require_kure_snapshot(folder):
    """Check local pinned embedding assets without importing ML libraries or downloading."""
    folder = Path(folder)
    def actual(path):
        try:
            return require_actual_file(path)
        except RuntimeError as exc:
            raise RuntimeError(f'KURE asset is not ready: {exc}. Restore the pinned assets with scripts/setup_models.py on the selected analysis PC.') from exc
    if folder.name != KURE_SNAPSHOT or not folder.is_dir():
        raise RuntimeError(f'KURE pinned snapshot {KURE_SNAPSHOT} is missing. Run the pinned BiBi scripts/setup_models.py on the selected analysis PC before enrollment.')
    for name in ('config.json', 'modules.json', 'tokenizer_config.json'):
        actual(folder / name)
    tokenizers = [folder / name for name in ('tokenizer.json', 'vocab.txt', 'sentencepiece.bpe.model', 'spiece.model')]
    if not any(path.is_file() for path in tokenizers):
        raise RuntimeError('KURE tokenizer is missing; run pinned scripts/setup_models.py on the selected analysis PC.')
    weights = [p for p in folder.rglob('*') if p.is_file() and p.suffix in ('.safetensors', '.bin')]
    if not weights:
        raise RuntimeError('KURE model weights are missing; run pinned scripts/setup_models.py on the selected analysis PC.')
    for path in folder.rglob('*'):
        if path.is_file() and path.suffix in ('.json', '.txt', '.model', '.safetensors', '.bin'):
            actual(path)
    for index in folder.glob('*.index.json'):
        for filename in set(read_json(index).get('weight_map', {}).values()):
            actual(folder / filename)
    modules = read_json(folder / 'modules.json')
    if not isinstance(modules, list):
        raise RuntimeError('KURE modules metadata is invalid; restore the pinned snapshot with scripts/setup_models.py.')
    for module in modules:
        # Normalize is stateless: the official snapshot names 2_Normalize but
        # deliberately contains no directory/config file for that module.
        if module.get('path') and module.get('type') != 'sentence_transformers.models.Normalize':
            actual(folder / module['path'] / 'config.json')
    return folder


def inference_device(environ=None):
    value = (os.environ if environ is None else environ).get('BIBI_DEVICE', 'auto').strip().lower()
    if value not in ('auto', 'cpu', 'cuda'):
        raise ValueError('BIBI_DEVICE must be auto, cpu or cuda')
    return None if value == 'auto' else value


def hybrid_enabled():
    return os.environ.get('BIBI_HYBRID_MODE') == 'claude-shadow'


def production_hybrid_enabled():
    return os.environ.get('BIBI_HYBRID_MODE') == 'claude-production'


def subscription_hybrid_enabled():
    return os.environ.get('BIBI_HYBRID_MODE') == 'claude-subscription'


def subscription_post_enabled():
    return (os.environ.get('BIBI_HYBRID_MODE') == 'claude-subscription-post'
            or (subscription_hybrid_enabled() and os.environ.get('BIBI_SUBSCRIPTION_AUTOMATIC') == '1'))


def text_digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _published_uploads(cache):
    """Return the previous completed download, when this PC has a publication receipt."""
    try:
        receipt = read_json(cache.parent / 'daily-success.json')
        revision, run_id = receipt['revision'], receipt['run_id']
        if type(revision) is not int or revision < 0 or not re.fullmatch(r'[0-9a-fA-F-]{36}', run_id):
            return None
        source = read_json(cache.parent / 'inputs' / f'{revision}.json')
        if source['revision'] != revision or not isinstance(source['rows'], list):
            return None
        return normalize_uploads(source['rows'])
    except (OSError, KeyError, TypeError, ValueError):
        return None


def _capture_upload_baseline(cache, rows):
    """Anchor shadow eligibility to uploads already present before opt-in."""
    epoch = os.environ.get('BIBI_HYBRID_EPOCH', 'local')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', epoch):
        raise ValueError('Invalid hybrid enrollment ID')
    anchor = cache / 'hybrid/upload-baseline.json'
    try:
        baseline = read_json(anchor)
    except (FileNotFoundError, ValueError):
        baseline = None
    if not isinstance(baseline, dict) or baseline.get('epoch') != epoch:
        published = _published_uploads(cache) if (production_hybrid_enabled() or subscription_hybrid_enabled()
                                                  or subscription_post_enabled()) else None
        seed = rows if published is None else published
        baseline = {'epoch': epoch, 'review_ids': sorted({text_digest(row['review_id']) for row in seed}),
                    'raw_hashes': sorted({row['text_hash'] for row in seed})}
        write_json(anchor, baseline)
    for key in ('review_ids', 'raw_hashes'):
        if not isinstance(baseline[key], list) or any(
                not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value) for value in baseline[key]):
            raise ValueError('Invalid hybrid upload baseline')
    return set(baseline['review_ids']), set(baseline['raw_hashes'])


def _shadow_upload_candidates(cache, original_rows, rows):
    historic_ids, historic_hashes = _capture_upload_baseline(cache, rows)
    if subscription_post_enabled() and not subscription_hybrid_enabled():
        published = _published_uploads(cache) or ()
        historic_ids.update(text_digest(row['review_id']) for row in published)
        historic_hashes.update(row['text_hash'] for row in published)
    candidates = defaultdict(dict)
    by_review = {row['review_id']: row for row in rows}
    for key, upload in original_rows:
        rid = _upload_review_id(key, upload)
        # Normalization retains the first source for each identity, including display-only rows.
        normalized = by_review.pop(rid, None)
        if normalized is None:
            continue
        raw = upload.get('raw_txt')
        digest = normalized['text_hash']
        if (isinstance(raw, str) and raw.strip() and digest == text_digest(raw)
                and text_digest(rid) not in historic_ids and digest not in historic_hashes):
            candidates[normalized['product_id']][rid] = digest
    if by_review:
        raise ValueError('Normalized uploads do not match their source identities')
    return candidates


def _filter_shadow_candidates(candidates, baseline, merged, *, allow_new_followups=False):
    """Exclude canonical identities, links, and byte/cleaned copies before any network phase."""
    historical_ids = {str(row[key]) for row in baseline for key in ('review_id', 'related_review_id') if row.get(key)}
    historic_text = {row['analysis_text'] for row in baseline}
    historic_hash = {text_digest(row['review_text_raw']) for row in baseline if isinstance(row['review_text_raw'], str)}
    eligible = defaultdict(dict)
    for row in merged:
        pid, rid = row['product_id'], str(row['review_id'])
        expected = candidates.get(pid, {}).get(rid)
        if (expected and rid not in historical_ids
                and (allow_new_followups or str(row['related_review_id']) not in historical_ids)
                and row['analysis_text'] and row['analysis_text'] not in historic_text
                and expected not in historic_hash and expected == text_digest(row['review_text_raw'])):
            eligible[pid][rid] = expected
    return eligible


def _matching_corrections(rows_by_product, load_corrections, review_key):
    matched = {}
    for pid, rows in rows_by_product.items():
        try:
            available = load_corrections(pid)
            if not available:
                continue
            selected = {}
            for row in rows:
                text = row['analysis_text']
                key = review_key(pid, row['review_id'], text)
                correction = available.get(key)
                if correction is not None and correction.get('analysis_hash') == text_digest(text):
                    selected[key] = correction
            if selected:
                matched[pid] = selected
        except (OSError, AttributeError, KeyError, TypeError, ValueError, RuntimeError):
            continue  # An unavailable audited product must not affect other products.
    return matched


def _optional_json(path):
    try:
        data = read_json(path)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _validate_upload_whitelist(eligible):
    if not isinstance(eligible, dict):
        raise ValueError('Invalid verified upload manifest')
    for pid, review_hashes in eligible.items():
        validate_product_id(pid)
        if not isinstance(review_hashes, dict) or any(
                not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest)
                for digest in review_hashes.values()):
            raise ValueError('Invalid verified upload hashes')


def _approved_preprocessed(eligible, produced):
    accepted = {}
    fields = ('text_hash', 'analysis_hash', 'spans', 'events', 'provider_model')
    for pid, review_hashes in eligible.items():
        result = produced.get(pid)
        if not isinstance(result, dict):
            continue
        selected = {}
        for rid, digest in review_hashes.items():
            record = result.get(rid)
            if (isinstance(record, dict) and record.get('text_hash') == digest
                    and isinstance(record.get('analysis_hash'), str)
                    and re.fullmatch(r'[0-9a-f]{64}', record['analysis_hash'])
                    and isinstance(record.get('spans'), list) and isinstance(record.get('events'), list)
                    and record['events'] and isinstance(record.get('provider_model'), str) and record['provider_model']):
                selected[rid] = {field: record[field] for field in fields}
        if selected:
            accepted[pid] = selected
    return accepted


def _analysis_fingerprint(original_fingerprint, plan):
    return text_digest(json.dumps([original_fingerprint, plan], ensure_ascii=False, sort_keys=True,
                                  separators=(',', ':'), allow_nan=False))


def validate_product_id(value):
    """IDs become directory names and subprocess arguments; never accept paths/options."""
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_-]{0,127}', value):
        raise ValueError(f'Unsafe product ID: {str(value)[:80]!r}')
    if value.upper() in {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}:
        raise ValueError(f'Unsafe product ID: {value!r}')
    return value


def _upload_review_id(key, data):
    key = str(key)
    rid = str(data.get('review_id') or (key[1:] if key.startswith('#') else '')).strip()
    if not rid:
        raise ValueError(f'Upload {key[:80]!r} needs review_id; re-upload the original CSV or backfill its exact ID.')
    if key.startswith('#') and key[1:] != rid:
        raise ValueError(f'Review key and review_id disagree for {key[:80]!r}; correct the identity metadata before analysis.')
    return rid


def normalize_uploads(rows):
    """Validate stored rows and retain the first source for each exact review ID."""
    out = {}
    for key, data in rows:
        rid = _upload_review_id(key, data)
        related = str(data.get('related_review_id') or '').strip()
        if data.get('rel') == 1 and not related:
            raise ValueError(f'Review {rid}: related_review_id is missing for a linked follow-up. Re-upload the original CSV or backfill its exact related ID; no link will be guessed.')
        pid = str(data.get('pid') or '').strip()
        if not pid or not data.get('name'):
            raise ValueError(f'Review {rid}: product ID and name are required')
        validate_product_id(pid)
        raw = data.get('raw_txt', data.get('txt'))
        if not isinstance(raw, str):
            raise ValueError(f'Review {rid}: raw_txt/txt must be text')
        t = data.get('t')
        if isinstance(t, bool) or not isinstance(t, (int, float)):
            raise ValueError(f'Review {rid}: t must be Unix milliseconds')
        created = datetime.fromtimestamp(t / 1000, tz=timezone.utc).astimezone(SEOUL)
        rating = data.get('r')
        if isinstance(rating, bool) or rating not in (1, 2, 3, 4, 5):
            raise ValueError(f'Review {rid}: rating must be 1 through 5')
        if rid in out and out[rid]['product_id'] != pid:
            raise ValueError(f'Review {rid} belongs to a different product; check original upload identity')
        out.setdefault(rid, dict(review_id=rid, product_id=pid, product_name=str(data['name']),
                                 review_type='한달사용' if data.get('m1') else '일반', rating=int(rating),
                                 created_at=created.isoformat(), source_updated_at=created.isoformat(),
                                 review_text_raw=raw, review_text=data.get('txt', raw), related_review_id=related,
                                 review_group_id='review:' + (related or rid),
                                 text_hash=text_digest(raw), display_status='정상'))
    return list(out.values())


def merge_records(baseline, uploads):
    """Identity union, including uploads earlier than base_end. Never mutate baseline."""
    for row in (*baseline, *uploads):
        validate_product_id(row['product_id'])
    merged = {str(r['review_id']): dict(r) for r in baseline}
    if len(merged) != len(baseline):
        raise ValueError('Canonical baseline has duplicate review_id values')
    for row in uploads:
        rid = str(row['review_id'])
        if rid in merged and str(merged[rid]['product_id']) != str(row['product_id']):
            raise ValueError(f'Review {rid} belongs to a different product; check original upload identity')
        merged[rid] = dict(row)
    return list(merged.values())


def prepare_text(rows, cleaner):
    """Upstream clean_review + copy40 purchase rule, in its exact stable order."""
    copies, out = {}, []
    for row in sorted(rows, key=lambda r: (r['product_id'], r['created_at'], r['review_id'])):
        row = dict(row)
        row['analysis_text'] = cleaner(row['review_text_raw'])
        own = row['review_group_id']
        if len(row['analysis_text']) >= 40:
            own = copies.setdefault((row['product_id'], row['analysis_text']), own)
        row['purchase_id'] = own
        out.append(row)
    return out


def content_fingerprint(rows, model_id, source_commit):
    digest = hashlib.sha256(json.dumps([ADAPTER_VERSION, model_id, source_commit]).encode())
    for row in sorted(rows, key=lambda r: str(r['review_id'])):
        digest.update(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                                 default=str, allow_nan=False).encode() + b'\n')
    return digest.hexdigest()


class ProductCache:
    """A completed product boundary, with hashes checked again before every resume."""
    FILES = ('report.json', 'units.jsonl')

    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _folder(self, pid, fingerprint):
        name = hashlib.sha256(str(pid).encode()).hexdigest()[:24]
        target = (self.root / name / fingerprint).resolve()
        if self.root not in target.parents:
            raise ValueError('Product cache target must remain inside cache root')
        return target

    def get(self, pid, fingerprint):
        folder = self._folder(pid, fingerprint)
        try:
            complete = read_json(folder / 'complete.json')
            if complete['fingerprint'] != fingerprint or complete['pid'] != pid:
                return None
            if all(file_hash(folder / n) == sha for n, sha in complete['files'].items()) and all(
                    n in complete['files'] for n in self.FILES):
                return folder
        except (OSError, ValueError, KeyError):
            pass
        return None

    def put(self, pid, fingerprint, source):
        target = self._folder(pid, fingerprint)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='product-', dir=target.parent) as tmp:
            tmp = Path(tmp)
            for name in self.FILES:
                shutil.copy2(Path(source) / name, tmp / name)
            write_json(tmp / 'complete.json', dict(pid=pid, fingerprint=fingerprint,
                       files={n: file_hash(tmp / n) for n in self.FILES}))
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(tmp, target)  # incomplete copy has no trusted completion marker until hashes verify


def model_identity(repo):
    """Same checkpoint algorithm as upstream JointModel.load, without importing torch."""
    folder = Path(repo) / MODEL
    files = {p.name: file_hash(require_actual_file(p)) for p in sorted(folder.iterdir())
             if p.is_file() and p.suffix in {'.json', '.txt', '.model', '.safetensors', '.bin'}}
    for name in ('joint.json', 'adapter_config.json', 'adapter_model.safetensors', 'heads.pt'):
        require_actual_file(folder / name)
    first = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    return hashlib.sha256((first + file_hash(folder / 'heads.pt')).encode()).hexdigest()


def _module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Pipeline:
    def __init__(self, repo_path: Path, cache_dir: Path, progress):
        self.repo = Path(repo_path).resolve()
        self.cache = Path(cache_dir).resolve()
        self.progress = progress

    def _preflight(self):
        commit = subprocess.check_output(['git', '-C', str(self.repo), 'rev-parse', 'HEAD'], text=True).strip()
        if commit != SOURCE_COMMIT:
            raise RuntimeError(f'BiBi checkout must be pinned to {SOURCE_COMMIT}; found {commit}')
        dirty = subprocess.check_output(['git', '-C', str(self.repo), 'status', '--porcelain', '--untracked-files=no'], text=True)
        if dirty.strip():
            raise RuntimeError('BiBi source checkout has tracked changes. Use a clean pinned checkout for reproducible analysis.')
        inference_device()  # validate configuration before any expensive preprocessing
        require_kure_snapshot(Path.home() / '.cache/huggingface/hub/models--nlpai-lab--KURE-v1/snapshots' / KURE_SNAPSHOT)
        require_actual_file(Path(__file__).with_name('catalogue.json'))
        dependencies = ('numpy', 'pandas', 'pyarrow', 'torch', 'transformers', 'peft', 'safetensors',
                        'sentence_transformers', 'kiwipiepy', 'bertopic', 'hdbscan', 'umap', 'sklearn',
                        'scipy', 'fastapi')
        missing = [name for name in dependencies if importlib.util.find_spec(name) is None]
        if missing:
            raise RuntimeError('Missing analysis-PC dependencies: ' + ', '.join(missing)
                               + '. Install the packaged pinned requirements on that PC before enrollment; no dependencies are installed automatically.')
        require_actual_file(self.repo / CANONICAL)
        require_actual_file(self.repo / MODEL / 'joint.json')
        expected_backbone = read_json(self.repo / MODEL / 'joint.json')['base_fingerprint']
        for filename in expected_backbone:
            require_actual_file(self.repo / '3_kcelectra/frozen-encoder' / filename)
        self.model_id = model_identity(self.repo)

    def _runtime(self):
        runtime = (self.cache / 'runtime').resolve()
        if (self.cache not in runtime.parents or runtime == self.repo
                or self.repo in runtime.parents or runtime in self.repo.parents):
            raise ValueError('cache_dir must be outside the read-only BiBi source checkout')
        runtime.mkdir(parents=True, exist_ok=True)
        for dirname in ('src', 'configs', '6_analysis', '8_dashboard'):
            for src in (self.repo / dirname).rglob('*'):
                if src.is_file() and src.suffix in ('.py', '.json'):
                    rel = src.relative_to(self.repo)
                    # No datasets, stored outputs, feedback, credentials or model binaries are copied.
                    if dirname in ('6_analysis', '8_dashboard') and len(rel.parts) != 2:
                        continue
                    if dirname == 'configs' and src.name == 'database.json':
                        continue
                    dest = runtime / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dest)
        feedback = self.repo / '8_dashboard/feedback/misread.jsonl'
        private_feedback = runtime / '8_dashboard/feedback/misread.jsonl'
        if feedback.exists():
            private_feedback.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(feedback, private_feedback)
        else:
            private_feedback.unlink(missing_ok=True)
        # Private code copy: route all writable paths here and keep model weights read-only at source.
        paths = runtime / 'src/bibi_reviews/paths.py'
        with paths.open('a', encoding='utf-8') as f:
            f.write('\nBACKBONE_ENCODER = Path(' + repr(str(self.repo / '3_kcelectra/frozen-encoder')) + ')\n')
            f.write('JOINT_MODEL = Path(' + repr(str(self.repo / MODEL)) + ')\n')
        with (runtime / 'src/bibi_reviews/results.py').open('a', encoding='utf-8') as f:
            f.write("\nCURRENT_RUNS = ('daily',)\n")
        return runtime

    def _child(self, runtime, phase, *args):
        if phase in ('analyze', 'graph'):
            validate_product_id(args[0])
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', HF_HUB_OFFLINE='1',
                   PYTHONUTF8='1', TRANSFORMERS_OFFLINE='1', TOKENIZERS_PARALLELISM='false',
                   PYTHONPATH=os.pathsep.join((str(runtime / 'src'), str(runtime / '8_dashboard'))))
        remote_phase = phase in ('hybrid', 'preprocess')
        if phase != 'hybrid' and (phase != 'preprocess' or not production_hybrid_enabled()):
            env.pop('ANTHROPIC_API_KEY', None)
        log = self.cache / 'runtime.log'
        # Child stdout is a local log, never a shared asset and never contains credentials.
        options = {'timeout': HYBRID_TIMEOUT_SECONDS} if remote_phase else {}
        with log.open('a', encoding='utf-8') as stream:
            result = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--child', phase,
                                     str(runtime), str(self.repo), self.model_id, *map(str, args)],
                                    cwd=runtime, env=env, stdout=stream, stderr=subprocess.STDOUT, **options)
        if result.returncode:
            raise RuntimeError(f'BiBi {phase} failed (exit {result.returncode}); inspect the private local log {log}. Check pinned requirements, Git LFS files and offline KURE setup on the analysis PC.')

    def _product_boundary(self, runtime, index, pid, target, cache, policy, prepared, corrections,
                          *, require_preprocessed=False, reviewer=None):
        """Try a scoped early context plan, then retain audited corrections on provider faults."""
        original = index['products'][pid]
        plans = []
        required = {}
        if reviewer:
            if not policy:
                raise RuntimeError('Cannot establish the required reviewer correction policy.')
            from reviewer_corrections import correction_policy

            required = {'reviewer_corrections': reviewer, 'reviewer_policy': correction_policy()}
        if policy and prepared:
            plans.append({'policy': policy, 'preprocessed': prepared, 'corrections': corrections, **required})
        if policy and (corrections or reviewer):
            plans.append({'policy': policy, 'preprocessed': {}, 'corrections': corrections, **required})
        if require_preprocessed and not (policy and prepared):
            raise RuntimeError('Cannot apply validated Claude evidence.')
        if not require_preprocessed and not reviewer:
            plans.append(None)
        for plan in plans[:1] if require_preprocessed else plans:
            if plan is None:
                info = original
            else:
                try:
                    info = dict(original, unchanged=False, analysis_policy=plan['policy'],
                                base_fingerprint=original['fingerprint'],
                                fingerprint=_analysis_fingerprint(original['fingerprint'], plan))
                    write_json(runtime / PRODUCT_ANALYSIS_PLAN, {'product_id': pid, 'plan': plan})
                except (OSError, TypeError, ValueError):
                    if require_preprocessed or reviewer:
                        raise
                    continue
            if info != index['products'][pid]:
                previous = index['products'][pid]
                index['products'][pid] = info
                try:
                    write_json(runtime / 'input-index.json', index)
                except OSError:
                    index['products'][pid] = previous
                    if plan is None or require_preprocessed or reviewer:
                        raise
                    continue
            cached = cache.get(pid, info['fingerprint'])
            if cached:
                target.mkdir()
                for name in cache.FILES:
                    shutil.copy2(cached / name, target / name)
                return info
            try:
                self._child(runtime, 'analyze', pid)
            except (OSError, RuntimeError):
                if plan is None or require_preprocessed or (reviewer and not plan['preprocessed']):
                    raise
                # Optional inference never gets cached as a successful enhanced product.
                if target.exists():
                    if target.resolve() != target.parent.resolve() / pid:
                        raise ValueError('Incomplete analysis path escapes the private results folder') from None
                    shutil.rmtree(target)
                continue
            cache.put(pid, info['fingerprint'], target)
            return info

    def run(self, rows: list, base_end: int, output_dir: Path, *, reviewer_corrections=None) -> dict:
        # base_end is an ingestion marker, never a date cutoff for the ID union.
        normalized = normalize_uploads(rows)  # fail closed on unknown links before any inference
        output = Path(output_dir).resolve()
        for target in (self.cache, output):
            if target == self.repo or self.repo in target.parents or target in self.repo.parents:
                raise ValueError('Worker cache and output must be outside the read-only BiBi source checkout')
        if output.exists() and any(output.iterdir()):
            raise ValueError('output_dir must be empty; an incomplete run cannot replace a previous snapshot')
        self.cache.mkdir(parents=True, exist_ok=True)
        self.progress('preflight', 0, 1, 'Checking pinned source, local data and model files')
        self._preflight()
        runtime = self._runtime()
        write_json(runtime / 'uploads.json', normalized)
        if reviewer_corrections is not None and not isinstance(reviewer_corrections, list):
            raise ValueError('Invalid claimed reviewer corrections.')
        write_json(runtime / REVIEWER_REQUESTS, reviewer_corrections or [])
        if reviewer_corrections:
            (runtime / REVIEWER_BOUND).unlink(missing_ok=True)
        subscription = subscription_hybrid_enabled()
        automatic_claude = subscription and os.environ.get('BIBI_SUBSCRIPTION_AUTOMATIC') == '1'
        post_review = subscription_post_enabled() and os.environ.get('BIBI_SUBSCRIPTION_LOCAL_ONLY') != '1'
        early_claude = production_hybrid_enabled() or subscription
        shadow = hybrid_enabled()
        eligible_requested = False
        optional_files_clean = True
        try:
            for name in (PRODUCTION_CORRECTIONS, PRODUCTION_PREPROCESSED, SUBSCRIPTION_PREPROCESS_STATE,
                         SUBSCRIPTION_POST_STATE):
                (runtime / name).unlink(missing_ok=True)
        except OSError:
            if subscription or post_review:
                raise RuntimeError('Cannot reset local Claude preparation state') from None
            optional_files_clean = False
        if early_claude or shadow or post_review:
            try:
                (runtime / 'hybrid-ready.json').unlink(missing_ok=True)
                (runtime / 'hybrid-candidates.json').unlink(missing_ok=True)
                candidates = _shadow_upload_candidates(self.cache, rows, normalized)
                if candidates or post_review:
                    write_json(runtime / 'hybrid-candidates.json', candidates)
                    eligible_requested = True
            except (OSError, KeyError, TypeError, ValueError):
                if subscription or post_review:
                    raise RuntimeError('Cannot validate the eligible Claude inputs') from None
                pass  # Optional inventory access never changes the normal analysis.
        self.progress('preprocessing', 0, 1, 'Canonical baseline plus exact uploaded review IDs')
        self._child(runtime, 'prepare')
        index = read_json(runtime / 'input-index.json')
        for pid in index['products']:
            validate_product_id(pid)
        reviewer = read_json(runtime / REVIEWER_BOUND) if reviewer_corrections else {}
        if (not isinstance(reviewer, dict) or not reviewer.keys() <= index['products'].keys()
                or any(not isinstance(items, dict) or not items for items in reviewer.values())
                or sum(map(len, reviewer.values())) != len(reviewer_corrections or [])):
            raise RuntimeError('The prepared reviewer corrections do not cover the claimed snapshot.')
        prepared, corrections, policy = {}, {}, None
        if optional_files_clean:
            corrections = _optional_json(runtime / PRODUCTION_CORRECTIONS)
            ready = runtime / 'hybrid-ready.json'
            if early_claude and eligible_requested:
                if subscription:
                    eligible = read_json(ready)
                    _validate_upload_whitelist(eligible)
                    if eligible:
                        self.progress('preprocessing', 0, 1, 'Checking local Claude packet evidence')
                        self._child(runtime, 'preprocess')
                        state = _optional_json(runtime / SUBSCRIPTION_PREPROCESS_STATE)
                        if type(state.get('waiting')) is not bool:
                            raise RuntimeError('Local Claude preparation did not confirm its result')
                        if state['waiting']:
                            raise ClaudeEvidencePending('Claude evidence is awaited for the current upload revision')
                        prepared = read_json(runtime / PRODUCTION_PREPROCESSED)
                        if not isinstance(prepared, dict):
                            raise RuntimeError('Local Claude evidence is invalid')
                elif ready.is_file():
                    self.progress('preprocessing', 0, 1, 'Preparing evidence from new eligible uploads')
                    try:
                        self._child(runtime, 'preprocess')
                        prepared = _optional_json(runtime / PRODUCTION_PREPROCESSED)
                    except (OSError, RuntimeError, subprocess.TimeoutExpired):
                        pass
        if prepared or corrections or reviewer:
            try:
                from production_hybrid import policy_version

                policy = policy_version()
            except (ImportError, OSError, ValueError, RuntimeError):
                if reviewer:
                    raise RuntimeError('Cannot initialize the required reviewer correction policy.') from None
        cache = ProductCache(self.cache / 'products')
        result_root = runtime / '6_analysis/results/daily'
        # Remove stale products from a preceding snapshot; private data only.
        if result_root.exists():
            if self.cache not in result_root.resolve().parents:
                raise ValueError('Private results path escapes the worker cache')
            shutil.rmtree(result_root)
        result_root.mkdir(parents=True)
        provenance = {}
        total = len(index['products'])
        for done, pid in enumerate(index['products'], 1):
            self.progress('analysis', done - 1, total, f'Product {pid}')
            target = result_root / pid
            product_evidence = prepared.get(pid, {})
            info = self._product_boundary(runtime, index, pid, target, cache, policy,
                                          product_evidence, corrections.get(pid, {}),
                                          require_preprocessed=automatic_claude and bool(product_evidence),
                                          reviewer=reviewer.get(pid))
            report = read_json(target / 'report.json')
            provenance[pid] = dict(checkpoint_id=report['joint_model']['checkpoint_id'],
                                   source_commit=SOURCE_COMMIT, input_sha256=info['fingerprint'])
            # Map trends depend on the global observation date, so map cache includes that date.
            graph_key = hashlib.sha256((info['fingerprint'] + index['until']).encode()).hexdigest()
            graph_cache = self.cache / 'graphs' / graph_key
            if graph_cache.exists():
                try:
                    manifest = read_json(graph_cache / 'complete.json')
                    if file_hash(graph_cache / 'graph.json') != manifest['sha256']:
                        raise ValueError('Map cache hash mismatch')
                    shutil.copy2(graph_cache / 'graph.json', target / 'graph.json')
                except (ValueError, OSError, KeyError):
                    self._child(runtime, 'graph', pid)
            else:
                self._child(runtime, 'graph', pid)
            require_actual_file(target / 'graph.json')
            graph_cache.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target / 'graph.json', graph_cache / 'graph.json')
            write_json(graph_cache / 'complete.json', dict(sha256=file_hash(graph_cache / 'graph.json')))
            self.progress('analysis', done, total, f'Completed product {pid}')
        if post_review:
            self.progress('analysis', total, total, 'Checking Claude review of locally classified uploads')
            self._child(runtime, 'post-review')
            state = _optional_json(runtime / SUBSCRIPTION_POST_STATE)
            if type(state.get('waiting')) is not bool:
                raise RuntimeError('Local Claude second pass did not confirm its result')
            if state['waiting']:
                raise ClaudePostEvidencePending('Claude post-review is awaited for the current upload revision')
        self.progress('keywords', 0, total, 'Rebuilding keywords against the complete product background')
        self._child(runtime, 'keywords')
        write_json(runtime / 'provenance.json', provenance)
        self.progress('export', 0, 1, 'Exporting complete model, aspect, map, keyword and flow assets')
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='snapshot-', dir=output.parent) as tmp:
            self._child(runtime, 'export', tmp)
            from export_snapshot import validate_snapshot
            validate_snapshot(Path(tmp), set(index['products']))
            from review_insights import add_review_insights
            add_review_insights(Path(tmp), rows, normalized, result_root)
            if output.exists():
                output.rmdir()
            Path(tmp).replace(output)  # same-volume rename: final output appears only after full validation
        self.progress('export', 1, 1, 'Complete snapshot ready for atomic publication')
        if shadow and eligible_requested and (runtime / 'hybrid-ready.json').is_file():
            try:
                self._child(runtime, 'hybrid')
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                # Keep API and environment diagnostics private and avoid failing the snapshot.
                _write_hybrid_summary(self.cache / 'hybrid', 'unavailable')
        result = dict(until=index['until'], checkpoint_id=self.model_id, source_commit=SOURCE_COMMIT, products=total)
        if reviewer_corrections:
            from reviewer_corrections import correction_digest

            result['review_corrections_sha256'] = correction_digest([row['id'] for row in reviewer_corrections])
        return result


def _child_prepare(runtime, repo, model_id):
    import pandas as pd
    from bibi_reviews.canonicalize_products import canonicalize
    from bibi_reviews.text_clean import clean_review, CLEAN_VERSION

    # Read original canonical data; every write goes to the dedicated runtime tree.
    baseline_copy = runtime / 'baseline-original.parquet'
    shutil.copy2(repo / CANONICAL, baseline_copy)
    original = pd.read_parquet(baseline_copy)
    original['product_name'] = original.get('product_name_original', original.product_name)
    original = original.drop(columns=['product_name_original'], errors='ignore')
    for col in ('created_at', 'source_updated_at'):
        original[col] = original[col].map(lambda x: x.isoformat() if hasattr(x, 'isoformat') else str(x))
    original = original.astype(object).where(pd.notna(original), None)
    records = original.to_dict('records')
    for row in records:
        validate_product_id(row['product_id'])
        row['related_review_id'] = row.get('related_review_id') or ''
        row['review_group_id'] = 'review:' + (row['related_review_id'] or row['review_id'])
    baseline = prepare_text(records, clean_review)
    uploads = read_json(runtime / 'uploads.json')
    merged = prepare_text(merge_records(records, uploads), clean_review)
    review_requests = runtime / REVIEWER_REQUESTS
    reviewer = {}
    if review_requests.is_file():
        requested = read_json(review_requests)
        if requested:
            from reviewer_corrections import bind_corrections

            reviewer = bind_corrections(requested, merged, clean_review)
            write_json(runtime / REVIEWER_BOUND, reviewer)
    df = pd.DataFrame(merged)
    for col in ('created_at', 'source_updated_at'):
        df[col] = pd.to_datetime(df[col], utc=True).dt.tz_convert('Asia/Seoul')
    df = df.sort_values(['product_id', 'created_at', 'review_id'], kind='stable').reset_index(drop=True)
    text = df[['review_id', 'product_id', 'analysis_text', 'purchase_id']].copy()
    text['clean_version'] = CLEAN_VERSION
    normal = df.drop(columns=['analysis_text', 'purchase_id'])
    canonical, mapping, aliases = canonicalize(normal)
    out = runtime / '2_preprocessing/output'
    (out / 'canonical_products').mkdir(parents=True, exist_ok=True)
    canonical.to_parquet(out / 'canonical_products/reviews_normal_canonical.parquet', index=False)
    normal.to_parquet(out / 'reviews_normal.parquet', index=False)
    text.to_parquet(out / 'analysis_text.parquet', index=False)
    mapping.to_csv(out / 'canonical_products/product_name_mapping.csv', index=False, encoding='utf-8-sig')
    aliases.to_csv(out / 'canonical_products/product_name_aliases.csv', index=False, encoding='utf-8-sig')
    by_product, old = defaultdict(list), defaultdict(list)
    for row in baseline:
        old[row['product_id']].append(row)
    for row in merged:
        by_product[row['product_id']].append(row)
    # Global dates also key maps; upstream summaries already read the current canonical data.
    index = dict(until=df.created_at.max().date().isoformat(), products={})
    for pid in mapping.sort_values(['product_review_count', 'product_id'], ascending=[False, True]).product_id:
        key = content_fingerprint(by_product[pid], model_id, SOURCE_COMMIT)
        index['products'][pid] = dict(fingerprint=key, reviews=len(by_product[pid]),
            unchanged=(key == content_fingerprint(old[pid], model_id, SOURCE_COMMIT)))
    write_json(runtime / 'input-index.json', index)
    try:
        from production_hybrid import load_product_corrections, review_key

        corrections = _matching_corrections(by_product, load_product_corrections, review_key)
        if corrections:
            write_json(runtime / PRODUCTION_CORRECTIONS, corrections)
    except (ImportError, OSError, ValueError, RuntimeError):
        pass
    subscription = subscription_hybrid_enabled()
    post_review = subscription_post_enabled() and os.environ.get('BIBI_SUBSCRIPTION_LOCAL_ONLY') != '1'
    early_claude = production_hybrid_enabled() or subscription
    if (hybrid_enabled() or early_claude or post_review) and (runtime / 'hybrid-candidates.json').is_file():
        try:
            candidates = read_json(runtime / 'hybrid-candidates.json')
            historic = baseline
            if post_review and not subscription:
                published = _published_uploads(runtime.parent) or ()
                historic = [*baseline, *(dict(row, analysis_text=clean_review(row['review_text_raw']))
                                         for row in published)]
            eligible = _filter_shadow_candidates(candidates, historic, merged,
                                                 allow_new_followups=early_claude or post_review)
            for pid, decisions in reviewer.items():
                if pid in eligible:
                    for decision in decisions.values():
                        eligible[pid].pop(decision['review_id'], None)
                    if not eligible[pid]:
                        del eligible[pid]
            if eligible or subscription or post_review:
                write_json(runtime / 'hybrid-ready.json', eligible)
            if post_review and subscription:
                # Pre-pass keeps accepted evidence for earlier publications; only new
                # sources can enter the second-pass exchange. Prior proposals persist separately.
                published = _published_uploads(runtime.parent) or ()
                prior = [dict(row, analysis_text=clean_review(row['review_text_raw'])) for row in published]
                write_json(runtime / 'post-review-ready.json', _filter_shadow_candidates(
                    eligible, prior, merged, allow_new_followups=True))
        except (OSError, AttributeError, KeyError, TypeError, ValueError):
            if subscription or post_review:
                raise RuntimeError('Cannot prepare a verified local Claude upload manifest') from None
            pass  # A malformed optional whitelist cannot stop the official run.


def _validate_result(folder, expected, checkpoint=None):
    """Reject partial/stale/misattributed model results before accepting a boundary."""
    report = read_json(folder / 'report.json')
    if report['reviews'] != len(expected) or (checkpoint and report['joint_model']['checkpoint_id'] != checkpoint):
        raise ValueError('Result review count or classifier checkpoint does not match input')
    count = 0
    with (folder / 'units.jsonl').open(encoding='utf-8') as stream:
        for line in stream:
            if not line.strip():
                continue
            unit = json.loads(line)
            row = expected[unit['review_id']]
            if unit.get('analysis_text') != row['analysis_text'] or unit.get('voice') != row['purchase_id']:
                raise ValueError('Result text or purchase provenance does not match canonical input')
            start, end = unit['start'], unit['end']
            if row['analysis_text'][start:end] != unit['unit']:
                raise ValueError('Unit offsets do not match canonical analysis text')
            count += 1
    if count != report['units']:
        raise ValueError('Result unit count is incomplete')


def _child_analyze(runtime, repo, model_id, pid):
    validate_product_id(pid)
    import pyarrow.parquet as pq
    from bibi_reviews.paths import ANALYSIS_TEXT
    expected = {r['review_id']: r for r in pq.read_table(ANALYSIS_TEXT,
                filters=[('product_id', '=', pid)]).to_pylist()}
    target = runtime / '6_analysis/results/daily' / pid
    info = read_json(runtime / 'input-index.json')['products'][pid]
    plan = None
    if info.get('analysis_policy'):
        selected = read_json(runtime / PRODUCT_ANALYSIS_PLAN)
        plan = selected['plan']
        if (selected['product_id'] != pid or plan['policy'] != info['analysis_policy']
                or _analysis_fingerprint(info['base_fingerprint'], plan) != info['fingerprint']):
            raise ValueError('Optional analysis plan does not match the selected product fingerprint')
    if plan is None and info['unchanged']:
        # Explicit upstream precedence, never directory mtime or a hardcoded exporter path.
        for run in ('484fc725cf46', '7110934fbf36'):
            source = repo / '6_analysis/results' / run / pid
            try:
                require_actual_file(source / 'report.json')
                # Empty units files are valid when the real classifier produced zero units.
                with (source / 'units.jsonl').open('rb') as f:
                    if f.read(120).startswith(b'version https://git-lfs.github.com/spec/v1'):
                        continue
                _validate_result(source, expected)
                target.mkdir(parents=True, exist_ok=True)
                for name in ProductCache.FILES:
                    shutil.copy2(source / name, target / name)
                return
            except (OSError, RuntimeError, ValueError, KeyError):
                pass
    import torch
    device = inference_device() or ('cuda' if torch.cuda.is_available() else 'cpu')
    if device == 'cuda' and not torch.cuda.is_available():
        raise RuntimeError('BIBI_DEVICE=cuda was selected but CUDA is unavailable; select cpu or auto for this analysis PC.')
    analyzer = _module('daily_analyzer', runtime / '6_analysis/analyze_product.py')
    model = analyzer.JointModel.load(analyzer.JOINT_MODEL, device=device)
    if model.checkpoint_id != model_id:
        raise ValueError('Loaded model checkpoint differs from preflight identity')
    embedder = analyzer.SentenceTransformer(str(analyzer.KURE_V1), device=device, local_files_only=True)
    analyzer.RESULTS_ROOT = runtime / '6_analysis/results/daily'
    if plan is None:
        analyzer.main(pid, model, embedder)
    else:
        try:
            from production_hybrid import install_annotation_hook, policy_version

            if policy_version() != plan['policy']:
                raise ValueError('Product analysis policy changed after preparation')
            if plan.get('reviewer_corrections'):
                from reviewer_corrections import correction_policy, install_correction_hook

                if correction_policy() != plan['reviewer_policy']:
                    raise ValueError('Reviewer correction policy changed after preparation')
                install_correction_hook(analyzer, plan['preprocessed'], plan['corrections'],
                                        plan['reviewer_corrections'])
            else:
                install_annotation_hook(analyzer, plan['preprocessed'], plan['corrections'])
            analyzer.main(pid, model, embedder)
        except Exception:
            if plan.get('reviewer_corrections'):
                raise RuntimeError('Required reviewer correction could not be applied') from None
            raise RuntimeError('Optional product analysis failed; retry with the standard path') from None
    _validate_result(target, expected, model_id)


def _write_hybrid_summary(cache, status, counters=None):
    try:
        write_json(cache / 'last-run.json', {'status': status, 'counters': counters or {}})
    except OSError:
        pass


def _child_hybrid(runtime, model_id):
    if not hybrid_enabled():
        return
    cache = runtime.parent / 'hybrid'
    try:
        from hybrid_preprocess import from_environment

        session = from_environment(cache)
        if session is None:
            _write_hybrid_summary(cache, 'not_configured')
            return
        eligible = read_json(runtime / 'hybrid-ready.json')
        if not eligible:
            return
        _validate_upload_whitelist(eligible)
        import torch

        device = inference_device() or ('cuda' if torch.cuda.is_available() else 'cpu')
        analyzer = _module('daily_hybrid_analyzer', runtime / '6_analysis/analyze_product.py')
        analyzer.RESULTS_ROOT = runtime / '6_analysis/results/daily'
        model = analyzer.JointModel.load(analyzer.JOINT_MODEL, device=device)
        if model.checkpoint_id != model_id:
            raise ValueError('Loaded shadow model checkpoint differs from preflight identity')
        for pid, review_hashes in eligible.items():
            session.inspect_product(analyzer, model, pid, review_hashes)
        counters = {name: value for name, value in session.finish().items()
                    if re.fullmatch(r'[a-z][a-z0-9_]{0,63}', name) and type(value) is int and value >= 0}
        _write_hybrid_summary(cache, 'completed', counters)
    except Exception:
        # Errors from API adapters may contain request or response material.
        _write_hybrid_summary(cache, 'unavailable')


def _child_preprocess(runtime):
    subscription = subscription_hybrid_enabled()
    if not production_hybrid_enabled() and not subscription:
        return
    try:
        eligible = read_json(runtime / 'hybrid-ready.json')
        _validate_upload_whitelist(eligible)
        cache = runtime.parent / 'hybrid'
        if subscription:
            from production_hybrid import build_subscription_preprocessed

            produced, waiting = build_subscription_preprocessed(runtime, cache, eligible)
            if type(waiting) is not bool:
                raise ValueError('Local Claude preprocessing state is invalid')
            if not waiting:
                write_json(runtime / PRODUCTION_PREPROCESSED, _approved_preprocessed(eligible, produced))
            write_json(runtime / SUBSCRIPTION_PREPROCESS_STATE, {'waiting': waiting})
            return
        from production_hybrid import build_preprocessed

        if eligible:
            produced = build_preprocessed(runtime, cache, eligible)
            accepted = _approved_preprocessed(eligible, produced)
            if accepted:
                write_json(runtime / PRODUCTION_PREPROCESSED, accepted)
    except Exception:
        # Providers may include the request text or credentials in an exception.
        if subscription:
            raise RuntimeError('Local Claude packet preparation failed') from None
        return


def _post_model_units(units, original):
    """Project audited off-boundary NEG labels onto the nearest overlapping packet unit."""
    summaries = [dict(id=index, aspects=dict(unit.get('aspect_sentiments', {})))
                 for index, unit in enumerate(units, 1)]
    positions = {(unit['start'], unit['end']): i for i,unit in enumerate(units)}
    for row in original:
        start, end = row['start'], row['end']
        negatives = {aspect: 'NEG' for aspect, state in row.get('aspect_sentiments', {}).items() if state == 'NEG'}
        if not negatives:
            continue
        index = positions.get((start, end))
        if index is None:
            overlaps = [min(unit['end'], end) - max(unit['start'], start) for unit in units]
            index = max(range(len(overlaps)), key=overlaps.__getitem__)
            if overlaps[index] <= 0:
                raise ValueError('Local negative evidence is outside the prepared review units')
        summaries[index]['aspects'].update(negatives)
    return summaries


def _post_review_items(runtime, eligible, model_id):
    """Build masked packets from exact eligible sources and already-scored units."""
    if not eligible:
        return []
    from bibi_reviews.units import units as segment
    from kiwipiepy import Kiwi
    from hybrid_preprocess import _vendor_input, supplied_units
    from post_review_selection import select_candidate
    from post_review_queue import model_signature, product_hint
    from production_hybrid import _candidate_rows

    expected = {(pid, rid) for pid, hashes in eligible.items() for rid in hashes}
    sources = {(pid, rid): row for pid, rid, row in _candidate_rows(eligible)}
    if sources.keys() != expected:
        raise ValueError('Could not bind every eligible review to its prepared source')
    score_rows = defaultdict(list)
    for pid, review_hashes in eligible.items():
        folder = runtime / '6_analysis/results/daily' / pid
        report = read_json(folder / 'report.json')
        if report['joint_model']['checkpoint_id'] != model_id:
            raise ValueError('Local result checkpoint differs from the current model')
        with (folder / 'units.jsonl').open(encoding='utf-8') as stream:
            for line in stream:
                if not line.strip():
                    continue
                unit = json.loads(line)
                rid = str(unit['review_id'])
                if rid not in review_hashes:
                    continue
                text = sources[pid, rid]['analysis_text']
                start, end = unit['start'], unit['end']
                if unit['checkpoint_id'] != model_id or str(unit['product_id']) != pid:
                    raise ValueError('Local unit checkpoint or product does not match the prepared source')
                if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text)
                        or unit['analysis_text'] != text or unit['unit'] != text[start:end]):
                    raise ValueError('Local unit offsets or text do not match the prepared source')
                score_rows[pid, rid].append(unit)
    kiwi = Kiwi(num_workers=1)
    items = []
    for (pid, rid), row in sorted(sources.items()):
        text = row['analysis_text']
        digest = eligible[pid][rid]
        if text_digest(row['review_text_raw']) != digest:
            raise ValueError('Eligible source hash differs from the prepared review')
        original = score_rows[pid, rid]
        spans = [list(pair) for pair in segment(kiwi, text, True)]
        priority = select_candidate(text, spans, original, row['rating'])
        if priority is None:
            continue
        units = supplied_units(text, original, spans)
        masked = _vendor_input(text, units)
        if not masked:
            continue
        title = product_hint(row['product_name'])
        items.append(dict(pid=pid, rid=rid, text_hash=digest, analysis_hash=text_digest(text),
                          spans=[[unit['start'], unit['end']] for unit in units],
                          payload=dict(product=title, units=masked), priority=priority,
                          checkpoint_id=model_id, model_units=_post_model_units(units, original),
                          model_signature=model_signature(original)))
    return items


def _child_post_review(runtime, model_id):
    if not subscription_post_enabled() or os.environ.get('BIBI_SUBSCRIPTION_LOCAL_ONLY') == '1':
        return
    try:
        from post_subscription_exchange import prepare_post_exchange
        from post_review_queue import CACHE_FILE, save_review_report

        automatic = subscription_hybrid_enabled()
        eligible = read_json(runtime / ('post-review-ready.json' if automatic else 'hybrid-ready.json'))
        _validate_upload_whitelist(eligible)
        env_key = 'BIBI_SUBSCRIPTION_POST_EXCHANGE_DIR' if automatic else 'BIBI_SUBSCRIPTION_EXCHANGE_DIR'
        exchange = Path(os.environ.get(env_key) or runtime.parent / 'hybrid/subscription-post')
        if automatic and exchange.resolve() == Path(os.environ.get('BIBI_SUBSCRIPTION_EXCHANGE_DIR')
                                                     or runtime.parent / 'hybrid/subscription').resolve():
            raise ValueError('The pre and post exchanges must have distinct state folders')
        batch_size = int(os.environ.get('BIBI_SUBSCRIPTION_BATCH_SIZE', '25'))
        items = _post_review_items(runtime, eligible, model_id)
        waiting = prepare_post_exchange(exchange, items, max_reviews=batch_size)
        if type(waiting) is not bool:
            raise ValueError('Invalid local Claude second-pass state')
        if not waiting:
            save_review_report(runtime.parent / 'hybrid' / CACHE_FILE, read_json(exchange / 'post-review-report.json'), items)
        write_json(runtime / SUBSCRIPTION_POST_STATE, {'waiting': waiting})
    except Exception:
        raise RuntimeError('Local Claude second-pass preparation failed') from None


def child_main(phase, runtime, repo, model_id, args):
    runtime, repo = Path(runtime), Path(repo)
    if phase in ('analyze', 'graph'):
        validate_product_id(args[0])
    if phase == 'prepare':
        _child_prepare(runtime, repo, model_id)
    elif phase == 'preprocess':
        _child_preprocess(runtime)
    elif phase == 'post-review':
        _child_post_review(runtime, model_id)
    elif phase == 'analyze':
        _child_analyze(runtime, repo, model_id, args[0])
    elif phase == 'hybrid':
        _child_hybrid(runtime, model_id)
    elif phase == 'graph':
        pid = args[0]
        info = read_json(runtime / 'input-index.json')
        target = runtime / '6_analysis/results/daily' / pid
        if info['products'][pid]['unchanged']:
            for run in ('484fc725cf46', '7110934fbf36'):
                source = repo / '6_analysis/results' / run / pid
                try:
                    require_actual_file(source / 'graph.json')
                    graph_data = read_json(source / 'graph.json')
                    if (file_hash(source / 'report.json') == file_hash(target / 'report.json')
                            and graph_data['data_until'] == info['until'] and graph_data['product_id'] == pid):
                        shutil.copy2(source / 'graph.json', target / 'graph.json')
                        return
                except (OSError, RuntimeError, ValueError, KeyError):
                    pass
        graph = _module('daily_graph', runtime / '8_dashboard/build_graph.py')
        require_actual_file(graph.KURE_V1 / 'config.json')
        import torch
        device = inference_device() or ('cuda' if torch.cuda.is_available() else 'cpu')
        if device == 'cuda' and not torch.cuda.is_available():
            raise RuntimeError('BIBI_DEVICE=cuda was selected but CUDA is unavailable; select cpu or auto for this analysis PC.')
        embedder = graph.SentenceTransformer(str(graph.KURE_V1), device=device, local_files_only=True)
        graph.build(args[0], embedder, 5, .5, 3000)
    elif phase == 'keywords':
        keywords = _module('daily_keywords', runtime / '8_dashboard/build_keywords.py')
        sys.argv = ['build_keywords.py', '--all-analysed']
        if keywords.main():
            raise RuntimeError('Upstream keyword generation was incomplete')
    elif phase == 'export':
        import export_snapshot
        export_snapshot.export_runtime(runtime, Path(args[0]), model_id)
    else:
        raise ValueError(f'Unknown child phase: {phase}')


if __name__ == '__main__':
    if len(sys.argv) < 6 or sys.argv[1] != '--child':
        raise SystemExit('This is a runner adapter; use runner.py after enrolling the analysis PC.')
    try:
        child_main(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6:])
    except ModuleNotFoundError as exc:
        raise SystemExit(f'Missing analysis-PC dependency: {exc.name}. Install the pinned BiBi requirements on that PC; this adapter never downloads or installs them.') from exc
