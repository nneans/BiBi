"""Word-cloud keywords of one product: what customers of THIS product talk about, praise, complain of.

Words: Kiwi nouns and predicates (shown in the polite present, 짜다 -> 짜요), negated predicates as their own word
('안 늘어나다'), minus stopwords and the product's own name words. Counted once per purchase.
  negative  Wilson 95% lower bound of the complaint share >= 0.5 and above the product's base share; by neg purchases
  positive  leaning to praise, and distinctive against the other products' praise (log-odds z > 0); by z
  top       distinctive against all purchases of the other products (log-odds z > 0); by z
Log-odds: Monroe, Colaresi & Quinn 2008 with an informative Dirichlet prior; every other product weighs the same.
Counts are cached per product in keyword_counts.json (rebuilt when units.jsonl or the word rules change); the
background grows as products are analysed, so rerun with --all-analysed.

Reads  6_analysis/results/<model id>/<product_id>/units.jsonl, report.json
Writes 6_analysis/results/<model id>/<product_id>/keywords.json (+ keyword_counts.json)
Usage: python 8_dashboard/build_keywords.py 296889036 [more ids] | --all-analysed
"""
from bibi_reviews.cpu import pin_to_efficiency_cores
pin_to_efficiency_cores()

import argparse  # noqa: E402
import bisect  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import re  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from collections import defaultdict  # noqa: E402

from kiwipiepy import Kiwi  # noqa: E402

from bibi_reviews.paths import ANALYSIS  # noqa: E402
from bibi_reviews.products import catalogue  # noqa: E402

RESULTS = ANALYSIS / 'results'
NOUN, ROOT_TAGS = ('NNG', 'NNP'), ('XR', 'MAG')
# One-letter nouns are mostly noise (것, 거, 개, 맛 ...); these few name a part or a property of the food itself.
KEEP_SHORT = {'살', '뼈', '알', '양', '물', '국', '회', '즙', '겉', '속', '간'}
# Words true of nearly every review: the shop and buying, verdicts the dashboard already measures as satisfaction
# (실망 never says what went wrong), fillers, who ate it. 배송 and food words stay: they point at a fixable thing.
STOP_NOUNS = set("""
비비수산 비비 수산 구매 주문 구입 제품 상품 리뷰 후기 쿠팡 로켓 로켓배송 로켓프레시 프레시 판매 판매자 판매처 업체 사진 별점 평점 이용 상세
만족 추천 재구매 재주문 최고 대박 감사 강추 굿 짱 최애 기대 만족도 구매평 주문서 실망 불만 아쉬움
생각 정도 느낌 부분 이번 다음 처음 요즘 오늘 어제 내일 항상 진짜 정말 완전 그냥 다른 하나 자체 경우 가지 때문 이상 이하 사용
아이 애들 아이들 가족 남편 아내 와이프 신랑 엄마 아빠 아들 딸 부모님 우리 저희 사람 친구 손님 식구 집
이거 이것 그것 저것 여기 거기 무엇 뭔가 누구 날 달 주 년 시간 개월 한번 번 개 봉 팩수
조금 나머지 전체 이유 참고 마음 의사 구매각 조아요 달동안 굿굿
예정 주기 대체 인가족 얼마 특성 식품 필요 신경
""".split())
# Predicates with no description of their own, helpers, and bare verdicts (실망스럽다, 아쉽다).
STOP_PREDICATES = set("""
하다 되다 있다 없다 같다 않다 아니다 이다 오다 가다 보다 먹다 사다 시키다 받다 주다 드리다 알다 모르다 싶다 들다
그러다 이러다 저러다 파다 나다 넣다 쓰다 두다 놓다 만들다 해주다 계속되다 말다 버리다 지나다 생기다 그렇다 이렇다 어떻다 하시다 드시다 사먹다
실망스럽다 아쉽다 만족하다 만족스럽다 주문하다 구매하다 구입하다 슬프다 속상하다 만족허다 만적하다
잇다 어쩌다 거리다 서다 앗다 분하다 못하다 찾다 놀다 원하다 모이다 지내다 넘다 입다 보이다 위하다 팔다
""".split())
# Kiwi misreadings among them: 파다 = 파세요/팔아요, 잇다 = the typo 맛잇어요, 넘다 = 넘나, 입다 = 입니더, 분하다 = 소분하다.
# Spellings of one thing, shown under one word.
SAME = {'에프': '에어프라이어', '에어프라이기': '에어프라이어', '에어프라이': '에어프라이어', '에어후라이어': '에어프라이어',
        '에어후라이기': '에어프라이어', '에어후라이': '에어프라이어', '후라이팬': '프라이팬', '사이즈': '크기',
        '맛잇': '맛있다', '짤다': '짜다', '양이': '양', '비추': '비추천',
        '김말': '김말이', '전하다': '부치다'}  # 김말이 is cut as 김말+이; 전하다 = 전(을) 하다, making 전
