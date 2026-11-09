"""Main photo of each product, into 8_dashboard/product-images/<product_id>.jpg (at most 480 px a side).

  python 8_dashboard/fetch_images.py --homepage      bbsusan.com pages listed in homepage-products.csv (og:image);
                                                     also writes product-info.json (homepage name, price, address)
  python 8_dashboard/fetch_images.py --homepage-match  products not in homepage-products.csv whose name nearly equals a
                                                     bbsusan.com product (category pages, MIN_NAME_MATCH): its photo,
                                                     and a "similar product" link in product-info.json
  python 8_dashboard/fetch_images.py --reviews       the rest: one buyer photo from the review CSVs (1_ingest/raw), a
                                                     5-star (else 4-star) review with the most helpful votes, then the
                                                     longest text;
                                                     --skip N takes each product's N+1-th candidate (a bad photo)
  python 8_dashboard/fetch_images.py --urls x.csv    product_id,image_url per line (hand-picked replacements)
  python 8_dashboard/fetch_images.py --naver         Naver shopping search API, every product without a photo; only
                                                     a result with this product's number, never a look-alike. Key:
                                                     NAVER_CLIENT_ID / NAVER_CLIENT_SECRET in the environment or in
                                                     8_dashboard/naver-api.env (KEY=value lines, not in git)

Naver's store pages block automated visits, so they are not used. Existing photos are kept unless --force.
Where each photo came from is kept in product-images/sources.csv.
"""
import argparse
import csv
import html
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image

from bibi_reviews.products import catalogue

OUT = Path(__file__).resolve().parent / 'product-images'
HOMEPAGE = 'https://bbsusan.com'
HOMEPAGE_MAP = Path(__file__).resolve().parent / 'homepage-products.csv'
PRODUCT_INFO = Path(__file__).resolve().parent / 'product-info.json'
TOP_PRODUCTS = 30  # the hand-matched homepage pairs (homepage-products.csv) cover these
NAVER_KEYS = Path(__file__).resolve().parent / 'naver-api.env'
SOURCES = OUT / 'sources.csv'
RAW = Path(__file__).resolve().parents[1] / '1_ingest' / 'raw'
# --homepage-match: a name score this high was the right product or the same item in another size in the 30
# hand-matched pairs; below it look-alikes start (캘리포니아 블렌드 -> 혼합야채)
MIN_NAME_MATCH = 0.8
NAME_STOP = {'냉동', '국내산', '국산', '비비수산', '네이버', '단독', '특가', '무료배송', '당일', '발송', '정품', '신선',
             '산지직송'}
MAX_SIDE = 480
IMAGE_TYPES = ('.jpg', '.png', '.webp')
AGENT = 'BiBi-dashboard/1.0'


