"""Shared fixtures. `review_db_url` runs a test on SQLite and, when the configured PostgreSQL server is reachable,
again on a scratch PostgreSQL database that is created for the test and dropped afterwards."""
import uuid

import pytest


def _postgres_admin():
    from sqlalchemy import create_engine,text
    from sqlalchemy.engine import make_url
    from bibi_reviews.db_config import load_config
    url=make_url(load_config()['database'])
    if not url.drivername.startswith('postgresql'):return None,None
    try:
        admin=create_engine(url.set(database='postgres'),isolation_level='AUTOCOMMIT')
        with admin.connect() as c:c.execute(text('select 1'))
        return admin,url
    except Exception:
        return None,None


@pytest.fixture(params=['sqlite','postgresql'])
def review_db_url(request,tmp_path):
    if request.param=='sqlite':
        yield 'sqlite:///'+str(tmp_path/'svc.db');return
    admin,url=_postgres_admin()
    if admin is None:pytest.skip('PostgreSQL server not reachable')
    from sqlalchemy import text
    name='bibi_test_'+uuid.uuid4().hex[:12]
    with admin.connect() as c:c.execute(text(f"CREATE DATABASE {name} TEMPLATE template0 ENCODING 'UTF8'"))
    yield url.set(database=name).render_as_string(hide_password=False)
    with admin.connect() as c:c.execute(text(f'DROP DATABASE IF EXISTS {name} WITH (FORCE)'))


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
