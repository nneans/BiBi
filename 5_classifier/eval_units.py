"""How well do the ② Kiwi units (bibi_reviews.units) match the gold opinion spans? -> results/segmentation/kiwi-units.json

A: Kiwi sentence split only.  B: A + split after contrast/listing connective endings (the one the pipeline uses).
C: B + colloquial '-구'. Scored on the gold text (normalize_text output, where gold offsets live).
"""
import json
from pathlib import Path

from kiwipiepy import Kiwi

from bibi_reviews.paths import GOLD
from bibi_reviews.units import CLAUSE_EC, COLLOQUIAL_EC, score

OUT = Path(__file__).resolve().parent / 'results' / 'segmentation'


def main():
    kiwi = Kiwi()
    reviews = json.loads(GOLD.read_text(encoding='utf-8'))['reviews']
    report = {'gold': str(GOLD), 'clause_endings': sorted(CLAUSE_EC),
              'A_sentences': score(kiwi, reviews, False), 'B_sentences_plus_clauses': score(kiwi, reviews, True),
              'C_plus_colloquial_gu': score(kiwi, reviews, True, CLAUSE_EC | COLLOQUIAL_EC),
              'reference': 'HEAD 1 CRF (trained, 240 reviews per fold): span+polarity IoU50 F1 0.722 in food-gold-cv'}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'kiwi-units.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    for k in ['A_sentences', 'B_sentences_plus_clauses', 'C_plus_colloquial_gu']:
        r = report[k]
        print(f"{k}: units {r['units']} | found {r['found_iou50']:.3f} | split {r['split_opinions']:.3f} | mixed units {r['mixed_units']} ({r['mixed_unit_share']:.3f})")


if __name__ == '__main__':
    main()
