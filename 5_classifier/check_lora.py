"""Mechanical check of the saved shared-LoRA model (5_classifier/model). Usage: python 5_classifier/check_lora.py > 5_classifier/results/lora-check.json"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import numpy as np
import torch
from safetensors.torch import load_file

from bibi_reviews.aspect_schema import aspect_profile
from bibi_reviews.joint_data import normalize_aspect_rows
from bibi_reviews.joint_lora import JointModel
from bibi_reviews.paths import BACKBONE_ENCODER, JOINT_MODEL

out = {}
# 1. a fresh model: what trains
labels = [a['code'] for a in aspect_profile()['aspects']]
fresh = JointModel.create(aspect_labels=labels, device='cuda')
trainable = [(n, p) for n, p in fresh.named_parameters() if p.requires_grad]
out['fresh_trainable_tensors'] = len(trainable)
out['fresh_trainable_lora_tensors'] = sum('lora_' in n for n, _ in trainable)
out['fresh_trainable_head_tensors'] = sum(n.startswith(('aspect_head', 'sentiment_head')) for n, _ in trainable)
out['fresh_other_trainable'] = [n for n, _ in trainable if 'lora_' not in n and not n.startswith(('aspect_head', 'sentiment_head'))]
out['fresh_trainable_params'] = sum(p.numel() for _, p in trainable)
out['fresh_total_params'] = sum(p.numel() for p in fresh.parameters())
lora_cfg = fresh.encoder.peft_config['default']
out['lora_r_alpha_targets'] = [lora_cfg.r, lora_cfg.lora_alpha, sorted(lora_cfg.target_modules)]
out['fresh_frozen_no_lora_trainable'] = [n for n, p in JointModel.create(aspect_labels=labels, device='cpu', lora=False).named_parameters() if p.requires_grad]
del fresh

# 2. the saved model: base weights untouched, adapter non-trivial
model = JointModel.load(JOINT_MODEL, device='cuda')
base_file = load_file(str(BACKBONE_ENCODER / 'model.safetensors'))
loaded = {n.replace('base_model.model.', '').replace('.base_layer', ''): p.detach().cpu()
          for n, p in model.encoder.named_parameters() if 'lora_' not in n}
diffs, compared, missing = 0, 0, []
for name, tensor in loaded.items():
    key = name if name in base_file else ('electra.' + name if 'electra.' + name in base_file else None)
    if key is None:
        missing.append(name)
        continue
    compared += 1
    diffs += int(not torch.equal(base_file[key].to(tensor.dtype), tensor))
out['saved_base_tensors_compared'] = compared
out['saved_base_tensors_changed'] = diffs
out['saved_base_unmatched'] = missing[:5]
lora_b = [p for n, p in model.encoder.named_parameters() if 'lora_B' in n]
out['saved_lora_B_tensors'] = len(lora_b)
out['saved_lora_B_mean_abs'] = float(torch.stack([p.abs().mean() for p in lora_b]).mean())  # 0 at init

# 3. same units with the adapter on vs off (heads unchanged)
raw = [json.loads(l) for l in (ROOT / '5_classifier/data/gold-units.jsonl').read_text(encoding='utf-8').splitlines() if l.strip()]
rows = normalize_aspect_rows(raw, labels)
texts = [r['unit'] for r in rows]


def train_scores(pred):
    tp = fp = fn = 0
    right = total = 0
    for r, asp, sen in zip(rows, pred['aspect'], pred['sentiment']):
        for j in range(len(labels)):
            if not r['aspect_mask'][j]:
                continue
            truth, said = bool(r['aspect_target'][j]), asp[j] >= .5
            tp += truth and said
            fp += said and not truth
            fn += truth and not said
            if truth and r['aspect_sentiment_target'][j] != -100:
                total += 1
                right += int(sen[j].argmax() == r['aspect_sentiment_target'][j])
    p, rc = tp / max(tp + fp, 1), tp / max(tp + fn, 1)
    return {'aspect_f1': 2 * p * rc / max(p + rc, 1e-9), 'sentiment_acc': right / max(total, 1)}


on = model.predict(texts)
with model.encoder.disable_adapter():
    off = model.predict(texts)
again = model.predict(texts)
out['train_set_adapter_on'] = train_scores(on)
out['train_set_adapter_off'] = train_scores(off)
out['adapter_switch_restores_exactly'] = bool(np.array_equal(on['aspect'], again['aspect']))
out['mean_abs_aspect_prob_change_on_vs_off'] = float(np.abs(on['aspect'] - off['aspect']).mean())
print(json.dumps(out, ensure_ascii=False, indent=2))
