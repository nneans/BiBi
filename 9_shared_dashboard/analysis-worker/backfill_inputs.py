"""Read the last successfully published local daily worker input and frozen units."""

from collections import Counter, defaultdict
from pathlib import Path
import re

from pipeline import ProductCache, SOURCE_COMMIT, _validate_result, normalize_uploads, read_json, validate_product_id


class SnapshotInputError(ValueError):
    """A local snapshot cannot safely identify the backfill scope."""


def _require(condition, message):
    if not condition:
        raise SnapshotInputError(message)


def _published_sources(cache):
    guard = read_json(cache / 'daily-success.json')
    revision, run_id = guard['revision'], guard['run_id']
    _require(type(revision) is int and revision >= 0 and isinstance(run_id, str)
             and re.fullmatch(r'[0-9a-fA-F-]{36}', run_id), 'Local publication receipt is invalid.')
    archive = read_json(cache / 'inputs' / f'{revision}.json')
    _require(type(archive['revision']) is int and archive['revision'] == revision, 'Input archive revision differs from publication.')
    normalized = normalize_uploads(archive['rows'])
    uploads = {row['review_id']: row for row in normalized}
    _require(len(uploads) == len(normalized), 'Published input archive contains duplicate review IDs.')
    runtime = cache / 'pipeline/runtime'
    _require(read_json(runtime / 'uploads.json') == normalized, 'Prepared uploads differ from the last publication.')
    index = read_json(runtime / 'input-index.json')
    folders = [path for path in (cache / 'runs' / run_id).glob('output-*')
               if re.fullmatch(r'output-[0-9a-f]{32}', path.name)
               and path.resolve().is_relative_to(cache) and (path / 'mdl.json').is_file()
               and (path / 'asp.json').is_file()]
    _require(len(folders) == 1, 'The local published model snapshot is missing or ambiguous.')
    model, aspects = (read_json(folders[0] / name) for name in ('mdl.json', 'asp.json'))
    provenance = read_json(runtime / 'provenance.json')
    products = index['products']
    _require(products and set(products) == set(model['p']) == set(aspects['p']) == set(provenance)
             and model['provenance'] == provenance, 'Prepared product provenance differs from the publication.')
    _require(model['source_commit'] == SOURCE_COMMIT and model['until'] == index['until']
             and re.fullmatch(r'[0-9a-f]{64}', model['checkpoint_id']), 'Published model identity or date differs.')
    for pid, info in products.items():
        validate_product_id(pid)
        record = provenance[pid]
        _require(record['source_commit'] == SOURCE_COMMIT and info['fingerprint'] == record['input_sha256']
                 and re.fullmatch(r'[0-9a-f]{64}', info['fingerprint'])
                 and re.fullmatch(r'[0-9a-f]{64}', record['checkpoint_id'])
                 and type(info['reviews']) is int and info['reviews'] > 0 and info['reviews'] == aspects['p'][pid]['r'],
                 'One or more product boundaries differ from the publication.')
    return guard, runtime, products, uploads, model


def _product_indices(table):
    groups = defaultdict(list)
    for position, pid in enumerate(table['product_id'].to_pylist()):
        groups[pid].append(position)
    return groups


