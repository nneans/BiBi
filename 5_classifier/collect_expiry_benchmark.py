from collections import Counter, defaultdict
import argparse
import hashlib
import json
from pathlib import Path
import random
import re

parser=argparse.ArgumentParser(description='Reproduce frozen expiry sampling; round2 excludes round1 and all inspected overrides')
parser.add_argument('--round',type=int,choices=[1,2],default=1)
round_id=parser.parse_args().round
root=Path(__file__).resolve().parents[1];out=root/('5_classifier/evaluation/2026-11-05-factual-expiry'+('-v2' if round_id==2 else ''))
out.mkdir(parents=True,exist_ok=True)
assert not (out/'protocol.json').exists(),'Do not overwrite a frozen benchmark'
norm=lambda x:re.sub(r'\s+',' ',x).strip()
training=[json.loads(line) for name in ['gold-units.jsonl','gold-units-expanded-20261104.jsonl']
          for line in (root/'5_classifier/data'/name).read_text(encoding='utf-8').splitlines() if line.strip()]
train_text={norm(r['unit']) for r in training};train_purchases={r.get('purchase_id') for r in training}
excluded_text=set();excluded_purchases=set()
if round_id==2:
    old=root/'5_classifier/evaluation/2026-11-05-factual-expiry'
    prior=[json.loads(line) for name in ['dev.jsonl','test.jsonl'] for line in (old/name).read_text(encoding='utf-8').splitlines()]
    prior += [json.loads(line) for line in (root/'7_report/complaints/results/2026-11-05-factual-expiry/overrides.jsonl').read_text(encoding='utf-8').splitlines()]
    excluded_text={norm(r['unit']) for r in prior};excluded_purchases={r.get('purchase_id') or r.get('voice') for r in prior}
seen_context=[json.loads(s) for s in (root/'7_report/complaints/results/2026-11-05-topic-comparison/candidate-contexts.jsonl').read_text(encoding='utf-8').splitlines()]
seen_ids={r['unit_id'] for r in seen_context}
expiry=re.compile(r'유통\s*기한|소비\s*기한')
date=re.compile(r'\d\s*[년월일./-]|\d{6,8}|이번\s*달|다음\s*달|내년|올해|이달')
complaint=re.compile(r'짧|촉박|임박|지났|지나[서버]|경과|얼마.{0,4}안.{0,3}남|아쉽|불만|실망|찝찝|찜찜|신경.{0,3}쓰|빨리.{0,3}먹')
positive=re.compile(r'넉넉|널널|길[고어다]|좋|만족|여유')
needles=[w.encode() for w in ['유통','소비기한','소비 기한']]
groups=defaultdict(list);prediction={};source_hashes={}
for path in sorted((root/'6_analysis/results/7110934fbf36').glob('*/units.jsonl')):
    count=0
    with path.open('rb') as stream:
        for line in stream:
            if not any(w in line for w in needles):continue
            r=json.loads(line)
            if not (expiry.search(r['unit']) or (date.search(r['unit']) and expiry.search(r['analysis_text']))):continue
            if r['voice'] in train_purchases or norm(r['unit']) in train_text:continue
            if r['voice'] in excluded_purchases or norm(r['unit']) in excluded_text:continue
            unit=r['unit'];stratum='complaint_cue' if complaint.search(unit) else 'date_candidate' if date.search(unit) and not positive.search(unit) else 'other_expiry'
            item={'product_id':r['product_id'],'review_id':r['review_id'],'purchase_id':r['voice'],'unit_id':r['unit_id'],
                  'unit':unit,'review':r['review_text'],'analysis_text':r['analysis_text'],'start':r['start'],'end':r['end'],
                  'stratum':stratum,'seen_in_prior_qualitative_review':r['unit_id'] in seen_ids}
            groups[norm(unit)].append(item)
            prediction[r['unit_id']]={k:r[k] for k in ['aspect_sentiments','aspects','opinions','aspect_scores','aspect_sentiment_scores','unit_status','checkpoint_id','prediction_status','model_status','schema_id','unsupported_aspects']}
            count+=1
    if count:source_hashes[str(path.relative_to(root))]=count