# A bare stem with no ending is a shorthand: 비추!! = 비추천; 굳! (good) is dropped.
SHORTHAND = {'비추': '비추천', '굳': None}
# Display forms Kiwi does not conjugate the way customers write them (쎄다 -> 쎄어요; 차다 = 속이 꽉 차요, not cold).
DISPLAY = {'쎄다': '쎄요', '느끼다': '느껴져요', '차다': '꽉 차요', '비다': '비어 있어요'}
TIME_SUFFIXES = ('동안', '때')  # cut from a noun: 방학동안 -> 방학
NEGATORS = ('안', '못')
NEGATED = '안 '  # 못 is shown as 안 too: for a food property both mean "does not"
EXAMPLES, EXAMPLE_POOL, EXAMPLE_LEN = 5, 8, (8, 45)  # shown per side, candidates kept, preferred length
# Key of the keyword_counts.json cache; bump the trailing number when the word rules change in code.
RULES = hashlib.sha1(repr((sorted(KEEP_SHORT), sorted(STOP_NOUNS), sorted(STOP_PREDICATES), sorted(SAME.items()),
                           sorted(SHORTHAND.items(), key=str), TIME_SUFFIXES, NEGATORS, NEGATED, EXAMPLE_POOL,
                           EXAMPLE_LEN, 7)).encode()).hexdigest()[:12]

ALPHA0 = 1000.0       # prior strength, in word-purchase incidences
MIN_PURCHASES = 5     # a listed word was said in at least this many purchases of the list's base ...
MIN_SHARE = 0.002     # ... and in at least 0.2% of them
Z95 = 1.96            # Wilson bounds at 95%
# A complaint word is (by its Wilson lower bound) said in complaint more often than in praise: 'above the base' alone
# lets in mostly-praised words of big products (에어프라이어: 22% complaints against a 16% base).
NEG_SHARE_MIN = 0.5
POS_SHARE_SLACK = 0.02  # a praise word's praise share may sit at most this far below the product's base praise share
TOP_N, SIDE_N = 60, 40


def contiguous(a, b):
    return a.start + a.len == b.start


def negation_after(tokens, j):
    """Index just past a negation following a predicate stem that ends before tokens[j], else None:
    늘어나[지 않]아요, 늘어나[지 못해]요, 늘어나[는 치즈는 아니]에요, 늘어나[는 것 같지 않]아요, 늘어[남이 없]네요."""
    n = len(tokens)
    if j >= n:
        return None
    t = tokens[j]
    if t.tag == 'EC' and t.form == '지':
        m = j + 1
        while m < n and tokens[m].tag in ('JX', 'JKO'):       # 늘어나지는 / 늘어나진 / 늘어나질 않아요
            m += 1
        if m < n and tokens[m].tag == 'VX' and tokens[m].form in ('않', '못하'):
            return m + 1
        if m + 1 < n and tokens[m].form == '못' and tokens[m + 1].form == '하':   # 늘어나지 못해요
            return m + 2
        return None
    if t.tag not in ('ETM', 'ETN'):
        return None
    m = j + 1
    if t.tag == 'ETM':                                         # one noun after the modifier: 치즈, 느낌, 맛, 것
        if m >= n or tokens[m].tag not in ('NNG', 'NNB', 'NNP') or tokens[m].form == '뿐':   # 맛있을 뿐만 아니라
            return None
        m += 1
    while m < n and tokens[m].tag.startswith('J'):
        m += 1
    if m < n and ((tokens[m].tag == 'VCN' and tokens[m].form == '아니') or
                  (tokens[m].tag == 'VA' and tokens[m].form == '없')):
        return m + 1
    if t.tag == 'ETM' and m < n and tokens[m].tag == 'VA' and tokens[m].form == '같':   # ~는 것 같지 않다
        return negation_after(tokens, m + 1)
    return None