def installed_snapshot(cache_dir):
    """Return local-only metadata and an iterator of (product ID, reviews, units path).

    ``cache_dir`` is the worker cache containing ``daily-success.json``. No
    data is loaded from the internet and no worker cache files are written.
    """
    cache = Path(cache_dir).resolve()
    try:
        guard, runtime, products, uploads, model = _published_sources(cache)
    except FileNotFoundError:
        raise SnapshotInputError('Run the daily worker successfully on this PC before opening its published backfill inputs.') from None
    except SnapshotInputError:
        raise
    except (OSError, AttributeError, KeyError, TypeError, ValueError):
        raise SnapshotInputError('The local publication receipt or input archive could not be verified.') from None

    try:
        import pyarrow.compute as pc
        import pyarrow.parquet as pq
    except ImportError:
        raise SnapshotInputError('Use the enrolled analysis worker Python environment to open its Parquet inputs.') from None

    try:
        output = runtime / '2_preprocessing/output'
        canonical = pq.read_table(output / 'canonical_products/reviews_normal_canonical.parquet', columns=[
            'product_id', 'review_id', 'product_name', 'review_text_raw', 'rating', 'created_at',
        ])
        created_at = canonical.schema.get_field_index('created_at')
        # Mirror the upstream analyzer's Windows-safe timezone conversion.
        canonical = canonical.set_column(created_at, 'created_at', pc.cast(canonical['created_at'], 'string'))
        text = pq.read_table(output / 'analysis_text.parquet', columns=['product_id', 'review_id', 'analysis_text', 'purchase_id'])
        canonical_positions, text_positions = _product_indices(canonical), _product_indices(text)
        _require(set(canonical_positions) == set(text_positions) == set(products), 'Prepared Parquet products differ from the publication.')

        def reviews_for(pid):
            prepared = text.take(text_positions[pid]).to_pylist()
            by_id = {row['review_id']: row for row in prepared}
            rows = canonical.take(canonical_positions[pid]).to_pylist()
            ids = {row['review_id'] for row in rows}
            _require(len(rows) == len(ids) == len(by_id) == len(prepared) == products[pid]['reviews']
                     and ids == by_id.keys(), 'Prepared review IDs or product counts differ from the publication.')
            return [dict(row, analysis_text=by_id[row['review_id']]['analysis_text'],
                         purchase_id=by_id[row['review_id']]['purchase_id']) for row in rows]

        cache_root = cache / 'pipeline/products'
        _require(cache_root.is_dir() and cache_root.resolve().is_relative_to(cache), 'The local frozen product cache is missing.')
        product_cache = ProductCache(cache_root)
        frozen, product_checkpoints, unit_count, date_from, date_to = {}, {}, 0, None, None
        remaining_uploads = dict(uploads)
        seen = set()
        for pid, info in products.items():
            rows = reviews_for(pid)
            ids = {row['review_id'] for row in rows}
            _require(not seen & ids, 'Prepared inputs contain duplicate review IDs across products.')
            seen.update(ids)
            for row in rows:
                receipt = remaining_uploads.pop(str(row['review_id']), None)
                if receipt is not None:
                    _require(all(row[key] == receipt[key] for key in ('product_id', 'review_text_raw', 'rating')),
                             'Prepared review text or identity differs from the published upload.')
                day = row['created_at'][:10]
                date_from = min(date_from or day, day)
                date_to = max(date_to or day, day)
            folder = product_cache.get(pid, info['fingerprint'])
            _require(folder is not None, 'A published product is missing verified frozen analysis units.')
            unit_path = folder / 'units.jsonl'
            _require(unit_path.resolve().is_relative_to(cache), 'A frozen unit path escapes the local worker cache.')
            checkpoint = model['provenance'][pid]['checkpoint_id']
            _validate_result(folder, {row['review_id']: row for row in rows}, checkpoint)
            unit_count += read_json(folder / 'report.json')['units']
            product_checkpoints[pid] = checkpoint
            frozen[pid] = unit_path

        _require(not remaining_uploads and date_to == model['until'], 'Published uploads or review dates were not fully accounted for.')
        _require(read_json(cache / 'daily-success.json') == guard, 'Publication changed during snapshot validation. Retry after the daily worker finishes.')
        metadata = {'revision': guard['revision'], 'run_id': guard['run_id'], 'until': model['until'],
                    'date_from': date_from, 'date_to': date_to, 'source_commit': model['source_commit'],
                    'checkpoint_id': model['checkpoint_id'], 'product_checkpoints': product_checkpoints,
                    'checkpoint_counts': dict(Counter(product_checkpoints.values())),
                    'products': len(products), 'reviews': len(seen), 'upload_reviews': len(uploads), 'units': unit_count}
        return metadata, ((pid, reviews_for(pid), unit_path) for pid, unit_path in frozen.items())
    except SnapshotInputError:
        raise
    except (OSError, AttributeError, KeyError, TypeError, ValueError):
        raise SnapshotInputError('The local published review data or cached analysis evidence could not be verified.') from None
