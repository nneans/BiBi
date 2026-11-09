"""New reviews -> refreshed dashboard in one go (the dashboard's "리뷰 추가" page runs this).

  python 8_dashboard/update.py preview <new.csv>   what the CSV would add, by the DB import's own rules (read-only)
  python 8_dashboard/update.py run <new.csv>       1 DB backup + import, 2 preprocessing, 3 6_analysis of changed
                                                   products, 4 their complaint maps, 5 keywords
  python 8_dashboard/update.py refresh             steps 2-5 only: finish an update that stopped half-way

Progress goes to uploads/job.json, which the page polls. uploads/unfinished.json lists the products whose reviews
changed and that are not re-analysed yet; it is written before the DB changes and removed only when every step is
done, so an update stopped anywhere (or followed by another CSV) can always be finished with refresh.
"""
import argparse
import json
import os
import subprocess
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

from bibi_reviews.cpu import pin_to_efficiency_cores

pin_to_efficiency_cores()  # children (analysis, maps, keywords) inherit the E-core mask

import pandas as pd  # noqa: E402
from sqlalchemy import select  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
UPLOADS = HERE / 'uploads'
STATUS = UPLOADS / 'job.json'
UNFINISHED = UPLOADS / 'unfinished.json'
STEPS = [('ingest', 'DB에 반영 (중복 걸러내기)'), ('preprocess', '전처리 다시 만들기'),
         ('analyse', '바뀐 상품 다시 분석'), ('maps', '불만 리뷰 지도'), ('keywords', '리뷰 키워드')]
MINUTES_PER_PRODUCT = 3  # 6_analysis on this PC's GPU: 85 min for the 30 products
MINUTES_FIXED = 20       # maps (~15) and keywords (~5)


