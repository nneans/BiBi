"""One frozen backbone, one shared LoRA, two linear CLS heads (aspect detection, per-aspect sentiment).

No span/evidence head. Unknown aspect cells and unobserved sentiments are ignored by the loss.
"""
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import random

import numpy as np
import torch
from peft import LoraConfig, PeftModel, get_peft_model
from transformers import AutoModel, AutoTokenizer

from bibi_reviews.paths import BACKBONE_ENCODER
from bibi_reviews.aspect_schema import ASPECT_SENTIMENTS, MODEL_FORMAT, aspect_profile


def fingerprint(folder):
    """Identity of local config, tokenizer and model files (stream large weights)."""
    result = {}
    for p in sorted(Path(folder).iterdir()):
        if p.is_file() and p.suffix in {'.json', '.txt', '.model', '.safetensors', '.bin'}:
            with p.open('rb') as stream:
                result[p.name] = hashlib.file_digest(stream, 'sha256').hexdigest()
    if not result:
        raise ValueError('Empty backbone fingerprint')
    return result


def aspect_positive_weights(rows, n_aspects, max_weight=20):
    """Training-only negative/positive ratios, counting observed cells only.

    No-positive labels receive neutral weight (not infinity); this cannot invent
    evidence for them. The cap prevents one rare label dominating a batch.
    """
    if n_aspects < 1 or max_weight < 1:
        raise ValueError('Positive aspect count and max_weight >= 1 required')
    positive, negative = torch.zeros(n_aspects), torch.zeros(n_aspects)
    for row in rows:
        target, mask = torch.tensor(row['aspect_target']), torch.tensor(row['aspect_mask'])
        positive += target * mask
        negative += (1 - target) * mask
    return torch.where(positive > 0, negative / positive.clamp_min(1), torch.ones_like(positive)).clamp(1, max_weight)


def joint_loss(outputs, rows, *, aspect_pos_weight=None):
    """Equal task weights; normalize each loss only over its observed labels."""
    terms = []
    if outputs.get('sentiment') is not None:
        logits = outputs['sentiment'].float()
        target = torch.tensor([r['aspect_sentiment_target'] for r in rows], device=logits.device)
        observed = target != -100
        if observed.any():
            terms.append(torch.nn.functional.cross_entropy(logits[observed], target[observed]))
    logits = outputs['aspect'].float()
    target = torch.tensor([r['aspect_target'] for r in rows], device=logits.device)
    mask = torch.tensor([r['aspect_mask'] for r in rows], device=logits.device)
    if mask.any():
        weight = aspect_pos_weight.to(logits.device) if aspect_pos_weight is not None else None
        cell_loss = torch.nn.functional.binary_cross_entropy_with_logits(logits, target, pos_weight=weight, reduction='none')
        terms.append((cell_loss * mask).sum() / mask.sum())
    if not terms:
        raise ValueError('Batch has no supervision')
    return sum(terms)


def batches(rows, batch_size, seed):
    """Shuffled batches of the observed rows; one epoch sees every row once."""
    if batch_size < 1:
        raise ValueError('batch_size must be positive')
    order = list(rows)
    random.Random(seed).shuffle(order)
    for start in range(0, len(order), batch_size):
        yield order[start:start + batch_size]


