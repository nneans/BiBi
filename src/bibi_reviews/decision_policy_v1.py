"""Conservative inference correction; neural probabilities remain untouched."""
import hashlib
from pathlib import Path
import re

POLICY_ID = 'factual-expiry-v1'
EXPIRY = r'(?:유통|소비)\s*기한'
DATE = r'(?:\d{2,4}[./-]\s*\d{1,2}[./-]\s*\d{1,2}|(?:\d{2,4}년\s*)?(?:\d{1,2}월\s*)?\d{1,2}일)'
FACT = re.compile(rf'(?:{EXPIRY}\s*(?:은|는|이|도|:)?\s*)?{DATE}\s*(?:까지)?'
                  r'(?:고요|구요|이고요|이고|네요|에요|예요|입니다|이에요|더라고요|였어요)?[\s.,!~ㅋㅎ]*')
# shortcut: conservatively retain a date when the full review contains risk cues; broader context needs new held-out data.
RISK = re.compile(r'짧|임박|지났|지나|지난|적게|아쉽|불만|빨리|부지런|모르겠|이상|ㅜ|ㅠ|별로|처분|버렸|버리|왜|대체|어이|실망|급하|빠듯|촉박|널널한게|\?|ㅡ[.ㅡ]')


def policy_metadata():
    return {'id': POLICY_ID, 'source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}


def validate_policy(policy):
    if policy != policy_metadata():
        raise ValueError('Unsupported decision policy or policy source fingerprint mismatch')


def correct_factual_expiry(row):
    """Change only quality/freshness NEG or MIXED on an expiry-date-only fact."""
    unit = row['unit'].strip()
    context = row.get('analysis_text') or row.get('review_text') or row.get('review') or unit
    if not FACT.fullmatch(unit) or not re.search(EXPIRY, context + ' ' + unit) or RISK.search(context):
        return row
    changed = {a: s for a, s in row['aspect_sentiments'].items()
               if a in {'quality', 'freshness'} and s in {'NEG', 'MIXED'}}
    if not changed:
        return row
    opinions = []
    for opinion in row['opinions']:
        if opinion['aspect'] in changed:
            opinion = {**opinion, 'model_sentiment': opinion['sentiment'],
                       'model_sentiment_score': opinion['sentiment_score'],
                       'sentiment': 'NONE', 'sentiment_score': None,
                       'review_reason': POLICY_ID}
        opinions.append(opinion)
    return {**row, 'model_aspect_sentiments': dict(row['aspect_sentiments']),
            'aspect_sentiments': {**row['aspect_sentiments'], **dict.fromkeys(changed, 'NONE')},
            'opinions': opinions,
            'decision_overrides': [{'aspect': a, 'from': s, 'to': 'NONE', 'reason': POLICY_ID}
                                   for a, s in changed.items()]}