def words(tokens):
    """Kiwi tokens of one unit -> (word, start, end, stem) per content word, in order. [start, end) is the word's
    span in the text, negation included; stem: a predicate's tagged stem pieces for label(), None for a noun."""
    out, i, n = [], 0, len(tokens)
    while i < n:
        t = tokens[i]
        word, stem, j = None, None, i + 1
        if t.tag in NOUN:
            while j < n and tokens[j].tag in NOUN and contiguous(tokens[j - 1], tokens[j]):
                j += 1
            run, nxt = ''.join(x.form for x in tokens[i:j]), tokens[j] if j < n else None
            if nxt is not None and contiguous(tokens[j - 1], nxt) and nxt.tag.startswith('XSA'):
                word, stem, j = run + nxt.form + '다', ((run, 'NNG'), (nxt.form, nxt.tag)), j + 1  # 깔끔하다, 고급스럽다
            elif run == '맛' and nxt is not None and contiguous(tokens[j - 1], nxt) and nxt.form in ('있', '없', '잇'):
                form = '있' if nxt.form == '잇' else nxt.form
                word, stem, j = '맛' + form + '다', (('맛' + form, 'VA'),), j + 1   # 맛있다, 맛없다 (맛잇어요)
            else:
                for suffix in TIME_SUFFIXES:                  # 방학동안 -> 방학
                    if run.endswith(suffix) and len(run) - len(suffix) >= 2:
                        run = run[:-len(suffix)]
                        break
                word = run
        elif t.tag in ROOT_TAGS and j < n and tokens[j].tag.startswith('XSA') and contiguous(t, tokens[j]):
            word, stem, j = t.form + tokens[j].form + '다', ((t.form, t.tag), (tokens[j].form, tokens[j].tag)), j + 1
        elif t.tag == 'XR':
            word = t.form                                     # 눅눅하다, 바삭바삭하다 above; a bare root here
        elif t.tag.startswith(('VA', 'VV')):
            nxt = tokens[j] if j < n else None
            if t.form in SHORTHAND and not (nxt is not None and contiguous(t, nxt) and nxt.tag.startswith('E')):
                word = SHORTHAND[t.form]                      # 비추!! -> 비추천; 굳! -> dropped
                if word is None:
                    i += 1
                    continue
            else:
                word, stem = t.form + '다', ((t.form, t.tag),)  # 비리다, 짜다, 녹다
        if word is None:
            i += 1
            continue
        start, end = t.start, max(x.start + x.len for x in tokens[i:j])
        if word.endswith('다'):
            before = tokens[i - 1] if i > 0 else None
            k = negation_after(tokens, j)
            if k is not None:                                  # 늘어나지 않아요 -> 안 늘어나다
                word, end = NEGATED + word, max(x.start + x.len for x in tokens[i:k])
            elif before is not None and before.tag == 'MAG' and before.form in NEGATORS:   # 안 늘어나요
                word, start = NEGATED + word, before.start
        out.append((word, start, end, stem))
        i = j
    return out


def lemma(word):
    return word[len(NEGATED):] if word.startswith(NEGATED) else word


def keep(word, name_words):
    word = lemma(word)
    if word in name_words:
        return False
    if word.endswith('다'):
        return word not in STOP_PREDICATES
    return (len(word) > 1 or word in KEEP_SHORT) and word not in STOP_NOUNS and not name_variant(word, name_words)


