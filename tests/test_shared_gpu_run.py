import importlib.util
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest


def test_staged_run_moves_classifier_before_embedding_and_exposes_failures(monkeypatch, tmp_path):
    path = Path(__file__).resolve().parents[1] / '6_analysis/run_shared_gpu.py'
    monkeypatch.syspath_prepend(str(path.parent))
    spec = importlib.util.spec_from_file_location('staged_run', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class DeviceModel:
        checkpoint_id = 'model'
        max_seq_length = 8192
        def __init__(self, *args, **kwargs):
            self.device = SimpleNamespace(type='cpu')
        def to(self, device):
            self.device.type = device
            return self
        def cpu(self):
            return self.to('cpu')
        def half(self):
            return self
        def tokenizer(self, sentences, **kwargs):
            return {'input_ids': [[0] * min(len(s), kwargs['max_length']) for s in sentences]}
        def encode(self, sentences, **kwargs):
            assert self.device.type == 'cuda'
            assert max(map(len, sentences)) * len(sentences) <= 8192
            return np.repeat(np.array([ord(s[0]) for s in sentences], dtype=np.float16)[:, None], 1024, axis=1)

    classifier = DeviceModel()
    loads = []
    def load(*args, **kwargs):
        loads.append((args, kwargs))
        return classifier
    monkeypatch.setattr(module.analysis.JointModel, 'load', load)
    monkeypatch.setattr(module.analysis, 'SentenceTransformer', DeviceModel)
    monkeypatch.setattr(module.analysis, 'OUT', tmp_path)
    monkeypatch.setattr(module.analysis, 'RESULTS_ROOT', tmp_path)
    monkeypatch.setattr(module.analysis, 'catalogue', lambda: {'p': {'reviews': 1}})
    monkeypatch.setattr(module.analysis, 'completed_result', lambda *a: False)
    monkeypatch.setattr(module.torch.cuda, 'set_per_process_memory_fraction', lambda *a: None)
    monkeypatch.setattr(module.torch.cuda, 'empty_cache', lambda: None)

    def analyse(product, model, embedder):
        assert product == 'p' and model.device.type == 'cuda'
        vectors = embedder.encode(['x' * 100, 'y' * 6000, 'z' * 100])
        assert model.device.type == 'cpu' and vectors.dtype == np.float32
        assert vectors[:, 0].tolist() == [120, 121, 122]
    monkeypatch.setattr(module.analysis, 'main', analyse)
    module.main()
    assert module.analysis.RESULTS_ROOT == tmp_path / 'results/model'
    module.main(tmp_path / 'baseline', output=tmp_path / 'separate-full-run', base_dir=tmp_path / 'compatible-backbone')
    assert loads[-1] == ((tmp_path / 'baseline',), {'base_dir': tmp_path / 'compatible-backbone', 'device': 'cpu'})
    assert module.analysis.RESULTS_ROOT == tmp_path / 'separate-full-run'
    def fail(*args):
        raise RuntimeError('failed')
    monkeypatch.setattr(module.analysis, 'main', fail)
    with pytest.raises(SystemExit, match='Incomplete products'):
        module.main()