def get(url, headers=None):
    req = urllib.request.Request(url, headers={'User-Agent': AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def save(pid, data):
    img = Image.open(io.BytesIO(data)).convert('RGB')
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    OUT.mkdir(exist_ok=True)
    img.save(OUT / f'{pid}.jpg', quality=85)


def from_list(path):
    found = {}
    with open(path, encoding='utf-8-sig', newline='') as f:
        for row in csv.reader(f):
            if len(row) >= 2 and row[0].strip().isdigit() and row[1].strip().startswith('http'):
                found[row[0].strip()] = row[1].strip()
    return found


def meta(page, prop):
    m = re.search(rf'<meta property="{prop}" content="([^"]*)"', page)
    return html.unescape(m.group(1)) if m else None


def from_homepage():
    """Photo addresses from the homepage; each product's homepage name, price and page into PRODUCT_INFO."""
    found, info = {}, {}
    with open(HOMEPAGE_MAP, encoding='utf-8-sig', newline='') as f:
        for row in csv.DictReader(f):
            url = f"{HOMEPAGE}/product/detail.html?product_no={row['homepage_product_no']}"
            page = get(url).decode('utf-8', 'replace')
            if meta(page, 'og:image'):
                found[row['product_id']] = meta(page, 'og:image')
            price = meta(page, 'product:sale_price:amount') or meta(page, 'product:price:amount')
            info[row['product_id']] = {'name': meta(page, 'og:title'), 'price': int(price) if price else None,
                                       'url': url, 'same_item': row['match'].startswith('same item')}
            time.sleep(0.5)  # a small shop's server: one page at a time, slowly
    write_info(info)
    return found


def write_info(entries):
    info = json.loads(PRODUCT_INFO.read_text(encoding='utf-8')) if PRODUCT_INFO.exists() else {}
    info.update(entries)
    PRODUCT_INFO.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding='utf-8')


def homepage_products():
    """product_no -> name of every product on bbsusan.com's category pages (robots.txt allows them)."""
    todo = sorted({int(c) for c in re.findall(r'list\.html\?cate_no=(\d+)', get(HOMEPAGE + '/').decode('utf-8', 'replace'))})
    seen, products = set(), {}
    while todo:
        cate = todo.pop(0)
        if cate in seen:
            continue
        seen.add(cate)
        for page_no in range(1, 60):
            try:
                page = get(f'{HOMEPAGE}/product/list.html?cate_no={cate}&page={page_no}').decode('utf-8', 'replace')
            except urllib.error.HTTPError:
                break  # a hidden or removed category
            time.sleep(0.5)
            todo += [int(c) for c in re.findall(r'list\.html\?cate_no=(\d+)', page) if int(c) not in seen]
            found = {no: html.unescape(re.sub(r'<[^>]+>', '', name)).strip() for no, name in re.findall(
                r'<li id="anchorBoxId_(\d+)".*?<p class="name">.*?</strong>\s*<span[^>]*>(.*?)</span>', page, re.S)}
            new = set(found) - set(products)
            products.update(found)
            if not new:
                break
    return products


def name_words(name):
    name = re.sub(r'\[[^\]]*\]|\([^)]*\)', ' ', name.lower())
    words = re.findall(r'[가-힣a-z]+|\d+(?:\.\d+)?(?:kg|g|ml|l|미|개|팩|마리|입|봉)?', name)
    return {w for w in words if w not in NAME_STOP and len(w) > 1}


def name_score(a, b):
    wa, wb = name_words(a), name_words(b)
    if not wa or not wb:
        return 0
    shared = len(wa & wb)
    return shared / min(len(wa), len(wb)) * 0.6 + shared / len(wa | wb) * 0.4


def from_homepage_match(products):
    """Photos of products whose name nearly equals a homepage product's; product-info.json marks them similar."""
    home = homepage_products()
    found, info = {}, {}
    for pid, item in products.items():
        score, no = max(((max(name_score(n, h) for n in (item.get('store_name') or '', item['name'])), no)
                         for no, h in home.items()), default=(0, None))
        if score < MIN_NAME_MATCH:
            continue
        url = f'{HOMEPAGE}/product/detail.html?product_no={no}'
        page = get(url).decode('utf-8', 'replace')
        time.sleep(0.5)
        if meta(page, 'og:image'):
            found[pid] = meta(page, 'og:image')
            price = meta(page, 'product:sale_price:amount') or meta(page, 'product:price:amount')
            info[pid] = {'name': meta(page, 'og:title'), 'price': int(price) if price else None, 'url': url,
                         'same_item': False, 'matched': f'name {score:.2f}'}
    write_info(info)
    return found


def from_reviews(products, skip):
    """One buyer photo per product from the delivered review CSVs: 5 stars first (4 if none), most helpful votes,
    longest text."""
    candidates = {}
    for path in sorted(RAW.glob('*.csv')):
        with open(path, encoding='utf-8-sig', newline='') as f:
            for row in csv.DictReader(f):
                url = row.get('포토/영상', '').split()[0] if row.get('포토/영상', '').startswith('http') else ''
                stars = int(row.get('구매자평점') or 0)
                if row['상품번호'] in products and url and stars >= 4 and row.get('전시상태') != '블라인드':
                    helpful = int(row.get('리뷰도움수') or 0)
                    candidates.setdefault(row['상품번호'], []).append((stars, helpful, len(row.get('리뷰상세내용', '')), url))
    found = {}
    for pid, rows in candidates.items():
        rows.sort(reverse=True)
        if len(rows) > skip.get(pid, 0):
            found[pid] = rows[skip.get(pid, 0)][-1]
    return found


def naver_keys():
    keys = {k: os.environ.get(k) for k in ('NAVER_CLIENT_ID', 'NAVER_CLIENT_SECRET')}
    if not all(keys.values()) and NAVER_KEYS.exists():
        for line in NAVER_KEYS.read_text(encoding='utf-8').splitlines():
            k, _, v = line.partition('=')
            if k.strip() in keys and v.strip():
                keys[k.strip()] = v.strip()
    if not all(keys.values()):
        sys.exit(f'NAVER_CLIENT_ID / NAVER_CLIENT_SECRET are not set (developers.naver.com, 검색 API): '
                 f'environment or {NAVER_KEYS}')
    return keys['NAVER_CLIENT_ID'], keys['NAVER_CLIENT_SECRET']


def from_naver(products):
    """The store's own listing of each product: tried with its full store name, its short name, then with the
    shop's name added; a result counts only when its product number is this product's."""
    cid, secret = naver_keys()
    found = {}
    for pid, info in products.items():
        names = [info.get('store_name'), info['name']]
        queries = dict.fromkeys(re.sub(r'[\[\]()]', ' ', q).strip() for q in [*names, f"비비수산 {info['name']}"] if q)
        for query in queries:
            url = 'https://openapi.naver.com/v1/search/shop.json?' + urllib.parse.urlencode({'query': query, 'display': 100})
            items = json.loads(get(url, {'X-Naver-Client-Id': cid, 'X-Naver-Client-Secret': secret}))['items']
            time.sleep(0.15)  # the API allows 10 calls a second
            hit = next((i for i in items if i.get('productId') == pid or f'/products/{pid}' in i.get('link', '')), None)
            if hit:
                found[pid] = hit['image']
                break
    return found


def record(pid, source, url):
    rows = {}
    if SOURCES.exists():
        with open(SOURCES, encoding='utf-8', newline='') as f:
            rows = {r['product_id']: r for r in csv.DictReader(f)}
    rows[pid] = {'product_id': pid, 'source': source, 'url': url}
    with open(SOURCES, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, ['product_id', 'source', 'url'])
        w.writeheader()
        w.writerows(rows[k] for k in sorted(rows))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument('--homepage', action='store_true', help='bbsusan.com, via homepage-products.csv')
    src.add_argument('--homepage-match', action='store_true', help='bbsusan.com products with a nearly equal name')
    src.add_argument('--reviews', action='store_true', help='a buyer photo from the review CSVs')
    ap.add_argument('--skip', nargs='*', default=[], metavar='PID[:N]',
                    help='--reviews: take candidate N (default 1) of these products instead of the first')
    src.add_argument('--urls', help='CSV of product_id,image_url')
    src.add_argument('--naver', action='store_true', help="Naver's shopping search API (key in the environment)")
    ap.add_argument('--force', action='store_true', help='replace photos that are already there')
    args = ap.parse_args()

    products = (dict(list(catalogue().items())[:TOP_PRODUCTS]) if args.homepage else catalogue())
    have = {f.stem for f in OUT.glob('*') if f.suffix in IMAGE_TYPES} if OUT.exists() else set()
    todo = {pid: info for pid, info in products.items() if args.force or pid not in have}
    skip = {k: int(n or 1) for k, _, n in (s.partition(':') for s in args.skip)}
    if args.skip:
        todo.update({pid: products[pid] for pid in skip if pid in products})
    source = ('homepage' if args.homepage else 'homepage-match' if args.homepage_match else 'review' if args.reviews
              else 'naver' if args.naver else 'url')
    urls = (from_homepage() if args.homepage else from_homepage_match(todo) if args.homepage_match
            else from_reviews(todo, skip) if args.reviews else from_list(args.urls) if args.urls else from_naver(todo))
    for pid, info in todo.items():
        if pid not in urls:
            print(f'-  {pid} {info["name"]}: no photo found')
            continue
        try:
            save(pid, get(urls[pid]))
            record(pid, source, urls[pid])
            print(f'ok {pid} {info["name"]}')
        except Exception as e:  # noqa: BLE001 - one bad address must not stop the rest
            print(f'!  {pid} {info["name"]}: {e}')
    print(f'{sum(f.suffix in IMAGE_TYPES for f in OUT.glob("*"))} of {len(products)} products have a photo in {OUT}')


if __name__ == '__main__':
    main()
