"""Paired held-out comparison: human negative detection and separate AI aspect/sentiment reference."""
import argparse
from collections import Counter
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import time

from bibi_reviews import paths
from bibi_reviews.joint_data import normalize_aspect_rows

_spec = importlib.util.spec_from_file_location('joint_cv_scoring', Path(__file__).with_name('cv.py'))
cv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cv)


def read_jsonl(path):
    return [json.loads(s) for s in path.read_text(encoding='utf-8').splitlines() if s.strip()]


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def compatible_backbone(source, expected, target):
    """Restore proven Git newline changes without weakening the model's hash check."""
    from bibi_reviews.joint_lora import fingerprint

    if any(Path(name).name != name or ':' in name for name in expected):
        raise ValueError('Invalid backbone fingerprint filename')
    actual = fingerprint(source)
    if actual == expected:
        return source
    if target.exists():
        if fingerprint(target) != expected:
            raise ValueError('Existing compatibility backbone fingerprint mismatch')
        return target
    replacements = {}
    for name, digest in expected.items():
        if actual.get(name) == digest:
            continue
        path = source / name
        if path.suffix not in {'.json', '.txt'} or not path.is_file():
            raise ValueError(f'Backbone fingerprint mismatch: {name}')
        lf = path.read_bytes().replace(b'\r\n', b'\n')
        replacement = next((data for data in [lf, lf.replace(b'\n', b'\r\n')]
                            if hashlib.sha256(data).hexdigest() == digest), None)
        if replacement is None:
            raise ValueError(f'Backbone fingerprint mismatch beyond newlines: {name}')
        replacements[name] = replacement
    target.mkdir(parents=True)
    for name in expected:
        if name in replacements:
            (target / name).write_bytes(replacements[name])
        else:
            try:
                os.link(source / name, target / name)
            except OSError:
                shutil.copyfile(source / name, target / name)
    if fingerprint(target) != expected:
        raise ValueError('Restored backbone fingerprint mismatch')
    return target


def unit_sentiment(prediction):
    labels = set(prediction['aspect_sentiments'].values())
    if 'NEG' in labels or 'MIXED' in labels:
        return 'NEG'
    if 'POS' in labels:
        return 'POS'
    if not labels or labels == {'NONE'}:
        return 'NONE'
    return 'ABSTAIN'


def score_human(answers, predictions):
    valid = [a for a in answers if a['sentiment'] in {'POS', 'NEG', 'NONE'} and not a.get('other_product')]
    missing = {a['id'] for a in valid} - set(predictions)
    if missing:
        raise ValueError(f'Human comparison has missing prediction IDs: {sorted(missing)}')
    counts, correct, abstain, confusion = Counter(), 0, 0, Counter()
    for a in valid:
        predicted = unit_sentiment(predictions[a['id']])
        truth, said = a['sentiment'] == 'NEG', predicted == 'NEG'
        counts['tp' if truth and said else 'fp' if said else 'fn' if truth else 'tn'] += 1
        correct += predicted == a['sentiment']
        abstain += predicted == 'ABSTAIN'
        confusion[a['sentiment'], predicted] += 1
    return {'units': len(valid), 'excluded': [a['id'] for a in answers if a not in valid],
            'label_counts': dict(Counter(a['sentiment'] for a in valid)),
            'negative': cv.prf(counts['tp'], counts['fp'], counts['fn']),
            'negative_tn': counts['tn'], 'unit_accuracy': correct / len(valid) if valid else None,
            'abstentions': abstain,
            'confusion': {f'{a}->{b}': n for (a, b), n in sorted(confusion.items())}}


def reference_rows(inputs, checked, labels):
    by_id = {r['id']: r for r in checked}
    if len(by_id) != len(checked) or set(by_id) != {r['id'] for r in inputs}:
        raise ValueError('Reference ID coverage mismatch')
    rows, excluded = [], []
    for item in inputs:
        ref = by_id[item['id']]
        unknown = set(ref.get('u', []))
        if not unknown <= set(labels) or unknown & set(ref['s']):
            raise ValueError('Invalid reference unknown masks')
        if unknown == set(labels) and not ref['s']:
            excluded.append(item['id'])
            continue
        rows.append({**item, 'aspects': list(ref['s']), 'aspect_sentiments': ref['s'],
                     'known_aspects': [a for a in labels if a not in unknown],
                     'aspect_source': 'project_gold', 'aspect_confirmed': True, 'human_verified': False,
                     'label_source': 'independent_ai_evaluation_reference'})
    return normalize_aspect_rows(rows, labels), excluded


