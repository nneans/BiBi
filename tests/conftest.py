"""Shared fixtures."""
import pytest


@pytest.fixture
def base_dir(tmp_path):
    """A tiny ELECTRA saved to disk, standing in for the post-trained encoder."""
    import torch
    from transformers import BertTokenizerFast, ElectraConfig, ElectraModel
    path = tmp_path / 'base'
    path.mkdir()
    (path / 'vocab.txt').write_text('[PAD]\n[UNK]\n[CLS]\n[SEP]\n[MASK]\nfresh\nexpensive\n', encoding='utf-8')
    BertTokenizerFast(vocab_file=str(path / 'vocab.txt')).save_pretrained(path)
    torch.manual_seed(1)
    ElectraModel(ElectraConfig(vocab_size=7, embedding_size=16, hidden_size=16,
                               num_hidden_layers=2, num_attention_heads=2, intermediate_size=32,
                               max_position_embeddings=32)).save_pretrained(path)
    return path