def ingest_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location('ingest', ROOT / '1_ingest' / 'ingest.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def all_products():
    from bibi_reviews.products import catalogue
    return catalogue()


def store():
    from bibi_reviews.backbone import ReviewStore
    try:
        s = ReviewStore()
        with s.engine.connect():
            return s
    except Exception:  # the DB server is off (it does not start with Windows): start it once, then retry
        subprocess.run(['powershell', '-ExecutionPolicy', 'Bypass', '-File', str(ROOT / 'scripts' / 'postgres_server.ps1'),
                        'start'], check=False, capture_output=True)
        time.sleep(3)
        return ReviewStore()


KEEP_BACKUPS = 8


def backup():
    """A dump of the review DB before every import (1_ingest/db/backups); undo = pg_restore (1_ingest/README.md)."""
    done = subprocess.run(['powershell', '-ExecutionPolicy', 'Bypass', '-File',
                           str(ROOT / 'scripts' / 'postgres_server.ps1'), 'backup'], capture_output=True, text=True,
                          errors='replace')
    if done.returncode:
        raise RuntimeError(f'DB 백업 실패: {(done.stderr or done.stdout)[-300:]}')
    dumps = sorted((ROOT / '1_ingest' / 'db' / 'backups').glob('bibi_reviews_*.dump'))
    for old in dumps[:-KEEP_BACKUPS]:
        old.unlink()


def read_csv(path):
    """The CSV as text columns. A file Excel re-saved is cp949: an uploaded copy is converted to UTF-8 in place
    (the DB import reads UTF-8 only); any other file is refused."""
    try:
        return pd.read_csv(path, encoding='utf-8-sig', dtype=str, keep_default_na=False)
    except UnicodeDecodeError:
        frame = pd.read_csv(path, encoding='cp949', dtype=str, keep_default_na=False)
        if path.parent.name != 'pending':
            raise ValueError('UTF-8이 아닌 파일 (엑셀에서 저장했다면 CSV UTF-8로 저장)') from None
        frame.to_csv(path, index=False, encoding='utf-8-sig')
        return frame


def compare(path):
    """(preview answer, changed product ids): what adding the CSV would do, by the DB import's rules, read-only."""
    from bibi_reviews.backbone import ReviewStore
    ingest = ingest_module()
    try:
        raw = read_csv(path)
        records = ReviewStore.prepare(raw)
    except (ValueError, pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as e:
        return {'ok': False, 'error': 'format', 'detail': str(e)[:200]}, set()
    digest = ingest.sha256(path)
    earlier = next((d for d in ingest.deliveries() if d['sha256'] == digest), None)
    if earlier:
        return {'ok': False, 'error': 'already_added', 'added': earlier['added'], 'file': earlier['file']}, set()
    s = store()
    counts = {'rows': len(records), 'new': 0, 'updated': 0, 'unchanged': 0, 'stale': 0,
              'blind_rows': sum(r['display_status'] == '블라인드' for r in records)}
    changed_products = {}
    with s.engine.connect() as c:
        for i in range(0, len(records), 1000):
            batch = records[i:i + 1000]
            found = {r.review_id: r for r in c.execute(
                select(s.review.c.review_id, s.review.c.row_hash, s.review.c.effective_at)
                .where(s.review.c.review_id.in_([r['review_id'] for r in batch])))}
            for r in batch:
                old = found.get(r['review_id'])
                if old and old.row_hash == r['row_hash']:
                    counts['unchanged'] += 1
                    continue
                if old and r['effective_at'] < old.effective_at:
                    counts['stale'] += 1
                    continue
                counts['updated' if old else 'new'] += 1
                changed_products[r['product_id']] = changed_products.get(r['product_id'], 0) + 1
    s.engine.dispose()
    top = all_products()
    created = sorted(r['created_at'] for r in records)
    touched = [pid for pid in top if pid in changed_products]
    return {'ok': True, 'file': path.name, **counts,
            'reviews_from': created[0][:10] if created else None, 'reviews_to': created[-1][:10] if created else None,
            'products_changed': len(changed_products),
            'top_products_changed': [{'product_id': p, 'name': top[p]['name'], 'reviews': changed_products[p]}
                                     for p in touched],
            'estimated_minutes': (len(touched) * MINUTES_PER_PRODUCT + MINUTES_FIXED) if touched else 0,
            'unfinished': UNFINISHED.exists()}, set(changed_products)


def preview(path):
    return compare(path)[0]


def unfinished():
    return json.loads(UNFINISHED.read_text(encoding='utf-8')) if UNFINISHED.exists() else None


def save_unfinished(products):
    tmp = UNFINISHED.with_suffix('.tmp')
    tmp.write_text(json.dumps({'products': sorted(products), 'since': now()}, ensure_ascii=False), encoding='utf-8')
    tmp.replace(UNFINISHED)


class Status:
    """The job's state in uploads/job.json, written whole each time: the page may read it at any moment."""

    def __init__(self, path, name):
        self.data = {'file': name, 'pid': os.getpid(), 'state': 'running', 'started': now(), 'finished': None,
                     'steps': [{'key': k, 'name': n, 'state': 'waiting', 'detail': None} for k, n in STEPS],
                     'counts': None, 'products': [], 'products_done': 0, 'error': None, 'missing_photos': []}
        self.path = path
        self.save()

    def step(self, key, state, detail=None):
        for s in self.data['steps']:
            if s['key'] == key:
                s['state'], s['detail'] = state, detail if detail is not None else s['detail']
        self.save()

    def save(self):
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding='utf-8')
        for _ in range(20):  # Windows refuses the swap while the server is reading the file
            try:
                tmp.replace(self.path)
                return
            except PermissionError:
                time.sleep(0.1)
        tmp.replace(self.path)


def now():
    return datetime.now().isoformat(timespec='seconds')


def stream(cmd, log, on_line=None):
    """One stage as its own process, so the GPU and memory are freed when it ends."""
    env = {**os.environ, 'PYTHONIOENCODING': 'utf-8', 'PYTHONUNBUFFERED': '1'}
    with subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          encoding='utf-8', errors='replace', env=env) as p:
        for line in p.stdout:
            log.write(line)
            log.flush()
            if on_line:
                on_line(line.rstrip())
    if p.returncode:
        raise RuntimeError(f'{Path(cmd[1]).name} stopped (exit {p.returncode}); see {log.name}')


def run(path, name=None):
    """path None: the DB already has the reviews: steps 2-5 only."""
    UPLOADS.mkdir(exist_ok=True)
    status = Status(STATUS, name or path.name)
    log = (UPLOADS / f'{Path(name or path.name).stem}.log').open('a', encoding='utf-8')
    try:
        if path is None:
            status.step('ingest', 'skipped', '이미 반영됨')
            return refresh(status, log)
        status.step('ingest', 'running')
        check, changed = compare(path)
        if not check['ok']:
            raise RuntimeError('이미 넣은 파일입니다' if check['error'] == 'already_added'
                               else f"CSV 형식 오류: {check.get('detail')}")
        before = unfinished()
        if changed:  # before the DB changes: from here on the update can always be finished
            save_unfinished(changed | set(before['products'] if before else []))
        ingest = ingest_module()
        db = store()
        backup()
        try:
            ingest.add(path, db)
        except SystemExit as e:  # ingest.add refuses a file it has seen (same hash or name)
            raise RuntimeError(str(e)) from None
        counts = ingest.deliveries()[-1]['db_import']
        if path.parent.name == 'pending':  # an upload of the page: 1_ingest/raw/ now keeps the copy
            path.unlink(missing_ok=True)
        status.data['counts'] = counts
        status.step('ingest', 'done', f"새 리뷰 {counts['new']:,} · 수정 {counts['updated']:,} · "
                                      f"이미 있음 {counts['unchanged']:,}")
        if not counts['new'] and not counts['updated'] and not before:
            for key in ('preprocess', 'analyse', 'maps', 'keywords'):
                status.step(key, 'skipped', '새 리뷰가 없어 건너뜀')
            status.data.update(state='done', finished=now())
            status.save()
            return
        return refresh(status, log)
    except Exception as e:  # noqa: BLE001 - every failure must reach the page, not only the log
        fail(status, log, 'ingest', e)
    finally:
        log.close()


