"""Add coverage-labelled subtype counts from existing, matching product unit files."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

from quantity_subreasons import PARENT_LABEL, subtype_snapshot, summarize_quantity


SOURCE_COMMIT = 'ea4bcfa6a872213e9fefb3a16fd2d19244a22f02'
RESULTS = Path('6_analysis/results/7110934fbf36')


def pinned_sources(repo, root):
    if (repo / RESULTS).resolve() != root.resolve():
        raise ValueError('The units directory must match the pinned historical report folder.')
    git = ['git', '-C', str(repo)]
    tree = subprocess.check_output([*git, 'lfs', 'ls-files', '--long',
        '--include=' + RESULTS.as_posix() + '/*/units.jsonl', SOURCE_COMMIT], text=True)
    common = subprocess.check_output([*git, 'rev-parse', '--path-format=absolute', '--git-common-dir'], text=True)
    pointers = {}
    for line in tree.splitlines():
        oid, _, name = line.split(' ', 2)
        pid = Path(name).parent.name
        if not re.fullmatch(r'[a-f0-9]{64}', oid) or pid in pointers:
            raise ValueError('Invalid or repeated pinned Git LFS identity.')
        pointers[pid] = (oid, Path(common.strip()) / 'lfs' / 'objects' / oid[:2] / oid[2:4] / oid)
    if not pointers:
        raise ValueError('No pinned historical unit files were found in Git LFS.')
    return pointers


def _load_units(stream, fingerprint):
    for line in stream:
        fingerprint.update(line)
        if line.strip():
            yield json.loads(line)


def enrich_history(asp, root, pinned=None):
    aspects = asp['aspects']
    quantity = next(i for i, descriptor in enumerate(aspects) if descriptor[0] == 'quantity')
    products = asp['order']
    coverage, mismatches, subtyped = 0, 0, {}
    for pid in products:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,99}', pid):
            raise ValueError('Invalid product ID in private ASP snapshot.')
        folder = root / pid
        units_file, report_file = folder / 'units.jsonl', folder / 'report.json'
        expected_hash = None
        if pinned is not None:
            if pid not in pinned:
                continue
            expected_hash, cached = pinned[pid]
            if cached.is_file():
                units_file = cached
        if not units_file.is_file() or not report_file.is_file():
            continue
        report = json.loads(report_file.read_text(encoding='utf-8'))
        source_product = asp['p'][pid]
        expected = source_product['a'].get(str(quantity), [0, 0])
        with units_file.open('rb') as stream:
            if stream.peek(80).startswith(b'version https://git-lfs.github.com/spec/v1\n'):
                continue
            fingerprint = hashlib.sha256()
            parent, subtypes, unit_count = summarize_quantity(_load_units(stream, fingerprint))
        if (str(report['product_id']) != pid or report['reviews'] != source_product['r'] or
                report['units'] != unit_count or parent != [expected[1], expected[0]] or
                (expected_hash and fingerprint.hexdigest() != expected_hash)):
            mismatches += 1
            continue
        coverage += 1
        if subtypes:
            subtyped[pid] = subtypes
    if not coverage:
        raise ValueError('No complete unit files match the private ASP snapshot.')
    aspects[quantity][1] = PARENT_LABEL
    asp['quantity_subtypes'] = subtype_snapshot(subtyped, coverage, len(products))
    return dict(products=coverage, total_products=len(products), mismatched_products=mismatches,
                products_with_subtypes=len(subtyped))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--asp', type=Path, required=True)
    parser.add_argument('--units', type=Path, required=True)
    parser.add_argument('--repo', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    asp = json.loads(args.asp.read_text(encoding='utf-8'))
    pinned = pinned_sources(args.repo, args.units)
    report = enrich_history(asp, args.units, pinned)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(asp, stream, ensure_ascii=False, separators=(',', ':'))
    print(json.dumps(report))


if __name__ == '__main__':
    main()
