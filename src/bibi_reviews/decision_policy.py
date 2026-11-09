"""Versioned expiry correction; v1 remains byte-identical for historical replay."""
import hashlib
from pathlib import Path
import re

from bibi_reviews import decision_policy_v1 as v1

POLICY_ID = 'factual-expiry-v2'
# shortcut: retain broad pressure/contrast cues anywhere in the review; wider coverage needs fresh held-out validation.
PRESSURE = re.compile(r'의무|열심|먹어야|서둘|빨랑|지만')


def policy_metadata():
    return {'id': POLICY_ID, 'source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'base_source_sha256': v1.policy_metadata()['source_sha256']}


def validate_policy(policy):
    if policy == policy_metadata():
        return correct_factual_expiry
    if policy == v1.policy_metadata():
        return v1.correct_factual_expiry
    raise ValueError('Unsupported decision policy or policy source fingerprint mismatch')


def correct_factual_expiry(row):
    context = row.get('analysis_text') or row.get('review_text') or row.get('review') or row['unit']
    if PRESSURE.search(context):
        return row
    after = v1.correct_factual_expiry(row)
    if after is row:
        return row
    return {**after,
            'opinions': [{**p, 'review_reason': POLICY_ID} if p.get('review_reason') == v1.POLICY_ID
                         else p for p in after['opinions']],
            'decision_overrides': [{**o, 'reason': POLICY_ID} for o in after['decision_overrides']]}
