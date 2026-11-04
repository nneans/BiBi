"""Review DB configuration and read-only access, shared by 1_ingest and 2_preprocessing (bibi_reviews.backbone)."""
import json
import os
from pathlib import Path

from bibi_reviews.paths import ROOT, DATABASE_CONFIG as DEFAULT_CONFIG


def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def load_config(path=DEFAULT_CONFIG):
    config=load_json(path)
    config['_path']=str(path)
    # The review DB location can be overridden per machine (e.g. a company PostgreSQL server).
    if os.environ.get('BIBI_DATABASE_URL'):config['database']=os.environ['BIBI_DATABASE_URL']
    return config


def plain_row(mapping):
    """Row as a dict of JSON-ready values. PostgreSQL returns Decimal for avg()/numeric; SQLite returns float."""
    from decimal import Decimal
    return {k:(float(v) if isinstance(v,Decimal) else v) for k,v in dict(mapping).items()}


def save_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False,default=str)+'\n',encoding='utf-8')
    temp.replace(path)


def resolve(path):
    path=Path(path)
    return path if path.is_absolute() else ROOT/path


def database_url(config_or_url):
    """SQLAlchemy URL of the review DB. A bare file path is treated as SQLite."""
    url=config_or_url['database'] if isinstance(config_or_url,dict) else str(config_or_url)
    return url if '://' in url else 'sqlite:///'+url


_READONLY={}


def readonly_engine(config_or_url):
    """Engine that cannot write: SQLite opens the file with mode=ro, PostgreSQL runs every transaction READ ONLY.
    Passwords never go in the URL; PostgreSQL reads them from the user's pgpass file."""
    url=database_url(config_or_url)
    if url not in _READONLY:
        from sqlalchemy import create_engine
        if url.startswith('sqlite'):
            import sqlite3
            path=resolve(url.split(':///',1)[1])
            _READONLY[url]=create_engine('sqlite://',creator=lambda:sqlite3.connect(f'file:{path}?mode=ro',uri=True,check_same_thread=False))
        else:
            _READONLY[url]=create_engine(url,execution_options={'postgresql_readonly':True},pool_pre_ping=True)
    return _READONLY[url]


def display_url(config_or_url):
    """URL safe to print or store in a report (no password)."""
    from sqlalchemy.engine import make_url
    return make_url(database_url(config_or_url)).render_as_string(hide_password=True)