class JointModel(torch.nn.Module):
    def __init__(self, encoder, tok, info):
        super().__init__()
        self.encoder, self.tok, self.info = encoder, tok, info
        hidden = encoder.config.hidden_size
        self.dropout = torch.nn.Dropout(.1)
        self.sentiment_head = torch.nn.Linear(hidden, len(info['sentiment_labels']) * len(info['aspect_labels']))
        self.aspect_head = torch.nn.Linear(hidden, len(info['aspect_labels']))

    @classmethod
    def create(cls, base_dir=BACKBONE_ENCODER, aspect_labels=(), *, device=None, seed=20261029, max_length=128,
               lora=True):
        """lora=False: frozen backbone without adapter, only the two heads train (ablation baseline)."""
        if not aspect_labels or len(set(aspect_labels)) != len(aspect_labels):
            raise ValueError('Unique, nonempty aspect_labels required')
        profile = aspect_profile()
        if not set(aspect_labels) <= {a['code'] for a in profile['aspects']}:
            raise ValueError('Aspect labels must use canonical review taxonomy codes')
        torch.manual_seed(seed)
        base = AutoModel.from_pretrained(str(base_dir), local_files_only=True)
        if max_length < 2 or max_length > base.config.max_position_embeddings:
            raise ValueError('max_length exceeds backbone capacity')
        if lora:
            config = LoraConfig(r=8, lora_alpha=16, lora_dropout=.1, target_modules=['query', 'value'])
            encoder = get_peft_model(base, config)
        else:
            encoder = base.requires_grad_(False)
        info = {'format': MODEL_FORMAT, 'base_dir': str(Path(base_dir).resolve()),
                'base_fingerprint': fingerprint(base_dir), 'sentiment_labels': list(ASPECT_SENTIMENTS),
                'aspect_labels': list(aspect_labels), 'max_length': max_length,
                'pooling': 'CLS', 'head': 'dropout-linear', 'adapter': 'lora' if lora else None,
                'status': 'unvalidated', 'aspect_threshold': .5, 'sentiment_threshold': .5, 'threshold_status': 'uncalibrated',
                'sentiment_scope': 'per_aspect', 'schema': profile,
                'training': {'aspect_positive_counts': [0] * len(aspect_labels),
                             'aspect_negative_counts': [0] * len(aspect_labels),
                             'aspect_sentiment_counts': [[0] * len(ASPECT_SENTIMENTS) for _ in aspect_labels]}}
        model = cls(encoder, AutoTokenizer.from_pretrained(str(base_dir), local_files_only=True), info)
        return model.to(device or ('cuda' if torch.cuda.is_available() else 'cpu'))

    @property
    def device(self):
        return next(self.parameters()).device

    def encode(self, texts):
        return self.tok(texts, padding=True, truncation=True, max_length=self.info['max_length'],
                        return_tensors='pt').to(self.device)

    def forward(self, encoded):
        cls = self.dropout(self.encoder(**encoded).last_hidden_state[:, 0])
        sentiment = self.sentiment_head(cls).reshape(-1, len(self.info['aspect_labels']), len(self.info['sentiment_labels']))
        return {'sentiment': sentiment, 'aspect': self.aspect_head(cls)}

    def _autocast(self):
        if self.device.type == 'cuda' and torch.cuda.is_bf16_supported():
            return torch.autocast('cuda', dtype=torch.bfloat16)
        return nullcontext()

    def fit(self, rows, *, epochs=3, batch_size=16, lr=3e-4, seed=20261029, balance_aspects=False):
        if epochs < 1 or lr <= 0:
            raise ValueError('epochs and lr must be positive')
        from bibi_reviews.joint_data import supervision_counts
        self.info['training'] = supervision_counts(rows, len(self.info['aspect_labels']))
        params = [p for p in self.parameters() if p.requires_grad]
        optimizer = torch.optim.AdamW(params, lr=lr, weight_decay=.01)
        positive_weight = aspect_positive_weights(rows, len(self.info['aspect_labels'])).to(self.device) if balance_aspects else None
        self.info['aspect_loss'] = {'method': 'positive-weighted-masked-bce' if balance_aspects else 'masked-bce',
                                    'positive_weight_cap': 20 if balance_aspects else None,
                                    'positive_weights': positive_weight.tolist() if positive_weight is not None else None}
        history = []
        self.train()
        for epoch in range(epochs):
            total, steps = 0., 0
            for batch in batches(rows, batch_size, seed + epoch):
                optimizer.zero_grad(set_to_none=True)
                with self._autocast():
                    loss = joint_loss(self(self.encode([r['unit'] for r in batch])), batch, aspect_pos_weight=positive_weight)
                if not torch.isfinite(loss):
                    raise ValueError('Non-finite training loss')
                loss.backward()
                torch.nn.utils.clip_grad_norm_(params, 1.)
                optimizer.step()
                total += loss.item()
                steps += 1
            history.append({'epoch': epoch + 1, 'loss': total / steps, 'steps': steps})
            print(json.dumps(history[-1]), flush=True)
        self.eval()
        return history

    @torch.inference_mode()
    def predict(self, texts, batch_size=64):
        if batch_size < 1:
            raise ValueError('batch_size must be positive')
        self.eval()
        result = {'sentiment': [], 'aspect': []}
        for start in range(0, len(texts), batch_size):
            with self._autocast():
                out = self(self.encode(texts[start:start + batch_size]))
            result['sentiment'].append(out['sentiment'].float().softmax(-1).cpu().numpy())
            result['aspect'].append(out['aspect'].float().sigmoid().cpu().numpy())
        n_aspects, n_states = len(self.info['aspect_labels']), len(self.info['sentiment_labels'])
        empty = {'sentiment': (0, n_aspects, n_states), 'aspect': (0, n_aspects)}
        return {key: np.concatenate(values) if values else np.empty(empty[key], np.float32)
                for key, values in result.items()}

    def save(self, folder, training):
        folder = Path(folder)
        if folder.exists():
            raise FileExistsError(f'Use a new checkpoint directory: {folder}')
        folder.mkdir(parents=True)
        self.encoder.save_pretrained(folder)
        (folder / 'README.md').unlink(missing_ok=True)  # PEFT's empty model card
        torch.save({'sentiment': self.sentiment_head.state_dict(), 'aspect': self.aspect_head.state_dict()}, folder / 'heads.pt')
        info = {**self.info, 'training': {**training, **self.info.get('training', {})}}
        (folder / 'joint.json').write_text(json.dumps(info, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        self.info = info

    @classmethod
    def load(cls, folder, *, base_dir=BACKBONE_ENCODER, device=None):
        folder = Path(folder)
        info = json.loads((folder / 'joint.json').read_text(encoding='utf-8'))
        if info['format'] != MODEL_FORMAT:
            raise ValueError('Not a joint LoRA checkpoint')
        if info['sentiment_labels'] != ASPECT_SENTIMENTS:
            raise ValueError('Unsupported sentiment label order')
        if fingerprint(base_dir) != info['base_fingerprint']:
            raise ValueError('Backbone/tokenizer fingerprint mismatch')
        base = AutoModel.from_pretrained(str(base_dir), local_files_only=True)
        encoder = PeftModel.from_pretrained(base, str(folder), is_trainable=False)
        model = cls(encoder, AutoTokenizer.from_pretrained(str(base_dir), local_files_only=True), info)
        heads = torch.load(folder / 'heads.pt', map_location='cpu', weights_only=True)
        model.sentiment_head.load_state_dict(heads['sentiment'])
        model.aspect_head.load_state_dict(heads['aspect'])
        model.to(device or ('cuda' if torch.cuda.is_available() else 'cpu')).eval()
        model.checkpoint_id = hashlib.sha256(json.dumps(fingerprint(folder), sort_keys=True).encode()).hexdigest()
        # Include heads (not a HuggingFace suffix) in the identity used by result paths.
        with (folder / 'heads.pt').open('rb') as stream:
            heads_sha = hashlib.file_digest(stream, 'sha256').hexdigest()
        model.checkpoint_id = hashlib.sha256((model.checkpoint_id + heads_sha).encode()).hexdigest()
        return model
