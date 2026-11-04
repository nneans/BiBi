"""The model's output profile: 13 aspects and 5 per-aspect sentiments, from configs/aspects.json."""
import hashlib
import json

from bibi_reviews.paths import ASPECTS_CONFIG

MODEL_FORMAT = 'bibi-joint-lora'
ASPECT_SENTIMENTS = ['POS', 'NEG', 'NEUTRAL', 'NONE', 'MIXED']

# gold-300 labels (Korean) -> model codes; 사실/재구매/애매 have no code and stay out of training
GOLD_ASPECTS = {
    '맛': 'taste', '맛·냄새': 'taste', '신선도': 'freshness', '품질': 'quality',
    '배송': 'delivery', '포장': 'packaging', '가격': 'price', '양': 'quantity',
    '양·크기': 'quantity', '식감': 'texture', '재료구성': 'ingredient_composition',
    '조리편의': 'cooking_convenience', '조리결과': 'cooking_result',
    '설명일치': 'description_match', '종합만족': 'overall_satisfaction',
    '종합불만': 'overall_satisfaction',
}
GOLD_SENTIMENTS = {'긍정': 'POS', '부정': 'NEG', '중립': 'NEUTRAL',
                   '해당없음': 'NONE', '해당 없음': 'NONE', '혼합': 'MIXED'}


def aspect_profile():
    """Snapshot of the aspect definitions, stored inside every checkpoint."""
    raw = ASPECTS_CONFIG.read_bytes()
    config = json.loads(raw)
    if config['sentiment_labels'] != ASPECT_SENTIMENTS:
        raise ValueError('configs/aspects.json sentiment order differs from the model')
    return {'id': config['id'], 'config_sha256': hashlib.sha256(raw).hexdigest(),
            'aspects': config['aspects'], 'sentiment_labels': list(ASPECT_SENTIMENTS)}