pool=defaultdict(list)
for text,items in groups.items():
    items.sort(key=lambda x:hashlib.sha256(x['unit_id'].encode()).hexdigest())
    selected=next((r for r in items if r['seen_in_prior_qualitative_review']),items[0])
    pool[selected['stratum']].append(selected)
rng=random.Random(20261104+round_id)
dev=[];test=[];used_purchases=set();used_text=set()
for stratum in (['complaint_cue','date_candidate','other_expiry'] if round_id==1 else []):
    candidates=sorted(pool[stratum],key=lambda r:r['unit_id']);rng.shuffle(candidates)
    candidates.sort(key=lambda r:not r['seen_in_prior_qualitative_review'])
    chosen=[]
    for r in candidates:
        if r['purchase_id'] in used_purchases:continue
        chosen.append(r);used_purchases.add(r['purchase_id']);used_text.add(norm(r['unit']))
        if len(chosen)==10:break
    assert len(chosen)==10,(stratum,len(chosen))
    dev+=chosen
for stratum in ['complaint_cue','date_candidate','other_expiry']:
    candidates=sorted(pool[stratum],key=lambda r:r['unit_id']);rng.shuffle(candidates)
    chosen=[]
    for r in candidates:
        if r['purchase_id'] in used_purchases or norm(r['unit']) in used_text or r['seen_in_prior_qualitative_review']:continue
        chosen.append(r);used_purchases.add(r['purchase_id']);used_text.add(norm(r['unit']))
        if len(chosen)==50:break
    assert len(chosen)==50,(stratum,len(chosen))
    test+=chosen
for split,items in [('dev',dev),('test',test)]:
    for i,r in enumerate(items,1):r['id']=f'{split[0]}{i:03}'
    (out/f'{split}.jsonl').write_bytes((''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in items)).encode())
    blind=[{k:r[k] for k in ['id','unit','review']} for r in items]
    (out/f'{split}-annotation.jsonl').write_bytes((''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in blind)).encode())
    before=[{'id':r['id'],'unit':r['unit'],'review':r['review'],**prediction[r['unit_id']]} for r in items]
    (out/f'{split}-predictions-before.jsonl').write_bytes((''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in before)).encode())
assert not {r['purchase_id'] for r in dev}&{r['purchase_id'] for r in test}
assert not {norm(r['unit']) for r in dev}&{norm(r['unit']) for r in test}
protocol={'seed':20261104+round_id,'round':round_id,'source_checkpoint':'7110934fbf36d081335781b26025ab0d1d8498ec51c677aa8568700aac3fbd85',
          'development_units':len(dev),'test_units':150,'strata':{'complaint_cue':50,'date_candidate':50,'other_expiry':50},
          'sampling':'One representative per exact normalized unit; dev/test purchase families disjoint; training purchase/text overlap excluded; prior inspected examples excluded from test',
          'purpose':'Targeted stratified expiry-unit negative detection; not a prevalence sample of the full review corpus',
          'label_method':'AI draft plus independent AI review, blind to predictions and decision rule; uncertain cases retained and excluded transparently from scored subset',
          'human_verified':False,'source_candidate_unique_texts':len(groups),'candidate_strata':dict(Counter(r['stratum'] for a in pool.values() for r in a)),
          'additional_exclusions':{'prior_unique_unit_texts':len(excluded_text),'prior_purchase_families':len(excluded_purchases)},
          'sampling_script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
          'exclusion_source_sha256':{str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in
              ([old/'dev.jsonl',old/'test.jsonl',root/'7_report/complaints/results/2026-11-05-factual-expiry/overrides.jsonl'] if round_id==2 else [])},
          'frozen_files_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in out.glob('*.jsonl')}}
(out/'protocol.json').write_bytes((json.dumps(protocol,ensure_ascii=False,indent=2)+'\n').encode())
print(json.dumps({k:protocol[k] for k in ['source_candidate_unique_texts','candidate_strata','development_units','test_units']},ensure_ascii=False))