def fail(status, log, current, e):
    traceback.print_exc(file=log)
    running = [x['key'] for x in status.data['steps'] if x['state'] == 'running']
    status.step(running[0] if running else current, 'failed')
    status.data.update(state='failed', finished=now(), error=str(e)[:500])
    status.save()


def refresh(status, log):
    current = 'preprocess'
    try:
        status.step('preprocess', 'running')
        try:
            ingest_module().preprocessing().rebuild()
        except SystemExit as e:  # preprocess.py stops with a message when its outputs would change unexpectedly
            raise RuntimeError(f'전처리가 멈췄습니다: {e}') from None
        status.step('preprocess', 'done')

        # products whose reviews changed and are not re-analysed yet, and those without any result
        current = 'analyse'
        pending = set((unfinished() or {'products': []})['products'])
        top = all_products()
        times = report_times()
        todo = [pid for pid in top if pid in pending or pid not in times]
        started = time.time()
        status.data['products'] = [{'product_id': p, 'name': top[p]['name']} for p in todo]
        status.step('analyse', 'running', f'0 / {len(todo)}')
        if todo:
            def progress(line):
                if line.startswith(('done ', 'error ')):
                    status.data['products_done'] += 1
                    status.step('analyse', 'running', f"{status.data['products_done']} / {len(todo)}")
            stream([sys.executable, '6_analysis/analyze_product.py', *todo], log, progress)
        after = report_times()
        failed = [p for p in todo if after.get(p, 0) < started]
        save_unfinished(failed)  # kept until maps and keywords are done too
        status.step('analyse', 'failed' if failed else 'done',
                    f'{len(todo) - len(failed)}개 상품' + (f' (실패 {len(failed)})' if failed else ''))

        current = 'maps'
        status.step('maps', 'running')
        # maps of the re-analysed products, and of any product that has none yet (all 539 take hours: not each time)
        ready = [p for p in todo if p not in failed]
        stream([sys.executable, '8_dashboard/build_graph.py', *ready], log)
        stream([sys.executable, '8_dashboard/build_graph.py', '--all-analysed', '--missing'], log)
        status.step('maps', 'done', f'{len(ready)}개 상품')
        current = 'keywords'
        status.step('keywords', 'running')
        stream([sys.executable, '8_dashboard/build_keywords.py', '--all-analysed'], log)  # compared with each other
        status.step('keywords', 'done')

        photos = HERE / 'product-images'
        status.data['missing_photos'] = [top[p]['name'] for p in todo  # the ones just analysed
                                         if not any((photos / f'{p}{e}').exists() for e in ('.jpg', '.png', '.webp'))]
        if failed:
            status.data.update(state='failed', finished=now(),
                               error='분석하지 못한 상품: ' + ', '.join(top[p]['name'] for p in failed))
        else:
            UNFINISHED.unlink(missing_ok=True)
            status.data.update(state='done', finished=now())
        status.save()
    except Exception as e:  # noqa: BLE001 - every failure must reach the page, not only the log
        fail(status, log, current, e)


def report_times():
    """product id -> modification time of its current report.json (bibi_reviews.results)."""
    from bibi_reviews.results import current_results
    return {pid: (f / 'report.json').stat().st_mtime for pid, f in current_results().items()}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['preview', 'run', 'refresh'])
    ap.add_argument('csv', type=Path, nargs='?')
    ap.add_argument('--name', help='refresh: the file name shown on the page (the update being finished)')
    args = ap.parse_args()
    if args.command != 'refresh' and args.csv is None:
        ap.error('a CSV file is needed')
    if args.command == 'preview':
        print(json.dumps(preview(args.csv), ensure_ascii=False, indent=1))
    elif args.command == 'run':
        run(args.csv.resolve())
    else:
        run(None, args.name or '(남은 단계 다시 하기)')


if __name__ == '__main__':
    main()
