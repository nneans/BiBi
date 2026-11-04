import pytest
import torch

import bibi_reviews.joint_lora as joint
from bibi_reviews.joint_lora import JointModel, joint_loss


def test_one_encoder_frozen_base_heads_update_and_roundtrip(base_dir, tmp_path):
    model = JointModel.create(base_dir, ['freshness', 'price'], device='cpu', max_length=16)
    calls = []
    hook = model.encoder.register_forward_hook(lambda *args: calls.append(1))
    out = model(model.encode(['fresh expensive']))
    hook.remove()
    assert len(calls) == 1
    assert out['sentiment'].shape == (1, 2, 5)
    assert out['aspect'].shape == (1, 2)
    before = {n: p.detach().clone() for n, p in model.named_parameters()}
    rows = [{'unit': 'fresh expensive', 'sentiment': None, 'aspect_target': [1., 1.],
             'aspect_mask': [1., 1.], 'aspect_sentiment_target': [0, 1]},
            {'unit': 'fresh', 'sentiment': None, 'aspect_target': [1., 0.],
             'aspect_mask': [1., 1.], 'aspect_sentiment_target': [0, -100]}]
    model.fit(rows, epochs=2, batch_size=2, lr=.01)
    changed = [n for n, p in model.named_parameters() if not torch.equal(before[n], p)]
    assert any('lora_' in n for n in changed)
    assert any('sentiment_head' in n for n in changed)
    assert any('aspect_head' in n for n in changed)
    assert all('lora_' in n or '_head' in n for n in changed)
    assert all(not p.requires_grad for n, p in model.encoder.named_parameters() if 'lora_' not in n)
    assert model.info['training']['aspect_positive_counts'] == [2, 1]
    assert model.info['training']['aspect_negative_counts'] == [0, 1]
    folder = tmp_path / 'model'
    expected = model.predict(['fresh expensive'])
    model.save(folder, {'test': True})
    restored = JointModel.load(folder, base_dir=base_dir, device='cpu')
    actual = restored.predict(['fresh expensive'])
    for key in expected:
        assert torch.equal(torch.tensor(expected[key]), torch.tensor(actual[key]))
    assert restored.predict([])['sentiment'].shape == (0, 2, 5)
    assert restored.info['training']['aspect_positive_counts'] == [2, 1]


def test_unknown_aspect_polarity_has_no_gradient():
    sentiment = torch.zeros(1, 3, 5, requires_grad=True)
    aspect = torch.zeros(1, 3, requires_grad=True)
    rows = [{'aspect_target': [1., 1., 0.], 'aspect_mask': [1., 1., 0.],
             'aspect_sentiment_target': [0, 1, -100]}]
    joint_loss({'sentiment': sentiment, 'aspect': aspect}, rows).backward()
    assert sentiment.grad[0, 0, 0] < 0
    assert sentiment.grad[0, 1, 1] < 0
    assert sentiment.grad[0, 2].abs().sum() == 0
    assert aspect.grad[0, 2] == 0


def test_unobserved_polarity_still_trains_detection():
    sentiment = torch.zeros(1, 1, 5, requires_grad=True)
    aspect = torch.zeros(1, 1, requires_grad=True)
    rows = [{'aspect_target': [0.], 'aspect_mask': [1.], 'aspect_sentiment_target': [-100]}]
    loss = joint_loss({'sentiment': sentiment, 'aspect': aspect}, rows)
    assert loss.item() == pytest.approx(.693147, abs=1e-5)
    loss.backward()
    assert sentiment.grad is None
    assert aspect.grad.item() > 0


def test_backbone_mismatch_is_refused(base_dir, tmp_path):
    import json
    model = JointModel.create(base_dir, ['freshness', 'price'], device='cpu', max_length=16)
    folder = tmp_path / 'joint'
    model.save(folder, {})
    with pytest.raises(FileExistsError):
        model.save(folder, {})
    cfg = json.loads((base_dir / 'config.json').read_text())
    cfg['hidden_dropout_prob'] = .2
    (base_dir / 'config.json').write_text(json.dumps(cfg))
    with pytest.raises(ValueError, match='fingerprint'):
        JointModel.load(folder, base_dir=base_dir, device='cpu')


def test_positive_weights_count_only_observed_cells_and_cap_rare_labels():
    rows = [{'aspect_target': [1., 0., 1.], 'aspect_mask': [1., 1., 1.]}]
    rows += [{'aspect_target': [0., 0., 0.], 'aspect_mask': [1., 1., 1.]} for _ in range(30)]
    rows += [{'aspect_target': [0., 1., 0.], 'aspect_mask': [0., 0., 0.]} for _ in range(100)]
    assert joint.aspect_positive_weights(rows, 3, max_weight=20).tolist() == [20., 1., 20.]


def test_weighted_positive_gradient_balances_many_observed_negatives():
    rows = [{'aspect_target': [1.], 'aspect_mask': [1.]}]
    rows += [{'aspect_target': [0.], 'aspect_mask': [1.]} for _ in range(9)]
    rows.append({'aspect_target': [1.], 'aspect_mask': [0.]})
    logits = torch.zeros(11, 1, requires_grad=True)
    joint_loss({'aspect': logits}, rows, aspect_pos_weight=torch.tensor([9.])).backward()
    assert logits.grad[0, 0].item() == pytest.approx(-.45)
    assert logits.grad[1:10].sum().item() == pytest.approx(.45)
    assert logits.grad[10, 0].item() == 0


def test_batches_cover_every_row_once_per_epoch():
    rows = [{'i': i} for i in range(10)]
    seen = [r['i'] for b in joint.batches(rows, 4, seed=1) for r in b]
    assert sorted(seen) == list(range(10))