def score_reference(gold, predicted, labels):
    aspect, sentiment, opinion = cv.score(gold, [predicted[r['id']] for r in gold], labels)
    total = sum((aspect[a] for a in labels), Counter())
    per_aspect = {a: cv.prf(aspect[a]['tp'], aspect[a]['fp'], aspect[a]['fn']) for a in labels}
    f1s = [v['f1'] for v in per_aspect.values() if v['f1'] is not None]
    return {'units': len(gold), 'aspect_micro': cv.prf(total['tp'], total['fp'], total['fn']),
            'aspect_macro_f1': sum(f1s) / len(f1s) if f1s else None, 'per_aspect': per_aspect,
            'sentiment_accuracy_given_gold_aspect': sentiment['right'] / sum(sentiment.values()) if sentiment else None,
            'sentiment_cells': sum(sentiment.values()),
            'opinion': cv.prf(opinion['tp'], opinion['fp'], opinion['fn'])}


def check_model_protocol(info, protocol, expected_units, training_sha=None):
    training = info['training']
    if (training['units'] != expected_units
            or any(training.get(k) != protocol[k] for k in ['epochs', 'batch_size', 'lr', 'seed', 'balance_aspects'])
            or any(info.get(k) != protocol[k] for k in ['aspect_threshold', 'sentiment_threshold'])
            or (training_sha is not None and training.get('data_sha256') != training_sha)):
        raise ValueError('Model training data, settings or thresholds differ from frozen protocol')


