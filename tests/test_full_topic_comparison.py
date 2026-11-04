import importlib.util
from pathlib import Path

import pytest


@pytest.fixture
def topic_comparison(monkeypatch):
    folder = Path(__file__).parents[1] / '7_report/complaints'
    monkeypatch.syspath_prepend(str(folder))
    spec = importlib.util.spec_from_file_location('full_topic_comparison', folder / 'compare_full_topics.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture_pair():
    old, new = [], []
    old_labels = [{'ingredient': 'NEG'}, {'ingredient': 'NEG', 'taste': 'NEG'}, {'taste': 'NEG'}, {}]
    new_labels = [{'texture': 'NEG'}, {'texture': 'NEG'}, {'taste': 'NEG'}, {'cooking': 'NEG'}]
    for index, voice in enumerate(['v1', 'v1', 'v2', 'v3']):
        text = f'text{index}'
        row = {'unit_id': str(index), 'product_id': 'p', 'review_id': f'r{index}', 'voice': voice,
               'month': '2026-10', 'unit': text, 'analysis_text': text, 'review_text': text,
               'start': 0, 'end': len(text), 'offset_basis': 'analysis_text'}
        before, after = old_labels[index], new_labels[index]
        old.append({**row, 'checkpoint_id': 'old', 'aspect_sentiments': before,
                    'groups': {a: 0 if a=='ingredient' else 2 for a in before},
                    'group_status': {a: 'clustered' for a in before}})
        new.append({**row, 'checkpoint_id': 'new', 'aspect_sentiments': after,
                    'groups': {a: 9 if a=='texture' else -1 for a in after},
                    'group_status': {a: 'clustered' if a=='texture' else 'noise' if a=='taste' else 'insufficient_data' for a in after}})
    def report(checkpoint, buckets):
        result = {'product_id': 'p', 'product_name': 'product', 'reviews': 4, 'voices': 3, 'units': 4,
                  'joint_model': {'checkpoint_id': checkpoint}, 'buckets': {}}
        for aspect, topic, units, voices, status in buckets:
            result['buckets'][aspect+'|NEG'] = {'aspect': aspect, 'label': 'NEG', 'clustering_status': status,
                'groups': [{'topic': topic, 'units': units, 'voices': voices, 'unique_texts': units,
                            'keywords': [], 'representative': [], 'top_texts': []}]}
        return result
    a = report('old', [('ingredient', 0, 2, 1, 'clustered'), ('taste', 2, 2, 2, 'clustered')])
    b = report('new', [('texture', 9, 2, 1, 'clustered'), ('taste', -1, 1, 1, 'no_clusters'),
                       ('cooking', -1, 1, 1, 'insufficient_data')])
    return a, b, old, new


def test_topics_match_by_units_with_cross_aspect_and_noise_preserved(topic_comparison):
    result = topic_comparison.compare_product(*fixture_pair(), ['ingredient', 'taste', 'texture', 'cooking'])
    nodes = {r['node_id']: r for r in result['nodes']}
    texture = next(r for r in nodes.values() if r['side']=='new' and r['aspect']=='texture')
    assert texture['units'] == 2 and texture['purchases'] == 1
    assert texture['peer_other_aspect_negative_units'] == 2
    assert texture['peer_same_aspect_negative_units'] == texture['peer_no_negative_units'] == 0
    assert next(r for r in nodes.values() if r['side']=='new' and r['aspect']=='taste')['group_status']=='noise'
    cooking = next(r for r in nodes.values() if r['aspect']=='cooking')
    assert cooking['group_status']=='insufficient_data' and cooking['peer_no_negative_units']==1
    assert cooking['peer_fully_unassigned_units']==1
    edges = [r for r in result['edges'] if r['old_node']!='NO_NEG' and r['new_node']!='NO_NEG']
    ingredient = next(r for r in edges if r['old_aspect']=='ingredient')
    assert ingredient['shared_units']==2 and ingredient['shared_unit_purchases']==1
    assert ingredient['unit_jaccard']==ingredient['purchase_jaccard']==1
    taste_to_texture = next(r for r in edges if r['old_aspect']=='taste' and r['new_aspect']=='texture')
    assert taste_to_texture['unit_jaccard']==pytest.approx(1/3)
    assert taste_to_texture['purchase_jaccard']==pytest.approx(.5)
    assert sum(r['shared_units'] for r in result['edges'])==5  # Multi-aspect links overlap.
    assert result['metrics']['old_negative_opinion_units']==result['metrics']['new_negative_opinion_units']==4
    assert result['metrics']['old_negative_purchases']==2 and result['metrics']['new_negative_purchases']==3


def test_pair_alignment_and_group_membership_counts_are_checked(topic_comparison):
    a,b,old,new = fixture_pair()
    new[0]['start']=1
    with pytest.raises(ValueError, match='alignment'):
        topic_comparison.compare_product(a,b,old,new,['ingredient','taste','texture','cooking'])
    a,b,old,new = fixture_pair()
    a['buckets']['ingredient|NEG']['groups'][0]['voices']=2
    with pytest.raises(ValueError, match='membership'):
        topic_comparison.compare_product(a,b,old,new,['ingredient','taste','texture','cooking'])


def test_positive_group_validation_does_not_turn_no_neg_into_unassigned(topic_comparison):
    a,b,old,new = fixture_pair()
    old[3].update(aspect_sentiments={'taste':'POS'}, groups={'taste':3}, group_status={'taste':'clustered'})
    a['buckets']['taste|POS']={'aspect':'taste','label':'POS','clustering_status':'clustered',
        'groups':[{'topic':3,'units':1,'voices':1,'unique_texts':1,'keywords':[],'representative':[],'top_texts':[]}]}
    result = topic_comparison.compare_product(a,b,old,new,['ingredient','taste','texture','cooking'])
    cooking = next(r for r in result['nodes'] if r['aspect']=='cooking')
    assert cooking['peer_no_negative_units']==1 and cooking['peer_fully_unassigned_units']==0
    a['buckets']['taste|POS']['groups'][0]['voices']=2
    with pytest.raises(ValueError,match='membership'):
        topic_comparison.compare_product(a,b,old,new,['ingredient','taste','texture','cooking'])
