"""Prepare review-ID keyword history batches locally from the canonical BiBi parquet."""

import argparse
from collections import Counter
from datetime import date, timedelta
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'analysis-worker'))
from keyword_groups import classifier, group_dictionary

DEFAULT_AGGREGATE = ROOT / 'source/소스코드/data.json'
CANONICAL_ROWS = 642172
ID = re.compile(r'[1-9][0-9]{0,15}')


def data_bytes(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def product_catalogue(data):
    products = {}
    product_days = {}
    first = date.fromisoformat(data['start'])
    for product in data['prods']:
        pid = str(product['id'])
        name, category = product['name'], product['cat']
        if pid in products or len(name) > 2000 or category not in data['cats']:
            raise ValueError('The aggregate has invalid product metadata.')
        products[pid] = [pid, name, category]
        for offset, count in zip(product['d'], product['n'], strict=True):
            if count:
                product_days[(pid, first + timedelta(days=offset))] = count
    return products, product_days


def parquet_rows(source):
    import duckdb

    with duckdb.connect() as db:
        cursor = db.execute("""
            select review_id, product_id, cast(created_at at time zone 'Asia/Seoul' as date),
              rating, review_text_raw from read_parquet(?) order by cast(review_id as bigint)
        """, [str(source)])
        while rows := cursor.fetchmany(8192):
            yield from rows


def build(rows, aggregate, output, *, chunk_rows=2048, expected_review_count=CANONICAL_ROWS):
    products, expected_days = product_catalogue(aggregate)
    if expected_review_count != aggregate['total']:
        raise ValueError('The expected review total differs from the dashboard aggregate.')
    groups = group_dictionary(aggregate['posV'], aggregate['negV'])
    match = classifier(groups)
    actual_days = Counter()
    sides = Counter()
    raw_text_bytes = 0
    memberships = 0
    size_json = 0
    batch, chunks = [], []

    def flush():
        nonlocal size_json
        if not batch:
            return
        ordinal = len(chunks)
        payload = data_bytes(batch)
        if len(payload) > 2_000_000:
            raise ValueError('A batch is too large; choose a lower --chunk-rows.')
        path = output / f'{ordinal:04d}.json.gz'
        path.write_bytes(gzip.compress(payload, compresslevel=5, mtime=0))
        chunks.append([ordinal, len(batch), sha(payload)])
        size_json += len(payload)
        batch.clear()

    last_id, total = 0, 0
    for rid, pid, day, rating, text in rows:
        if not isinstance(rid, str) or not ID.fullmatch(rid) or int(rid) <= last_id:
            raise ValueError('The private source contains repeated or invalid review IDs.')
        if pid not in products or not isinstance(day, date) or type(rating) is not int or not 1 <= rating <= 5:
            raise ValueError('The private source contains invalid dates, ratings, or products.')
        last_id = int(rid)
        total += 1
        actual_days[(pid, day)] += 1
        tags = match(text, rating)
        if tags:
            if '\x00' in text or len(text) > 200_000:
                raise ValueError('A matching review cannot be stored as text.')
            sides['p' if rating == 5 else 'n'] += 1
            raw_text_bytes += len(text.encode('utf-8'))
            memberships += len(tags)
        batch.append([rid, pid, day.isoformat(), rating, text if tags else None, tags])
        if len(batch) == chunk_rows:
            flush()
    flush()
    if total != expected_review_count or actual_days != expected_days:
        raise ValueError('Canonical review identities differ from the dashboard product/day totals.')
    metadata = dict(schema=1, count=total, groups=[group.record() for group in groups],
                    products=[value for _, value in sorted(products.items())], chunks=chunks)
    release = sha(data_bytes(metadata))
    (output / 'manifest.json').write_bytes(data_bytes(dict(release=release, **metadata)))
    return dict(release=release, count=total, products=len(products), groups=len(groups), chunks=len(chunks),
                p=sides['p'], n=sides['n'], memberships=memberships, raw_text_bytes=raw_text_bytes,
                json_bytes=size_json, gzip_bytes=sum(path.stat().st_size for path in output.glob('*.json.gz')),
                verified_product_days=len(actual_days))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--aggregate', type=Path, default=DEFAULT_AGGREGATE)
    parser.add_argument('--chunk-rows', type=int, default=2048)
    args = parser.parse_args()
    destination = args.output.resolve()
    if destination.is_relative_to(ROOT) or destination.exists() or not 1 <= args.chunk_rows <= 3000:
        parser.error('Choose a new output directory outside the repository and 1–3000 rows per batch.')
    canonical = args.source.resolve()
    data = json.loads(args.aggregate.read_bytes())
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp) / 'data'
        stage.mkdir()
        receipt = build(parquet_rows(canonical), data, stage, chunk_rows=args.chunk_rows)
        shutil.move(stage, destination)
    print(json.dumps(receipt, ensure_ascii=True))


if __name__ == '__main__':
    main()
