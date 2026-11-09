"""Every product to analyse, from the official preprocessing output (product_name_mapping.csv), largest first.

A product is a product_id, never merged with another. A category, if any, comes from the draft in archive/
(not official): until the store's own categories arrive it is only written into reports, never used to analyse.
"""
import csv
import json

from bibi_reviews.paths import PRODUCT_CATEGORIES, PRODUCT_NAMES

NO_CATEGORY = '-'


def catalogue():
    """product_id -> {'name', 'category', 'reviews', 'store_name'}; name is the short name of the draft where there
    is one, store_name the product's full name in the store (its most frequent name in the reviews)."""
    with PRODUCT_NAMES.open(encoding='utf-8-sig') as f:
        rows = sorted(csv.DictReader(f), key=lambda r: (-int(r['product_review_count']), r['product_id']))
    draft = ({p['product_id']: p for p in json.loads(PRODUCT_CATEGORIES.read_text(encoding='utf-8'))}
             if PRODUCT_CATEGORIES.exists() else {})
    return {r['product_id']: {'name': draft.get(r['product_id'], {}).get('short_name') or r['canonical_product_name'],
                              'category': draft.get(r['product_id'], {}).get('category', NO_CATEGORY),
                              'reviews': int(r['product_review_count']),
                              'store_name': r['canonical_product_name']}
            for r in rows}