def compare(old_model, new_model, evaluation, output, device='cpu'):
    import pandas as pd
    import torch
    from bibi_reviews.aspect_schema import aspect_profile
    from bibi_reviews.joint_inference import annotate_units
    from bibi_reviews.joint_lora import JointModel

    if output.exists():
        raise FileExistsError('Use a new comparison output directory')
    sheet_path, answers_path = paths.GOLD_DIR / 'test-sheet/sheet.json', paths.GOLD_DIR / 'test-sheet/answers.jsonl'
    protocol_path = evaluation / 'protocol.json'
    source_paths = [evaluation / 'input.jsonl', evaluation / 'reference-draft.jsonl',
                    evaluation / 'reference-review.jsonl', sheet_path, answers_path, protocol_path]
    source_hashes = {str(p): sha(p) for p in source_paths}
    inputs = read_jsonl(evaluation / 'input.jsonl')
    input_ids = {r['id'] for r in inputs}
    if len(input_ids) != len(inputs):
        raise ValueError('Duplicate evaluation IDs')
    sheet = json.loads(sheet_path.read_text(encoding='utf-8'))['items']
    if input_ids != {r['id'] for r in sheet}:
        raise ValueError('Evaluation inputs must cover the fixed sheet')
    for item in sheet:
        source = next(r for r in inputs if r['id'] == item['id'])
        if source['unit'] != item['unit'] or source['review'] != item['review']:
            raise ValueError('Evaluation input text differs from the fixed sheet')
    answers = list({a['id']: a for a in read_jsonl(answers_path)}.values())
    if not {a['id'] for a in answers} <= input_ids:
        raise ValueError('Human answer ID is outside evaluation sheet')
    labels = [a['code'] for a in aspect_profile()['aspects']]
    checked = read_jsonl(evaluation / 'reference-review.jsonl')
    gold, excluded = reference_rows(inputs, checked, labels)
    protocol = json.loads(protocol_path.read_text(encoding='utf-8'))
    training_path = paths.ROOT / protocol['training_data']
    if sha(training_path) != protocol['training_sha256']:
        raise ValueError('Training data changed after protocol freeze')
    expanded = read_jsonl(training_path)
    base_path = paths.CLASSIFIER / 'data/gold-units.jsonl'
    source_hashes.update({str(p): sha(p) for p in [training_path, base_path]})
    base = read_jsonl(base_path)
    links = pd.read_parquet(paths.ANALYSIS_TEXT, columns=['review_id', 'purchase_id']).set_index('review_id').purchase_id.to_dict()
    test_purchases = {links[r['review_id']] for r in sheet}
    if test_purchases & {links[r['review_id']] for r in base + expanded}:
        raise ValueError('Test purchases overlap model training data')
    norm = lambda s: re.sub(r'\s+', ' ', s).strip()
    trained_texts = {norm(r['unit']) for r in base + expanded}
    unseen_ids = {r['id'] for r in inputs if norm(r['unit']) not in trained_texts}
    unseen_gold = [r for r in gold if r['id'] in unseen_ids]
    for folder, expected, data_sha in [(old_model, len(base), source_hashes[str(base_path)]),
                                      (new_model, len(expanded), protocol['training_sha256'])]:
        check_model_protocol(json.loads((folder / 'joint.json').read_text(encoding='utf-8')),
                             protocol, expected, data_sha)
    torch.set_num_threads(4)
    scores, predictions = {}, {}
    output.mkdir(parents=True)
    for name, folder in [('old', old_model), ('expanded', new_model)]:
        started = time.perf_counter()
        info = json.loads((folder / 'joint.json').read_text(encoding='utf-8'))
        base_dir = compatible_backbone(paths.BACKBONE_ENCODER, info['base_fingerprint'],
                                      paths.ROOT.parent / 'tmp' / f'bibi-backbone-compat-{name}-20261104')
        model = JointModel.load(folder, base_dir=base_dir, device=device)
        if model.info['aspect_labels'] != labels:
            raise ValueError('Model aspect schema differs from evaluation')
        raw = annotate_units(inputs, model)
        predicted = {r['id']: {**r, 'threshold': model.info['aspect_threshold']} for r in raw}
        predictions[name] = predicted
        scores[name] = {'checkpoint_id': model.checkpoint_id, 'model': str(folder),
            'inference_backbone': str(base_dir), 'base_fingerprint': model.info['base_fingerprint'],
            'training': {k: model.info['training'].get(k) for k in ['units', 'epochs', 'batch_size', 'lr', 'seed',
                                                                  'balance_aspects', 'data_sha256']},
            'thresholds': {k: model.info[k] for k in ['aspect_threshold', 'sentiment_threshold']},
            'human': score_human(answers, predicted),
            'human_unseen_text': score_human([a for a in answers if a['id'] in unseen_ids], predicted),
            'ai_reference': score_reference(gold, predicted, labels),
            'ai_reference_unseen_text': score_reference(unseen_gold, predicted, labels),
            'seconds': time.perf_counter() - started}
        (output / f'predictions-{name}.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in raw), encoding='utf-8')
        del model
        print(json.dumps({'model': name, 'human': scores[name]['human'],
                          'ai_opinion_f1': scores[name]['ai_reference']['opinion']['f1']}, ensure_ascii=False), flush=True)
    if any(sha(Path(p)) != digest for p, digest in source_hashes.items()):
        raise ValueError('Comparison source changed during inference')
    result = {'protocol': protocol, 'inference_device': device, 'torch': torch.__version__,
        'evaluated_inputs': len(inputs), 'ai_excluded_fully_unknown': excluded,
        'text_unseen_inputs': len(unseen_ids), 'purchase_overlap': 0,
        'human_completed_is_not_a_random_population_sample': True,
        'human_projection': 'Any NEG or MIXED wins; else any POS; no assigned aspect or only NONE -> NONE; otherwise ABSTAIN counted wrong',
        'ai_reference_is_not_human_gold': True, 'model_scores': scores,
        'sources_sha256': source_hashes}
    (output / 'scores.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    items = {r['id']: r for r in inputs}
    cases = [{**items[a['id']], 'human': a['sentiment'],
              **{name: {'label': unit_sentiment(pred[a['id']]), 'aspects': pred[a['id']]['aspect_sentiments']}
                 for name, pred in predictions.items()}} for a in answers]
    (output / 'human-cases.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in cases), encoding='utf-8')
    write_report(output, result)
    return result


def write_report(output, result):
    old, new = result['model_scores']['old'], result['model_scores']['expanded']
    pct = lambda value: '—' if value is None else f'{100 * value:.1f}%'
    lines = ['# 530단위 모델과 3,498단위 재학습 모델 비교', '',
             '고정 시험지의 동일 문장을 두 모델에 입력했습니다. 학습 설정과 분류 기준을 고정했고 시험 성능으로 모델을 고르지 않았습니다.', '',
             '## 사람 판정 표본', '', '| 지표 | 기존 | 보강 |', '| --- | ---: | ---: |']
    for title, key in [('부정 정밀도', 'precision'), ('부정 재현율', 'recall'), ('부정 F1', 'f1')]:
        lines.append(f"| {title} | {pct(old['human']['negative'][key])} | {pct(new['human']['negative'][key])} |")
    lines += [f"| 부정 정탐 / 오탐 / 누락 | {old['human']['negative']['tp']} / {old['human']['negative']['fp']} / {old['human']['negative']['fn']} | {new['human']['negative']['tp']} / {new['human']['negative']['fp']} / {new['human']['negative']['fn']} |",
        f"| 단위 감성 일치율 | {pct(old['human']['unit_accuracy'])} | {pct(new['human']['unit_accuracy'])} |",
        f"| 학습에 없는 표현의 부정 F1 | {pct(old['human_unseen_text']['negative']['f1'])} | {pct(new['human_unseen_text']['negative']['f1'])} |", '',
        f"표본 {old['human']['units']}개, 정답 분포 {old['human']['label_counts']}. 부정 정답이 적고 미완료 시험지의 일부이므로 전체 성능으로 일반화하지 않습니다.", '',
        f"학습에 없는 표현의 사람 판정은 {old['human_unseen_text']['units']}개입니다. 단위 감성은 속성 중 NEG·MIXED가 있으면 부정, 다음 POS, 속성 미배정 또는 NONE만 있으면 NONE으로 환산합니다. 나머지 보류는 불일치로 셉니다.", '',
        '## AI 검토 기준의 보조 평가', '', '| 지표 | 기존 | 보강 |', '| --- | ---: | ---: |']
    for title, key in [('속성 검출 F1', 'aspect_micro'), ('속성·감성 쌍 F1', 'opinion')]:
        lines.append(f"| {title} | {pct(old['ai_reference'][key]['f1'])} | {pct(new['ai_reference'][key]['f1'])} |")
    lines += [f"| 속성 macro F1 | {pct(old['ai_reference']['aspect_macro_f1'])} | {pct(new['ai_reference']['aspect_macro_f1'])} |",
        f"| 정답 속성이 주어진 감성 일치율 | {pct(old['ai_reference']['sentiment_accuracy_given_gold_aspect'])} | {pct(new['ai_reference']['sentiment_accuracy_given_gold_aspect'])} |",
        f"| 학습에 없는 표현의 속성·감성 쌍 F1 | {pct(old['ai_reference_unseen_text']['opinion']['f1'])} | {pct(new['ai_reference_unseen_text']['opinion']['f1'])} |", '',
        f"AI 기준 채점 {old['ai_reference']['units']}개, 전체 속성 불확실 제외 {len(result['ai_excluded_fully_unknown'])}개. 학습 본문과 같은 표현을 뺀 채점은 {old['ai_reference_unseen_text']['units']}개입니다.", '',
        'AI 기준은 사람이 확인한 정답이 아닙니다. 학습 라벨과 같은 계열 모델이 판정했으므로 공통 편향이 있을 수 있습니다. 기존 교차검증 점수와 이 시험 점수를 직접 비교하지 않습니다.', '',
        '## 속성별 F1 (AI 보조 기준)', '', '| 속성 | 정답 수 | 기존 | 보강 |', '| --- | ---: | ---: | ---: |']
    for aspect in old['ai_reference']['per_aspect']:
        counts = old['ai_reference']['per_aspect'][aspect]
        lines.append(f"| {aspect} | {counts['tp'] + counts['fn']} | {pct(counts['f1'])} | {pct(new['ai_reference']['per_aspect'][aspect]['f1'])} |")
    lines += ['', '원문별 두 모델의 판정은 `human-cases.jsonl`, 전체 예측은 `predictions-*.jsonl`, 집계와 출처 해시는 `scores.json`에 있습니다. 기존 모델을 덮어쓰거나 운영 모델을 교체하지 않았습니다.', '']
    (output / 'comparison.md').write_text('\n'.join(lines), encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--old-model', type=Path, default=paths.BASELINE_JOINT_MODEL)
    parser.add_argument('--new-model', type=Path, required=True)
    parser.add_argument('--evaluation', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--device', default='cpu')
    args = parser.parse_args()
    compare(args.old_model, args.new_model, args.evaluation, args.output, args.device)
