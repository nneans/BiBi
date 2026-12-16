"""Prepare and locally continue the pinned BiBi LoRA from approved review feedback."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unicodedata

from pipeline import MODEL, SOURCE_COMMIT, _upload_review_id, file_hash, normalize_uploads, prepare_text, read_json, write_json
from reviewer_corrections import UnmappableReviewerEvidence, bind_corrections, correction_digest, review_key, text_hash


PARENT_CHECKPOINT = '484fc725cf460e91da44f1f27da23de699293da05a21f64d822d49e6c4830d96'
REPLAY_FILE = '5_classifier/data/gold-units-expanded-20261104.jsonl'
REPLAY_SHA256 = '678d4a99a3bb0a883d8bd7155619117bfeb47d89e8cc8f18133446a142488483'
SPLITS = ('train', 'validation', 'test')
DECISIONS = ('correct', 'dismiss')
PREFERRED_PER_DECISION = 2


def normalization(text):
    return ' '.join(unicodedata.normalize('NFKC', text).casefold().split())


class Connections:
    def __init__(self):
        self.parents = {}

    def root(self, key):
        self.parents.setdefault(key, key)
        while self.parents[key] != key:
            self.parents[key] = self.parents[self.parents[key]]
            key = self.parents[key]
        return key

    def join(self, a, b):
        first, second = sorted((self.root(a), self.root(b)))
        self.parents[second] = first


def source_snapshot(review_export, correction_export):
    revision = review_export.get('revision')
    other_revision = correction_export.get('revision')
    if type(revision) is not int or type(other_revision) is not int or revision < 0 or revision != other_revision:
        raise ValueError('Review and correction revision do not match.')
    if any(review_export.get(key) != correction_export.get(key) for key in ('generation', 'processed_revision')):
        raise ValueError('Review and correction snapshot provenance does not match.')
    corrections = correction_export.get('corrections')
    if not isinstance(corrections, list) or any(not isinstance(row, dict) for row in corrections):
        raise ValueError('Invalid approved review snapshot.')
    if (correction_digest([row.get('id') for row in corrections]) != correction_export.get('corrections_sha256')
            or any(row.get('state', row.get('status', 'confirmed')) not in ('confirmed', 'applied')
                   for row in corrections)):
        raise ValueError('Approved review identities are incomplete, invalid or not confirmed.')
    if 'count' in correction_export and correction_export['count'] != len(corrections):
        raise ValueError('Approved review count differs from the frozen snapshot.')
    targets = {row.get('review_id') for row in corrections if isinstance(row.get('review_id'), str)}
    if len(targets) != len(corrections) or not all(targets):
        raise ValueError('The frozen snapshot must contain exactly one current approval per review.')
    raw_rows = review_export.get('rows')
    if not isinstance(raw_rows, list):
        raise ValueError('Invalid frozen reviews.')
    related = Connections()
    relevant = []
    for entry in raw_rows:
        if (not isinstance(entry, list) or len(entry) != 2 or not isinstance(entry[0], str)
                or not isinstance(entry[1], dict)):
            raise ValueError('Invalid frozen review row.')
        key, row = entry
        from_key = key[1:] if key.startswith('#') else ''
        from_record = row.get('review_id')
        rid = from_record.strip() if isinstance(from_record, str) and from_record.strip() else from_key
        anchor = row.get('related_review_id')
        if rid and isinstance(anchor, str) and anchor.strip():
            related.join(rid, anchor.strip())
        if ({rid, from_key} & targets):
            relevant.append(entry)
    return corrections, related, relevant


def evidence_units(row, spans, evidence):
    text = row['analysis_text']
    result = []
    for start, end in spans:
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
            raise ValueError('Original Kiwi segmentation supplied invalid offsets.')
        if not text[start:end].strip():
            continue
        identity = json.dumps([row['product_id'], row['review_id'], text, start, end], ensure_ascii=False)
        result.append(dict(start=start, end=end, unit=text[start:end], unit_id=text_hash(identity),
                           offset_basis='analysis_text', analysis_text=text, aspect_sentiments={}))
    if not result:
        return None
    for match in evidence:
        owners = [unit for unit in result if unit['start'] <= match['start'] and match['end'] <= unit['end']]
        if len(owners) != 1:
            return None  # The approved phrase cannot label multiple Kiwi units safely.
        owners[0]['aspect_sentiments'][match['aspect']] = 'NEG'
    return result


def prior_ids(row):
    return {str(value).removeprefix('review:') for field in ('review_id', 'purchase_id', 'voice')
            if (value := row.get(field))}


def prior_texts(row, cleaner):
    return {normalization(cleaner(row[field])) for field in ('review_text', 'unit') if row.get(field)}


def verified_training_sources(corrections, relevant, cleaner, counts):
    approvals = {row['review_id']: row for row in corrections}
    grouped = defaultdict(list)
    for key, row in relevant:
        rid = _upload_review_id(key, row)
        decision = approvals.get(rid)
        if decision is None or str(row.get('pid') or '').strip() != decision.get('product_id'):
            raise ValueError('Approved decision and the frozen source review identity differ.')
        grouped[rid].append((key, row))
    selected, bound = [], {}
    for rid, decision in approvals.items():
        if not grouped.get(rid):
            raise ValueError('Approved decision refers to a missing source review.')
        key, row = grouped[rid][0]
        pid = decision['product_id']
        raw = row.get('raw_txt', row.get('txt'))
        if not isinstance(raw, str):
            raise ValueError('Approved source review body is invalid.')
        text = cleaner(raw)
        minimal = dict(review_id=rid, product_id=pid, review_text_raw=raw, analysis_text=text)
        try:
            evidence = bind_corrections([decision], [minimal], cleaner)[pid][review_key(pid, rid, text)]
        except UnmappableReviewerEvidence:
            counts['unmappable_normalized_quote_review'] += 1
            continue
        timestamp, rating = row.get('t'), row.get('r')
        link = row.get('related_review_id')
        if (not isinstance(row.get('name'), str) or not row['name'].strip()
                or type(timestamp) not in (int, float) or not 946684800000 <= timestamp <= 4102444800000
                or isinstance(rating, bool) or rating not in (1, 2, 3, 4, 5)
                or (row.get('rel') == 1 and not (isinstance(link, str) and link.strip()))):
            counts['unresolved_source_metadata'] += 1
            continue
        selected.append([key, row])
        bound[rid] = evidence
    return prepare_text(normalize_uploads(selected), cleaner), bound


def prepare_dataset(review_export, correction_export, original, cleaner, segment, *, evidence_visible=None):
    corrections, related, relevant = source_snapshot(review_export, correction_export)
    counts = Counter(frozen_approvals=len(corrections))
    uploads, bound = verified_training_sources(corrections, relevant, cleaner, counts)
    by_identity = {(row['product_id'], row['review_id']): row for row in uploads}
    gold_roots = defaultdict(set)
    gold_texts = set()
    for row in original:
        for value in prior_ids(row):
            gold_roots[related.root(value)].add(value)
        gold_texts.update(prior_texts(row, cleaner))
    by_text = defaultdict(list)
    for correction in sorted(corrections, key=lambda row: (row['product_id'], row['review_id'])):
        pid, rid = correction['product_id'], correction['review_id']
        row = by_identity.get((pid, rid))
        if row is None:
            continue
        text = row['analysis_text']
        voice = related.root(rid)
        purchase = str(row['purchase_id']).removeprefix('review:')
        purchase_root = related.root(purchase)
        decision = bound[rid]
        units = evidence_units(row, segment(text), decision['evidence'])
        if units is None:
            counts['unmappable_quote_review'] += 1
            continue
        if evidence_visible is not None and any(unit['aspect_sentiments'] and not evidence_visible(unit['unit'])
                                                for unit in units):
            counts['overlength_evidence_review'] += 1
            continue
        normalized_texts = {normalization(unit['unit']) for unit in units} | {normalization(text)}
        trained_ids = gold_roots.get(voice, set()) | gold_roots.get(purchase_root, set())
        train_only = bool(trained_ids or normalized_texts & gold_texts)
        counts['prior_supervised_overlap'] += train_only
        split_keys = [('product', pid), ('voice', voice), ('voice', purchase_root)]
        split_keys += [('text', value) for value in sorted(normalized_texts)]
        review = dict(product_id=pid, review_id=rid, purchase_id=row['purchase_id'], raw_sha256=row['text_hash'],
                      decision=correction['decision'], units=units, split_keys=sorted(set(split_keys)),
                      train_only=train_only, replay_ids=sorted(trained_ids | {rid, purchase, voice, purchase_root}))
        by_text[normalization(text)].append(review)
    prepared = []
    for _, copies in sorted(by_text.items()):
        signatures = {json.dumps([r['decision'], [(normalization(u['unit']), u['aspect_sentiments'])
                                   for u in r['units']]], sort_keys=True) for r in copies}
        if len(signatures) > 1:
            counts['conflicting_duplicate_reviews'] += len(copies)
            continue
        chosen, *duplicates = copies
        chosen['split_keys'] = sorted({key for row in copies for key in row['split_keys']})
        chosen['train_only'] = any(row['train_only'] for row in copies)
        chosen['replay_ids'] = sorted({value for row in copies for value in row['replay_ids']})
        prepared.append(chosen)
        counts['identical_duplicate_reviews'] += len(duplicates)
    counts['eligible_reviews'] = len(prepared)
    return prepared, dict(counts)


def split_examples(rows, seed):
    ordered = sorted(rows, key=lambda row: (row['product_id'], row['review_id']))
    owner = {}
    linked = Connections()
    for index, row in enumerate(ordered):
        for key in map(tuple, row['split_keys']):
            linked.join(index, owner.setdefault(key, index))
    groups = defaultdict(list)
    for index, row in enumerate(ordered):
        groups[linked.root(index)].append(row)
    forced, components = [], []
    for group in groups.values():
        if any(row.get('train_only') for row in group):
            forced.extend(group)
        else:
            components.append(group)
    forced_correct = any(r['decision'] == 'correct' for r in forced)
    if forced and len(components) <= 2:
        independent = sorted(components, key=lambda group: (any(r['decision'] == 'correct' for r in group),
                                                             len(group)), reverse=True)
        if independent and not forced_correct and any(r['decision'] == 'correct' for r in independent[0]):
            forced.extend(independent.pop(0))
        return {'train': forced, 'validation': independent[1] if len(independent) == 2 else [],
                'test': independent[0] if independent else []}
    if len(components) <= 1:
        return {'train': ordered, 'validation': [], 'test': []}
    if len(components) == 2:
        train, test = sorted(components, key=lambda rows: (
            any(r['decision'] == 'correct' for r in rows), len(rows)), reverse=True)
        return {'train': train, 'validation': [], 'test': test}
    first = max(1, min(len(components) - 2, round(.6 * len(components))))
    second = max(first + 1, min(len(components) - 1, round(.8 * len(components))))
    best = None
    has_correct = any(row['decision'] == 'correct' for row in rows)
    for attempt in range(128):
        shuffled = components[:]
        random.Random(seed + attempt).shuffle(shuffled)
        partitions = [shuffled[:first], shuffled[first:second], shuffled[second:]]
        partitions = [[row for group in bucket for row in group] for bucket in partitions]
        partitions[0] = forced + partitions[0]
        decisions = [Counter(r['decision'] for r in bucket) for bucket in partitions]
        cost = (
            has_correct and not decisions[0]['correct'],
            sum(max(0, PREFERRED_PER_DECISION - count[decision]) for count in decisions for decision in DECISIONS),
            sum(abs(len(rows) * ratio - len(part)) for ratio, part in zip((.6, .2, .2), partitions, strict=True)),
            attempt,
        )
        if best is None or cost < best[0]:
            best = (cost, partitions)
    return dict(zip(SPLITS, best[1], strict=True))


def replay_rows(original, splits, seed, limit, cleaner):
    heldout_products = {value for named in ('validation', 'test') for row in splits[named]
                        for kind, value in row['split_keys'] if kind == 'product'}
    blocked_ids = {value for row in splits['train'] for value in row['replay_ids']}
    blocked_text = {value for row in splits['train'] for kind, value in row['split_keys'] if kind == 'text'}
    eligible = [row for row in original if str(row['product_id']) not in heldout_products
                and not prior_ids(row) & blocked_ids and not prior_texts(row, cleaner) & blocked_text]
    rng = random.Random(seed)
    rng.shuffle(eligible)
    return eligible[:limit]


def inference_units(reviews):
    return [dict(unit, product_id=review['product_id'], review_id=review['review_id'])
            for review in reviews for unit in review['units']]


def build_examples(reviews, predict, normalize, aspects):
    units = inference_units(reviews)
    counts = Counter(approved_positive_units=0, approved_suppressed_cells=0)
    if not units:
        return [], [], dict(counts)
    decisions = {review['review_id']: {a for u in review['units'] for a in u['aspect_sentiments']}
                 for review in reviews}
    text_ground_truth = defaultdict(set)
    for unit in units:
        text_ground_truth[normalization(unit['unit'])].update(unit['aspect_sentiments'])
    examples, strengths, seen = [], [], set()
    for unit, outcome in zip(units, predict(units), strict=True):
        expected = unit['aspect_sentiments']
        mask = [outcome.get(a) == 'NEG' and a not in decisions[unit['review_id']]
                and a not in text_ground_truth[normalization(unit['unit'])] for a in aspects]
        identity = (normalization(unit['unit']), tuple(sorted(expected)), tuple(mask))
        if identity in seen or not (expected or any(mask)):
            continue
        seen.add(identity)
        if expected:
            gold = dict(unit=unit['unit'], aspects=sorted(expected), known_aspects=sorted(expected),
                        aspect_sentiments=expected, aspect_source='human', aspect_confirmed=True)
            example = normalize([gold], aspects)[0]
            strengths.append(example)
            counts['approved_positive_units'] += 1
        else:
            example = dict(unit=unit['unit'], aspect_target=[0.] * len(aspects), aspect_mask=[0.] * len(aspects),
                           aspect_sentiment_target=[-100] * len(aspects))
        examples.append(dict(example, suppress_negative=mask))
        counts['approved_suppressed_cells'] += sum(mask)
    return examples, strengths, dict(counts)


def evaluate_pairs(reviews, annotate, model):
    if not reviews:
        return {}
    by_review = defaultdict(set)
    for row in annotate(inference_units(reviews), model):
        by_review[row['review_id']].update(aspect for aspect, value in row['aspect_sentiments'].items()
                                           if value == 'NEG')
    return {r['review_id']: ({a for u in r['units'] for a in u['aspect_sentiments']},
                             by_review[r['review_id']]) for r in reviews}


def metrics(baseline, candidate):
    if not baseline:
        return {'status': 'unavailable', 'reviews': 0}
    complaints = sum(bool(gold) for gold, _ in baseline.values())
    controls = len(baseline) - complaints
    complaint_metrics = dict(fn_before=0, fn_after=0, newly_missed=0, recovered=0,
                             reason_exact_before=0, reason_exact_after=0,
                             reason_omissions_before=0, reason_omissions_after=0,
                             spurious_reasons_before=0, spurious_reasons_after=0)
    control_metrics = dict(fp_before=0, fp_after=0, new_false_positives=0, recovered_false_positives=0)
    for rid, (gold, previous) in baseline.items():
        found = candidate[rid][1]
        if gold:
            complaint_metrics['fn_before'] += not previous
            complaint_metrics['fn_after'] += not found
            complaint_metrics['newly_missed'] += bool(previous) and not found
            complaint_metrics['recovered'] += not previous and bool(found)
            complaint_metrics['reason_exact_before'] += gold == previous
            complaint_metrics['reason_exact_after'] += gold == found
            complaint_metrics['reason_omissions_before'] += len(gold - previous)
            complaint_metrics['reason_omissions_after'] += len(gold - found)
            complaint_metrics['spurious_reasons_before'] += len(previous - gold)
            complaint_metrics['spurious_reasons_after'] += len(found - gold)
        else:
            control_metrics['fp_before'] += bool(previous)
            control_metrics['fp_after'] += bool(found)
            control_metrics['new_false_positives'] += not previous and bool(found)
            control_metrics['recovered_false_positives'] += bool(previous) and not found
    if not complaints:
        complaint_metrics = dict.fromkeys(complaint_metrics)
    if not controls:
        control_metrics = dict.fromkeys(control_metrics)
    return dict(**control_metrics, **complaint_metrics,
                status='measured' if complaints and controls else 'partial', reviews=len(baseline),
                actual_complaints=complaints, actual_noncomplaints=controls)


def fit(repo, out, original, splits, args):
    import torch
    import torch.nn.functional as functional
    from bibi_reviews.joint_data import normalize_aspect_rows, supervision_counts
    from bibi_reviews.joint_inference import annotate_units
    from bibi_reviews.joint_lora import JointModel, fingerprint, joint_loss
    from bibi_reviews.paths import BACKBONE_ENCODER
    from bibi_reviews.text_clean import clean_review

    torch.set_num_threads(args.threads)
    torch.manual_seed(args.seed)
    torch.use_deterministic_algorithms(True)
    backbone = BACKBONE_ENCODER.resolve()
    model = JointModel.load(repo / MODEL, base_dir=backbone, device='cpu')
    if model.checkpoint_id != PARENT_CHECKPOINT:
        raise ValueError('The local pretrained joint model does not match the pinned BiBi checkpoint.')
    aspects = model.info['aspect_labels']
    model.info['base_dir'] = str(backbone)
    for config in model.encoder.peft_config.values():
        config.inference_mode = False
        config.base_model_name_or_path = str(backbone)
    adapter, heads = [], []
    for name, parameter in model.named_parameters():
        head = name.startswith(('aspect_head.', 'sentiment_head.'))
        lora = name.startswith('encoder.') and ('.lora_A.' in name or '.lora_B.' in name)
        parameter.requires_grad_(head or lora)
        if head or lora:
            (heads if head else adapter).append(parameter)
    if not adapter or not heads:
        raise ValueError('LoRA adapter and joint classification heads must both be trainable.')
    prediction = lambda rows: [r['aspect_sentiments'] for r in annotate_units(rows, model)]
    feedback, added, counts = build_examples(splits['train'], prediction, normalize_aspect_rows, aspects)
    if not feedback:
        raise ValueError('The training approvals did not supply any usable complaint or correction targets.')
    replay = replay_rows(original, splits, args.seed, args.replay, clean_review)
    examples = (normalize_aspect_rows(replay, aspects) if replay else []) + feedback
    reference = {name: evaluate_pairs(splits[name], annotate_units, model) for name in ('validation', 'test')}
    optimizer = torch.optim.AdamW([dict(params=adapter, lr=1e-5), dict(params=heads, lr=2e-5)], weight_decay=.01)
    negative = model.info['sentiment_labels'].index('NEG')
    others = [index for index, name in enumerate(model.info['sentiment_labels']) if name != 'NEG']
    no_suppression = [False] * len(aspects)
    previous = [p.detach().clone() for p in adapter + heads]
    history = []
    model.train()
    for epoch in range(args.epochs):
        order = list(examples)
        random.Random(args.seed + epoch).shuffle(order)
        losses = []
        for start in range(0, len(examples), args.batch_size):
            batch = order[start:start + args.batch_size]
            optimizer.zero_grad(set_to_none=True)
            outputs = model(model.encode([row['unit'] for row in batch]))
            mask = torch.tensor([row.get('suppress_negative', no_suppression) for row in batch], dtype=torch.bool)
            logits = outputs['sentiment'][mask]
            loss = (.35 * functional.softplus(logits[:, negative] -
                    torch.logsumexp(logits[:, others], dim=1)).mean()) if logits.numel() else 0.
            if any(any(row['aspect_mask']) for row in batch):
                loss = loss + joint_loss(outputs, batch)
            if not torch.isfinite(loss):
                raise ValueError('Training produced a non-finite loss.')
            loss.backward()
            torch.nn.utils.clip_grad_norm_(adapter + heads, 1.)
            optimizer.step()
            losses.append(loss.item())
        history.append(dict(epoch=epoch + 1, steps=len(losses), loss=sum(losses) / len(losses)))
    changes = [bool(torch.any(p.detach() != old)) for p, old in zip(adapter + heads, previous, strict=True)]
    if not any(changes[:len(adapter)]) or not any(changes[len(adapter):]):
        raise ValueError('Training did not update the LoRA adapter and classification heads.')
    model.eval()
    if added:
        support = supervision_counts(added, len(aspects))
        for name, values in support.items():
            if name == 'aspect_sentiment_counts':
                model.info['training'][name] = [[a + b for a, b in zip(left, right, strict=True)]
                                                for left, right in zip(model.info['training'][name], values, strict=True)]
            else:
                inherited = model.info['training'].get(name)
                if inherited is not None:
                    model.info['training'][name] = [a + b for a, b in zip(inherited, values, strict=True)]
    comparisons = {name: metrics(old, evaluate_pairs(splits[name], annotate_units, model))
                   for name, old in reference.items()}
    result = dict(parent_checkpoint_id=PARENT_CHECKPOINT, examples=counts, replay_units=len(replay), seed=args.seed,
                  history=history, assessment=comparisons, auto_promoted=False)
    model.info['status'] = 'approved-feedback-training-candidate'
    checkpoint = out / 'checkpoint-candidate'
    with tempfile.TemporaryDirectory(prefix='candidate-', dir=out) as folder:
        staging = Path(folder) / 'checkpoint'
        model.save(staging, {'approved_feedback': result})
        identity = hashlib.sha256(json.dumps(fingerprint(staging), sort_keys=True).encode()).hexdigest()
        result['checkpoint_id'] = text_hash(identity + file_hash(staging / 'heads.pt'))
        result['files'] = {path.name: file_hash(path) for path in sorted(staging.iterdir()) if path.is_file()}
        staging.rename(checkpoint)
    write_json(out / 'training-result.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'fit'))
    parser.add_argument('--review-export', type=Path, required=True)
    parser.add_argument('--review-corrections', type=Path, required=True)
    parser.add_argument('--repo', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seed', type=int, default=20261124)
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--epochs', type=int, choices=(1, 2), default=1)
    parser.add_argument('--replay', type=int, default=1100)
    parser.add_argument('--batch-size', type=int, default=16)
    args = parser.parse_args()
    repo, out = args.repo.resolve(), args.output.resolve()
    if out == repo or repo in out.parents or out.exists() or min(args.threads, args.replay, args.batch_size) <= 0:
        parser.error('Choose a new private output directory outside BiBi and positive training options.')
    commit = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    dirty = subprocess.check_output(['git', '-C', str(repo), 'status', '--porcelain', '--untracked-files=no'], text=True)
    if commit != SOURCE_COMMIT or dirty.strip():
        parser.error('Use the clean pinned BiBi source checkout.')
    replay = repo / REPLAY_FILE
    if file_hash(replay) != REPLAY_SHA256:
        parser.error('Original gold file does not match the pinned BiBi training data.')
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1',
                      TOKENIZERS_PARALLELISM='false')
    sys.path.insert(0, str(repo / 'src'))
    from bibi_reviews.text_clean import clean_review
    from bibi_reviews.units import units
    from bibi_reviews.paths import BACKBONE_ENCODER
    from kiwipiepy import Kiwi
    from transformers import AutoTokenizer

    original = [json.loads(line) for line in replay.read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    kiwi = Kiwi(num_workers=1)
    tokenizer = AutoTokenizer.from_pretrained(str(BACKBONE_ENCODER), local_files_only=True)
    max_length = read_json(repo / MODEL / 'joint.json')['max_length']
    if type(max_length) is not int or max_length < 2:
        parser.error('Invalid token limit in the pinned BiBi model.')
    reviewed, approved = read_json(args.review_export), read_json(args.review_corrections)
    dataset, excluded = prepare_dataset(reviewed, approved, original, clean_review,
                                        lambda text: units(kiwi, text, True),
                                        evidence_visible=lambda text: len(tokenizer(text, add_special_tokens=True,
                                            truncation=False, verbose=False)['input_ids']) <= max_length)
    splits = split_examples(dataset, args.seed)
    summary = {name: dict(Counter(row['decision'] for row in splits[name])) for name in SPLITS}
    ready = bool(splits['train'])
    receipt = dict(source_commit=SOURCE_COMMIT, parent_checkpoint_id=PARENT_CHECKPOINT, revision=reviewed['revision'],
                   review_export_sha256=file_hash(args.review_export), approved_export_sha256=file_hash(args.review_corrections),
                   original_replay_sha256=REPLAY_SHA256, corrections_sha256=approved['corrections_sha256'],
                   fit_ready=ready, counts=excluded, split_counts=summary,
                   seed=args.seed)
    out.mkdir(parents=True, exist_ok=False)
    write_json(out / 'preparation.json', receipt)
    for name in SPLITS:
        write_json(out / f'{name}.json', splits[name])
    print(json.dumps(receipt, ensure_ascii=True), flush=True)
    if args.action == 'fit':
        if not ready:
            parser.exit(2, 'No eligible approved training reviews remain after validating the evidence and source overlap.\n')
        result = fit(repo, out, original, splits, args)
        print(json.dumps({key: result[key] for key in ('checkpoint_id', 'assessment')}, ensure_ascii=True))


if __name__ == '__main__':
    main()
