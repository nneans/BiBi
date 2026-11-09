"""Main photo of each top-30 product, into 8_dashboard/product-images/<product_id>.jpg (at most 480 px a side).

  python 8_dashboard/fetch_images.py --homepage      bbsusan.com pages listed in homepage-products.csv (og:image);
                                                     also writes product-info.json (homepage name, price, address)
  python 8_dashboard/fetch_images.py --urls x.csv    product_id,image_url per line
  python 8_dashboard/fetch_images.py --naver         Naver shopping search API (NAVER_CLIENT_ID / _SECRET); only a
                                                     result with this product's number, never a look-alike

Naver's store pages block automated visits, so they are not used. Existing photos are kept unless --force.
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
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image

from bibi_reviews.products import catalogue

OUT = Path(__file__).resolve().parent / 'product-images'
HOMEPAGE = 'https://bbsusan.com'
HOMEPAGE_MAP = Path(__file__).resolve().parent / 'homepage-products.csv'
PRODUCT_INFO = Path(__file__).resolve().parent / 'product-info.json'
TOP_PRODUCTS = 30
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
    PRODUCT_INFO.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding='utf-8')
    return found


def from_naver(products):
    cid, secret = os.environ.get('NAVER_CLIENT_ID'), os.environ.get('NAVER_CLIENT_SECRET')
    if not (cid and secret):
        sys.exit('NAVER_CLIENT_ID / NAVER_CLIENT_SECRET are not set (developers.naver.com, 검색 API)')
    found = {}
    for pid, info in products.items():
        query = re.sub(r'[\[\]()]', ' ', info['name'])
        url = 'https://openapi.naver.com/v1/search/shop.json?' + urllib.parse.urlencode({'query': query, 'display': 100})
        items = json.loads(get(url, {'X-Naver-Client-Id': cid, 'X-Naver-Client-Secret': secret}))['items']
        hit = next((i for i in items if i.get('productId') == pid or f'/products/{pid}' in i.get('link', '')), None)
        if hit:
            found[pid] = hit['image']
        time.sleep(0.15)  # the API allows 10 calls a second
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument('--homepage', action='store_true', help='bbsusan.com, via homepage-products.csv')
    src.add_argument('--urls', help='CSV of product_id,image_url')
    src.add_argument('--naver', action='store_true', help="Naver's shopping search API (key in the environment)")
    ap.add_argument('--force', action='store_true', help='replace photos that are already there')
    args = ap.parse_args()

    products = dict(list(catalogue().items())[:TOP_PRODUCTS])
    have = {f.stem for f in OUT.glob('*') if f.suffix in IMAGE_TYPES} if OUT.exists() else set()
    todo = {pid: info for pid, info in products.items() if args.force or pid not in have}
    urls = from_homepage() if args.homepage else from_list(args.urls) if args.urls else from_naver(todo)
    for pid, info in todo.items():
        if pid not in urls:
            print(f'-  {pid} {info["name"]}: no photo found')
            continue
        try:
            save(pid, get(urls[pid]))
            print(f'ok {pid} {info["name"]}')
        except Exception as e:  # noqa: BLE001 - one bad address must not stop the rest
            print(f'!  {pid} {info["name"]}: {e}')
    print(f'{sum(f.suffix in IMAGE_TYPES for f in OUT.glob("*"))} of {len(products)} products have a photo in {OUT}')


if __name__ == '__main__':
    main()