def name_variant(word, name_words):
    """A noun that only names the product another way: a piece of a name word (버팔로 of 버팔로윙), two pieces glued
    (사세+윙), or a long name word + 맛 (치즈스틱맛; 치즈맛 stays: how the cheese tastes is a point)."""
    def piece(x, least):
        return len(x) >= least and any(x in n for n in name_words)
    if word.endswith('맛') and len(word) >= 4 and word[:-1] in name_words:
        return True
    return piece(word, 2) or any(piece(word[:k], 2) and piece(word[k:], 1) for k in range(2, len(word)))


def same(word):
    """One spelling per thing (에프 -> 에어프라이어), keeping a negation prefix."""
    base = lemma(word)
    return word[:len(word) - len(base)] + SAME[base] if base in SAME else word


def name_words(kiwi, *names):
    """Every word of the product's names, each part of a glued noun, and each Hangul run as written (사세 of
    사세 버팔로윙, which Kiwi reads as a verb)."""
    found = set()
    for name in names:
        toks = kiwi.tokenize(name or '')
        found |= {w for w, *_ in words(toks)} | {t.form for t in toks if t.tag in NOUN}
        found |= {run for run in re.findall('[가-힣]+', name or '') if len(run) >= 2}
    return found


def analysed():
    """product_id -> folder of its newest report.json that has units.jsonl."""
    found = {}
    for report in sorted(RESULTS.glob('*/*/report.json'), key=lambda p: p.stat().st_mtime):
        if (report.parent / 'units.jsonl').exists():
            found[report.parent.name] = report.parent
    return found


def unit_side(u):
    labels = (u.get('aspect_sentiments') or {}).values()
    return 'neg' if 'NEG' in labels else 'pos' if 'POS' in labels else None


def example_key(text):
    """Readable length first, then a fixed pseudo-random order, so reruns pick the same sentences."""
    lo, hi = EXAMPLE_LEN
    n = len(text.strip())
    return (0 if lo <= n <= hi else 1, hashlib.sha1(text.encode('utf-8')).hexdigest()[:12])


def offer(pool, key, cand):
    """Keep the EXAMPLE_POOL best (by key) distinct texts of one word and side, sorted."""
    if len(pool) >= EXAMPLE_POOL and key >= pool[-1][0]:
        return
    if any(c[1][0] == cand[0] for c in pool):
        return
    bisect.insort(pool, (key, cand))
    del pool[EXAMPLE_POOL:]


def count(kiwi, folder, names):
    """Stream units.jsonl -> purchases per word, overall / in POS units / in NEG units, plus example candidates."""
    seen = {'all': defaultdict(set), 'pos': defaultdict(set), 'neg': defaultdict(set)}
    pools = {'pos': defaultdict(list), 'neg': defaultdict(list)}
    stems = defaultdict(lambda: defaultdict(int))  # word -> {stem: units}, for its display form
    cache = {}  # unit text -> ({word: (start, end)}, example key); short units repeat a lot ('맛있어요')
    with (folder / 'units.jsonl').open(encoding='utf-8') as f:
        for line in f:
            # the scores are most of each line and not needed: cut them off before parsing
            cut = line.find(', "aspect_scores"')
            u = json.loads(line[:cut] + '}' if cut > 0 else line)
            text = u['unit']
            if text not in cache:
                found = {}
                for w, s, e, stem in words(kiwi.tokenize(text)):
                    if keep(w, names):
                        found.setdefault(same(w), (s, e))      # first occurrence gives the highlight span
                        if stem and same(w) == w:              # a respelling (짤다 -> 짜다) keeps the target's stem
                            stems[lemma(w)][stem] += 1
                cache[text] = (found, example_key(text))
            found, key = cache[text]
            v, side = u['voice'], unit_side(u)
            for w, (s, e) in found.items():
                seen['all'][w].add(v)
                if side:
                    seen[side][w].add(v)
                    offer(pools[side][w], key, (text, s, e, v))
    voices = {k: set().union(*s.values()) if s else set() for k, s in seen.items()}
    listable = {w for w, v in seen['all'].items() if len(v) >= MIN_PURCHASES}
    return {'rules': RULES, 'units_mtime': (folder / 'units.jsonl').stat().st_mtime,
            'purchases': {k: len(v) for k, v in voices.items()},  # purchases with at least one kept word
            'words': {k: {w: len(v) for w, v in s.items()} for k, s in seen.items()},
            'examples': {side: {w: [list(c) for _, c in pool] for w, pool in p.items() if w in listable}
                         for side, p in pools.items()},
            'stems': {w: [list(x) for x in max(c, key=c.get)] for w, c in stems.items()
                      if w in listable or NEGATED + w in listable}}


