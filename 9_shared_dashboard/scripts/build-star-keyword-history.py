"""Index reviews from all five ratings using one dictionary and the existing private history."""

import argparse
from collections import defaultdict
import gzip
from importlib import import_module
import json
from pathlib import Path
import re
import shutil
import tempfile
import unicodedata


legacy = import_module('build-keyword-history')


# Preserve the dashboard IDs of established groups when reversing the legacy star split.
# A noun from one list can be another list's full synonym family.
TERM_ALIASES = {
    '할인': ('term-37ccd7d822c8', '할인·세일'),
    '세일': ('term-37ccd7d822c8', '할인·세일'),
    '안주': ('term-2fbccbed35f7', '안주·술안주'),
    '술안주': ('term-2fbccbed35f7', '안주·술안주'),
    '비린내': ('fishy-smell', '비린내·비리다'),
    '신선도': ('freshness', '신선도·싱싱함'),
}


def star_dictionary(legacy_groups):
    definitions = defaultdict(lambda: {'labels':set(), 'patterns':set(), 'hints':set()})
    for entry in legacy_groups:
        key, label = TERM_ALIASES.get(entry['label'], (entry['id'], entry['label']))
        if key == 'freshness':
            label = '신선도·싱싱함'
        group = definitions[key]
        group['labels'].add(label)
        group['patterns'].add(entry['pattern'])
        group['hints'].update(entry['hints'])
    groups = []
    for number, (key, group) in enumerate(sorted(definitions.items()), 1):
        if len(group['labels']) != 1:
            raise ValueError('Inconsistent keyword family label.')
        groups.append(dict(number=number, id=key, label=next(iter(group['labels'])),
                           pattern='|'.join('(?:'+p+')' for p in sorted(group['patterns'])),
                           hints=sorted(group['hints'])))
    return groups


def star_classifier(groups):
    patterns = [(g['number'], g['hints'], re.compile(g['pattern'], re.I).search) for g in groups]

    def match(text):
        if not text:
            return []
        text = unicodedata.normalize('NFC', text)
        return [number for number, hints, search in patterns
                if any(hint in text for hint in hints) and search(text)]

    return match


def checked_row(source, previous):
    rid, pid, day, rating, text = source
    prev_id, prev_pid, prev_day, prev_rating, prev_body, prev_tags = previous
    if ((rid, pid, day.isoformat(), rating) != (prev_id, prev_pid, prev_day, prev_rating)
            or bool(prev_tags) != (prev_body is not None)
            or (prev_body is not None and prev_body != text)):
        raise ValueError('A canonical original disagrees with the previous review index.')
    return rid, rating, text, prev_body


def read_base(directory, expected_count):
    metadata = json.loads((directory / 'manifest.json').read_bytes())
    release = metadata.pop('release')
    if (legacy.sha(legacy.data_bytes(metadata)) != release or metadata['schema'] != 1 or
            metadata['count'] != expected_count):
        raise ValueError('Invalid base manifest.')
    return release, metadata


def build(rows, base_dir, output, *, count=legacy.CANONICAL_ROWS):
    base, manifest = read_base(base_dir, count)
    groups = star_dictionary(manifest['groups'])
    match = star_classifier(groups)
    size_num = next(g['number'] for g in groups if g['id'] == 'size')
    ratings, with_hits, size_counts = [0]*5, [0]*5, [0]*5
    memberships = new_bodies = text_bytes = 0
    chunks = []
    # Batches reuse the original manifest's row order, pinning the ID/rating/body join at build time.
    rows = iter(rows)
    for index, (ordinal, n, digest) in enumerate(manifest['chunks']):
        old_path = base_dir / f'{ordinal:04d}.json.gz'
        payload = gzip.decompress(old_path.read_bytes())
        old_batch = json.loads(payload)
        if ordinal != index or len(old_batch) != n or legacy.sha(payload) != digest:
            raise ValueError('Invalid base batch.')
        batch = []
        for previous in old_batch:
            row = next(rows, None)
            if row is None:
                raise ValueError('Missing original rows in source.')
            rid, rating, text, stored = checked_row(row, previous)
            tags = match(text)
            ratings[rating-1] += 1
            with_hits[rating-1] += bool(tags)
            size_counts[rating-1] += size_num in tags
            memberships += len(tags)
            supplement = text if tags and stored is None else None
            if supplement is not None:
                if '\0' in supplement or len(supplement)>200000:
                    raise ValueError('Invalid matched review body.')
                new_bodies += 1
                text_bytes += len(supplement.encode('utf-8'))
            batch.append([rid, tags, supplement])
        payload = legacy.data_bytes(batch)
        if len(payload)>2_000_000:
            raise ValueError('New batch exceeds import RPC size limit.')
        chunks.append([ordinal, len(batch), legacy.sha(payload)])
        (output / old_path.name).write_bytes(gzip.compress(payload, compresslevel=5, mtime=0))
    if next(rows, None) is not None or sum(ratings) != count:
        raise ValueError('Canonical review coverage differs from the base.')
    metadata = dict(schema=2, count=count, base=base, groups=groups, chunks=chunks)
    release = legacy.sha(legacy.data_bytes(metadata))
    (output/'manifest.json').write_bytes(legacy.data_bytes(dict(release=release, **metadata)))
    return dict(release=release, base=base, rows=count, groups=len(groups), ratings=ratings,
                matching_ratings=with_hits, size=size_counts, new_bodies=new_bodies,
                new_body_bytes=text_bytes, memberships=memberships, chunks=len(chunks))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('parquet', type=Path)
    parser.add_argument('base_index', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.is_relative_to(legacy.ROOT) or output.exists():
        parser.error('Choose a new output directory outside the repository.')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp)/'data'
        stage.mkdir()
        summary = build(legacy.parquet_rows(args.parquet.resolve()), args.base_index.resolve(), stage)
        shutil.move(stage, output)
    print(json.dumps(summary))


if __name__ == '__main__':
    main()
