"""Build a private exact membership index for the existing rating aggregate."""

import argparse
from collections import Counter
from datetime import date, timedelta, timezone
import gzip
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
import struct


ROOT = Path(__file__).resolve().parents[1]
AGGREGATE = ROOT / "source" / "소스코드" / "data.json"
ORIGINAL_SOURCE_SHA256 = "255e6858a2900bf1d6a0b201f12c8afb540e0d85e6b49fd1b595dc1dcd8e7f8e"
CANONICAL_PARQUET_SHA256 = "0509f0429f8f7813f1c6ca41b9540a6e85d8dec7afe0441c8b2b628fe010aa99"
EXACT_INTEGER_LIMIT = (1 << 53) - 1
SEOUL = timezone(timedelta(hours=9))


def check_source(source, expected_hash):
    with source.open("rb") as file:
        if file_digest(file, "sha256").hexdigest() != expected_hash:
            raise ValueError("The source differs from the verified canonical original reviews")


def jsonl_rows(source):
    check_source(source, ORIGINAL_SOURCE_SHA256)
    with source.open(encoding="utf-8") as file:
        for line in file:
            row = json.loads(line)
            yield row["review_id"], row["product_id"], row["review_date"][:10]


def parquet_rows(source):
    check_source(source, CANONICAL_PARQUET_SHA256)
    try:
        import pyarrow.parquet as parquet
    except ImportError as error:
        raise SystemExit("Reading canonical Parquet requires pyarrow. You can also use --source with the verified JSONL export.") from error
    for batch in parquet.ParquetFile(source).iter_batches(columns=["review_id", "product_id", "created_at"]):
        columns = batch.to_pydict()
        for identifier, product, created in zip(columns["review_id"], columns["product_id"], columns["created_at"], strict=True):
            utc = created if created.tzinfo else created.replace(tzinfo=timezone.utc)
            yield identifier, product, utc.astimezone(SEOUL).date().isoformat()


def pack(rows, output):
    if output.resolve().is_relative_to(ROOT):
        raise ValueError("The private membership index must be outside the shared dashboard repository")
    aggregate_bytes = AGGREGATE.read_bytes()
    data = json.loads(aggregate_bytes)
    start = date.fromisoformat(data["start"])
    expected = {
        (str(product["id"]), (start + timedelta(days=day)).isoformat()): count
        for product in data["prods"] for day, count in zip(product["d"], product["n"], strict=True) if count
    }
    ids = set()
    actual = Counter()
    for raw, product, day in rows:
        if not re.fullmatch(r"[1-9][0-9]{0,15}", raw):
            raise ValueError("A canonical review ID cannot be represented by this index")
        identifier = int(raw)
        if identifier in ids or identifier > EXACT_INTEGER_LIMIT:
            raise ValueError("Invalid or duplicate canonical review ID")
        ids.add(identifier)
        actual[(str(product), day)] += 1
    if len(ids) != data["total"] or actual != expected:
        raise ValueError("Canonical review identities do not match the existing product/day rating totals")
    payload = bytearray(b"BIBIIDX1" + struct.pack("<I", len(ids)) + sha256(aggregate_bytes).digest())
    prior = 0
    for identifier in sorted(ids):
        delta = identifier - prior
        prior = identifier
        while delta >= 128:
            payload.append((delta & 127) | 128)
            delta >>= 7
        payload.append(delta)
    encoded = gzip.compress(payload, compresslevel=9, mtime=0)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as file:
        file.write(encoded)
    print(json.dumps({
        "baseline_reviews": len(ids),
        "verified_product_days": len(actual),
        "private_index_bytes": len(encoded),
        "baseline_index": sha256(payload).hexdigest(),
    }))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--source", type=Path, help="verified private original-source.jsonl")
    source.add_argument("--canonical-parquet", type=Path, help="verified reviews_normal_canonical.parquet (requires pyarrow)")
    parser.add_argument("--output", required=True, type=Path, help="new gzip file outside the Git repository")
    arguments = parser.parse_args()
    rows = jsonl_rows(arguments.source) if arguments.source else parquet_rows(arguments.canonical_parquet)
    pack(rows, arguments.output)