def counts_of(kiwi, pid, folder, report):
    path = folder / 'keyword_counts.json'
    if path.exists():
        cached = json.loads(path.read_text(encoding='utf-8'))
        if cached.get('rules') == RULES and cached.get('units_mtime') == (folder / 'units.jsonl').stat().st_mtime:
            return cached
    start = time.time()
    names = name_words(kiwi, report.get('product_name'), catalogue().get(pid, {}).get('name'))
    c = count(kiwi, folder, names)
    c['name_words'] = sorted(names)
    path.write_text(json.dumps(c, ensure_ascii=False), encoding='utf-8')
    print(f'  {pid}: counted {len(c["words"]["all"])} words in {time.time() - start:.0f}s', flush=True)
    return c


def log_odds(target, others):
    """Monroe et al. (2008) log-odds z of each word of `target` against the equal-weight mean of `others`."""
    def rates(c):
        n = sum(c.values()) or 1
        return {w: y / n for w, y in c.items()}
    other_rates = [rates(o) for o in others]
    n_i = sum(target.values())
    n_j = sum(sum(o.values()) for o in others)
    k = len(others) + 1
    target_rate = rates(target)
    z = {}
    for w in target:
        bg = sum(r.get(w, 0.0) for r in other_rates) / len(others)
        alpha = ALPHA0 * (target_rate[w] + bg * len(others)) / k
        y_i, y_j = target[w], bg * n_j
        d = (math.log((y_i + alpha) / (n_i + ALPHA0 - y_i - alpha))
             - math.log((y_j + alpha) / (n_j + ALPHA0 - y_j - alpha)))
        z[w] = d / math.sqrt(1 / (y_i + alpha) + 1 / (y_j + alpha))
    return z


def wilson_lower(k, n, z=Z95):
    if n == 0:
        return 0.0
    p = k / n
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)


def support(side, mine):
    return max(MIN_PURCHASES, MIN_SHARE * mine['purchases'][side])


def base_neg_share(mine):
    p, n = mine['purchases']['pos'], mine['purchases']['neg']
    return n / (p + n) if p + n else 0.0


def ranked_negative(mine):
    """Complaint words: Wilson lower bound of the complaint share >= NEG_SHARE_MIN and > the base, by neg."""
    pos, neg, base, floor = mine['words']['pos'], mine['words']['neg'], base_neg_share(mine), support('neg', mine)
    picked = []
    for w, k in neg.items():
        n = k + pos.get(w, 0)
        low = wilson_lower(k, n)
        if k >= floor and low >= NEG_SHARE_MIN and low > base:
            picked.append((k, w, round(low, 3)))
    picked.sort(key=lambda p: (-p[0], p[1]))
    return [w for _, w, _ in picked], {w: s for _, w, s in picked}


def leans_positive(w, mine):
    """Praise share not below the base praise share (by more than POS_SHARE_SLACK) and complaint share not
    significantly above the base complaint share."""
    k, n = mine['words']['neg'].get(w, 0), mine['words']['neg'].get(w, 0) + mine['words']['pos'].get(w, 0)
    base = base_neg_share(mine)
    return n > 0 and (n - k) / n >= 1 - base - POS_SHARE_SLACK and wilson_lower(k, n) <= base


