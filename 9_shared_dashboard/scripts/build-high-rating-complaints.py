"""Build private high-rating review evidence from pinned original BiBi results."""

import argparse
from collections import Counter, defaultdict
from datetime import date
import hashlib
import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'analysis-worker'))
from augment_quantity_history import RESULTS, SOURCE_COMMIT, pinned_sources
from export_snapshot import product_metadata
from high_rating_complaints import index_product, product_complaints
from production_hybrid import ASPECTS, BASE_MODEL, _apply_review, load_product_corrections, review_key


POLICY = '7_report/complaints/results/2026-11-05-factual-expiry-v2'


def read_json(path):
    return json.loads(path.read_bytes())


def write_json(path, data, *, mode='w'):
    with path.open(mode, encoding='utf-8', newline='\n') as stream:
        json.dump(data, stream, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def git_bytes(repo, relative):
    return subprocess.check_output(['git', '-C', str(repo), 'show', f'{SOURCE_COMMIT}:{relative}'])


def archive_policy(repo):
    summary = json.loads(git_bytes(repo, POLICY+'/summary.json'))
    if summary['source_checkpoint'][:12] != RESULTS.name or summary['policy_checkpoint'] != BASE_MODEL:
        raise ValueError('Unexpected model checkpoint in archived final decisions')
    overrides = defaultdict(dict)
    for line in git_bytes(repo, POLICY+'/overrides.jsonl').splitlines():
        if line.strip():
            unit = json.loads(line)
            product = overrides[unit['product_id']]
            if unit['unit_id'] in product:
                raise ValueError('Duplicate policy correction')
            product[unit['unit_id']] = unit
    products = json.loads(git_bytes(repo, POLICY+'/products.json'))
    return summary, {row['product_id']:row for row in products}, overrides


def final_units(path, expected_hash, pid, overrides, expected, stats):
    """Replay locked factual-expiry decisions before applying the worker's verified review policy."""
    policy_negative = set()
    pending = dict(overrides)
    corrected = defaultdict(list)
    audit_by_review = {}
    available = load_product_corrections(pid)
    fingerprint = hashlib.sha256()
    unit_count = neg_units = 0
    audited_keys = {}
    with path.open('rb') as stream:
        for line in stream:
            fingerprint.update(line)
            if not line.strip():
                continue
            unit = json.loads(line)
            rid = str(unit['review_id'])
            if unit['product_id'] != pid:
                raise ValueError('Misattributed model unit')
            unit_count += 1
            override = pending.pop(unit['unit_id'], None)
            if override:
                if (override['review_id'] != rid or override['unit'] != unit['unit'] or
                        override['model_aspect_sentiments'] != unit['aspect_sentiments']):
                    raise ValueError('Unit identity or source decision differs from archived policy')
                unit = dict(unit, aspect_sentiments=override['aspect_sentiments'], opinions=override['opinions'])
                stats['policy_overrides'] += 1
            if 'NEG' in unit['aspect_sentiments'].values():
                policy_negative.add(rid)
                neg_units += 1
            if available and rid not in audited_keys:
                key = review_key(pid, rid, unit['analysis_text'])
                audited_keys[rid] = available.get(key)
            audit = audited_keys.get(rid)
            if audit is not None:
                corrected[rid].append(unit)
                audit_by_review[rid] = audit
            else:
                yield unit
    if (fingerprint.hexdigest() != expected_hash or pending or unit_count != expected['units']
            or len(policy_negative) != expected.get('after_negative_reviews',0)
            or neg_units != expected.get('after_negative_units',0)):
        raise ValueError('Unit hashes or post-policy counts do not match the pinned model publication for '+pid)
    stats['base_negative_reviews'] += len(policy_negative)
    stats['units'] += unit_count
    stats['audited_reviews'] += len(corrected)
    for rid, units in corrected.items():
        yield from _apply_review(units, audit_by_review[rid], None, None, None)


def raw_rows(parquet):
    import duckdb
    with duckdb.connect() as db:
        cursor = db.execute("""
          select product_id,review_id,cast(created_at at time zone 'Asia/Seoul' as date),rating,review_text_raw
          from read_parquet(?) order by product_id,review_id
        """, [str(parquet)])
        while values := cursor.fetchmany(8192):
            for pid, rid, day, score, original in values:
                yield dict(product_id=pid,review_id=rid,created_at=day,rating=score,review_text_raw=original)


def extract(repo, parquet, output):
    summary, by_product, overrides = archive_policy(repo)
    expected = {r['product_id']:r['sha256'] for r in summary['inputs']}
    pins = pinned_sources(repo, repo / RESULTS)
    if set(pins) != set(expected) or set(by_product) != set(pins) or any(pins[p][0] != h for p,h in expected.items()):
        raise ValueError('Pinned model inputs differ from active historical policy')
    stats = Counter()
    rows = []
    products = set()
    identities = set()
    for pid, items in itertools.groupby(raw_rows(parquet), key=lambda row:row['product_id']):
        originals = list(items)
        ids = {r['review_id'] for r in originals}
        if pid in products or ids & identities or len(ids) != len(originals):
            raise ValueError('Repeated review ID or product')
        identities.update(ids)
        products.add(pid)
        oid, cached = pins[pid]
        units_path = cached if cached.is_file() else repo / RESULTS / pid / 'units.jsonl'
        report = read_json(repo / RESULTS / pid / 'report.json')
        if len(originals) != report['reviews'] or report['joint_model']['checkpoint_id'] != summary['source_checkpoint']:
            raise ValueError('Original corpus does not match archived model coverage')
        units = final_units(units_path, oid, pid, overrides.get(pid, {}), by_product[pid], stats)
        rows.extend(product_complaints(pid, originals, units, ASPECTS))
    if (products != set(pins) or len(identities) != summary['full_population']['reviews']
            or stats['base_negative_reviews'] != summary['totals']['after_negative_reviews']
            or stats['policy_overrides'] != summary['totals']['changed_units']):
        raise ValueError('Incomplete backfill')
    write_json(output, dict(analyzed=len(identities), rows=rows), mode='x')
    print(json.dumps(dict(**stats, examined=len(identities), products=len(products), high_complaints=len(rows),
                          by_rating=Counter(r['rating'] for r in rows))))


def assemble(assets, original, uploads, revision):
    baseline, upload = read_json(original), read_json(uploads)
    asp, mdl = read_json(assets/'asp.json'), read_json(assets/'mdl.json')
    dashboard_catalogue = read_json(ROOT/'analysis-worker/catalogue.json')
    known_products = dashboard_catalogue['products']
    categories = {product['cat'] for product in known_products.values()}
    if not all(isinstance(cat, str) and cat for cat in categories):
        raise ValueError('Invalid dashboard catalogue categories')
    origins, by_product = {}, defaultdict(list)
    for source, payload in [('baseline',baseline), ('upload',upload)]:
        if type(payload['analyzed']) is not int or payload['analyzed'] < len(payload['rows']):
            raise ValueError('Invalid analysis coverage')
        for row in payload['rows']:
            rid, pid, score = row['id'],row['pid'],row['rating']
            if not isinstance(rid,str) or not isinstance(pid,str) or not rid or not pid or rid in origins or score not in (4,5):
                raise ValueError('Invalid or duplicate combined high-rating record')
            date.fromisoformat(row['date'])
            if not isinstance(row['text'],str) or not row['text'].strip():
                raise ValueError('Missing original review')
            for mapping, allowed in [('reasons',ASPECTS), ('subreasons',{'size','weight','count'})]:
                reasons = row[mapping]
                if not isinstance(reasons,dict) or not reasons.keys()<=allowed or any(
                        not isinstance(e,list) or not e or any(not isinstance(q,str) or not q.strip() for q in e)
                        for e in reasons.values()):
                    raise ValueError('Invalid evidence mapping')
            if not row['reasons'] or (row['subreasons'] and 'quantity' not in row['reasons']):
                raise ValueError('Missing reason or invalid quantity subtype')
            if len(row['reasons'])>1:
                row['reasons'].pop('overall_satisfaction',None)
            origins[rid] = source
            by_product[pid].append(row)
    uploaded = {rid for rid, source in origins.items() if source=='upload'}
    counts, subtype_counts = Counter(), Counter()
    shard_for = asp['shard']
    groups = defaultdict(list)
    for pid,rows in by_product.items():
        for row in rows:
            counts.update(row['reasons'].keys())
            subtype_counts.update(row['subreasons'].keys())
        groups[shard_for.get(pid,0)].append(pid)
    catalogue, meta = {}, {}
    if upload.get('uploadRevision', revision) != revision:
        raise ValueError('Uploaded review evidence does not match the requested revision')
    with tempfile.TemporaryDirectory(dir=assets.parent) as tmp:
        stage=Path(tmp)
        for path in sorted((assets/'fl').glob('s*.json')):
            shard=int(path.stem[1:])
            data=read_json(path)
            for pid in list(data):
                if 'high_rating_complaints' in data[pid]:
                    del data[pid]['high_rating_complaints']
                    if not data[pid] and pid not in asp['p']:
                        del data[pid]
            for pid in groups.pop(shard,[]):
                if pid in asp['p'] and pid not in known_products:
                    raise ValueError('Historical product is missing from the dashboard catalogue')
                name = known_products[pid]['name'] if pid in known_products else upload['products'][pid][0]
                info = product_metadata(pid, name, None, dashboard_catalogue)
                if not info['full'] or info['c'] not in categories:
                    raise ValueError('Missing or unknown dashboard product category')
                catalogue[pid]=[info['full'],info['c'],shard]
                rows=sorted(by_product[pid],key=lambda x:(x['date'],x['id']),reverse=True)
                meta[pid]=index_product(rows,uploaded)
                data.setdefault(pid,{})['high_rating_complaints']=rows
            write_json(stage/path.name,data)
        if groups:
            raise ValueError('Missing model evidence shard')
        mdl['high_rating_complaints']=dict(schema=1,analyzed=baseline['analyzed']+upload['analyzed'],
              uploaded_at_analysis=upload['analyzed'],uploadRevision=revision,products=meta,catalogue=catalogue)
        write_json(stage/'mdl.json',mdl)
        for path in stage.glob('s*.json'):
            path.replace(assets/'fl'/path.name)
        (stage/'mdl.json').replace(assets/'mdl.json')
    scores=Counter(r['rating'] for rows in by_product.values() for r in rows)
    print(json.dumps(dict(review_count=len(origins),by_rating=scores,by_source=Counter(origins.values()),by_reason=counts,
                          by_subreason=subtype_counts,products=len(meta)),sort_keys=True))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    commands=p.add_subparsers(dest='action',required=True)
    extract_args=commands.add_parser('extract')
    for name in ('repo','parquet','output'):
        extract_args.add_argument(name,type=Path)
    assemble_args=commands.add_parser('assemble')
    for name in ('assets','original','uploads'):
        assemble_args.add_argument(name,type=Path)
    assemble_args.add_argument('--upload-revision',required=True,type=int)
    args=p.parse_args()
    if args.action=='extract':
        extract(args.repo.resolve(),args.parquet.resolve(),args.output.resolve())
    else:
        assemble(args.assets.resolve(),args.original.resolve(),args.uploads.resolve(),args.upload_revision)


if __name__=='__main__':
    main()