def ranked(side, mine, others):
    """Words of the top / positive list, highest z first; plain frequency without other analysed products."""
    floor = support(side, mine)
    target = {w: y for w, y in mine['words'][side].items()
              if y >= floor and (side == 'all' or leans_positive(w, mine))}
    backgrounds = [o['words'][side] for o in others if o['words'][side]]
    if backgrounds:
        z = log_odds(mine['words'][side], backgrounds)  # on the full counts: the totals n are all words
        picked = [(round(z[w], 2), w) for w in target if z[w] > 0]
    else:
        picked = [(y, w) for w, y in target.items()]
    return [w for _, w in sorted(picked, key=lambda p: (-p[0], p[1]))], {w: s for s, w in picked}


def examples(mine, w):
    """Up to EXAMPLES candidates per side, from different purchases."""
    out = {}
    for side in ('neg', 'pos'):
        chosen, voices = [], set()
        for text, s, e, v in mine.get('examples', {}).get(side, {}).get(w, []):
            if v not in voices:
                chosen.append({'text': text, 'start': s, 'end': e})
                voices.add(v)
            if len(chosen) == EXAMPLES:
                break
        out[side] = chosen
    return out


def label(kiwi, word, stems):
    """A predicate in the polite present, conjugated by Kiwi from its stem as tagged in the reviews, so irregulars
    come out right (맵다 -> 매워요); a noun as it is."""
    base = lemma(word)
    stem = stems.get(base)
    if base in DISPLAY:
        return word[:len(word) - len(base)] + DISPLAY[base]
    if not base.endswith('다') or not stem:
        return word
    try:
        form = kiwi.join([tuple(x) for x in stem] + [('어요', 'EF')]).replace(' ', '')
    except Exception:  # an odd tag Kiwi cannot join: show the dictionary form
        return word
    return word[:len(word) - len(base)] + form


def build(pid, counts, reports, kiwi):
    mine, others = counts[pid], [c for p, c in counts.items() if p != pid]
    a, p, n = (mine['words'][k] for k in ('all', 'pos', 'neg'))
    stems = mine.get('stems', {})

    def records(order_score, limit):
        order, score = order_score
        return [{'word': w, 'label': label(kiwi, w, stems), 'purchases': a.get(w, 0), 'pos': p.get(w, 0),
                 'neg': n.get(w, 0), 'score': score[w], 'examples': examples(mine, w)} for w in order[:limit]]
    return {
        'product_id': pid, 'product_name': reports[pid].get('product_name'),
        'method': 'log-odds-dirichlet' if others else 'frequency',
        'background_products': sorted(p_ for p_ in counts if p_ != pid),
        'purchases': reports[pid].get('voices'),
        'purchases_with_words': mine['purchases']['all'],
        'pos_purchases': mine['purchases']['pos'], 'neg_purchases': mine['purchases']['neg'],
        'excluded_name_words': mine.get('name_words', []),
        'top': records(ranked('all', mine, others), TOP_N),
        'positive': records(ranked('pos', mine, others), SIDE_N),
        'negative': records(ranked_negative(mine), SIDE_N),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('product_ids', nargs='*')
    ap.add_argument('--all-analysed', action='store_true', help='every product with report.json and units.jsonl')
    args = ap.parse_args()
    done = analysed()
    wanted = sorted(done) if args.all_analysed else args.product_ids
    if not wanted:
        ap.error('give product ids or --all-analysed')
    missing = [p for p in wanted if p not in done]
    for p in missing:
        print(f'skip {p}: no analysis yet (run 6_analysis/analyze_product.py {p} first)', file=sys.stderr)
    wanted = [p for p in wanted if p in done]
    kiwi = Kiwi()
    # every analysed product is counted: it is the background `wanted` is ranked against
    reports = {p: json.loads((f / 'report.json').read_text(encoding='utf-8')) for p, f in done.items()}
    counts = {p: counts_of(kiwi, p, f, reports[p]) for p, f in done.items()}
    for pid in wanted:
        out = done[pid] / 'keywords.json'
        tmp = out.with_suffix('.tmp')
        tmp.write_text(json.dumps(build(pid, counts, reports, kiwi), ensure_ascii=False, indent=1), encoding='utf-8')
        tmp.replace(out)
        print(f'{pid}: {out}')
    return 1 if missing and not wanted else 0


if __name__ == '__main__':
    sys.exit(main())
