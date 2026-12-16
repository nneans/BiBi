"""Reviewed keyword families shared by the historical index and new-review ingestion."""

from dataclasses import dataclass
import hashlib
import re
import unicodedata


START = r'(?<![가-힣A-Za-z0-9])'
END = r'(?![가-힣A-Za-z0-9])'
PARTICLE = r'(?:으로부터|에서부터|으로는|이라고|이라는|이라도|입니다|이에요|예요|으로|에서|까지|부터|보다|이면|이라|이랑|랑|하고|만큼|처럼|까지도|에는|에도|으로도|에게|께서|은|는|을|를|이|가|의|와|과|도|만|에|며)?'
EVAL_GOOD = r'(?:넉넉|충분|정확|알맞|적당|맞았|맞아|좋|푸짐)'
EVAL_BAD = r'(?:부족|모자|적(?:다|고|음|었|네|어|은|을|습니다)|작(?:다|고|음|았|네|아|은|을|습니다)|덜|미달|모자|빠져|빠졌|덜 왔|틀리|다르|아쉽|줄었|부정확)'
QUANTITY = {
    'size': {
        'n': [r'(?:크기|사이즈|두께|크기가|사이즈가|두께가).{0,14}(?:작[아은았다게고네음]|얇[아은았고다네음]|크[다게고]|너무\s*커|들쭉날쭉|제각각|다르|달라|작습니다)',
              r'(?:너무|생각보다|사진보다|기대보다|표시보다|지난번보다|주문한\s*것보다)\s*(?:작[아은았다게고네음]|얇[아은았고다네음]|커[서요서]?|큰\s*편|작습니다)',
              r'(?:알|씨알|조각|한\s*입)\s*(?:이|은|도|가|이)가?\s*(?:작[아은았]|너무\s*작|너무\s*커|너무\s*얇)'],
        'p': [r'(?:크기|사이즈|두께|씨알).{0,13}(?:적당|알맞|균일|고르|고루|딱\s*맞|마음에\s*들|실하|좋[아았네요])',
              r'(?:알|씨알|알맹이)(?:이|가)\s*(?:굵[고다은음]|굵네요|굵어요|큼직|실하)']},
    'weight': {
        'n': [r'(?:중량|무게|정량|저울).{0,26}'+EVAL_BAD, EVAL_BAD+r'.{0,13}(?:중량|무게)',
              r'(?:kg|킬로|키로|그램|[0-9]g)(?:보다|도)?\s*(?:덜|안\s*되|안\s*나|모자|부족|미달|적[게었으다])',
              r'(?:중량|무게|저울|재(?:어|보니)|쟀더니).{0,18}[0-9]+(?:\.[0-9]+)?\s*(?:g|그램|kg|킬로|키로).{0,5}(?:뿐|밖[에은]|미달)'],
        'p': [r'(?:중량|무게|정량).{0,15}'+EVAL_GOOD, r'(?:중량|무게|정량)(?:대로|만큼)\s*(?:왔|들어)']},
    'count': {
        'n': [r'(?:개수|갯수|수량|마릿수|마리\s*수).{0,18}'+EVAL_BAD,
              r'(?:[0-9]+|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)\s*(?:마리|미|개입|개|팩)(?:나|가|는|씩|만)?\s*(?:가\s*)?(?:빠졌|빠져|없었|없어|부족|모자|덜\s*(?:들|왔))',
              r'[0-9]+\s*(?:~|[-–])\s*[0-9]+\s*(?:마리|미|개입)(?=\s|를|로|만|가|인).{0,75}(?:적[다었으어]|부족|모자)'],
        'p': [r'(?:개수|갯수|수량|마릿수|마리\s*수).{0,15}'+EVAL_GOOD,
              r'(?:수량|개수|갯수)(?:대로|만큼)\s*(?:왔|들어)']},
}
QUANTITY_RE = {side: {code: re.compile('|'.join(f'(?:{pattern})' for pattern in value[side]), re.I)
                      for code, value in QUANTITY.items()} for side in ('p', 'n')}


def quantity_subreasons(text, sentiment):
    """Return only size, weight, or count supported by an existing quantity unit."""
    side = {'pos': 'p', 'neg': 'n', 'p': 'p', 'n': 'n'}.get(str(sentiment).lower())
    if not isinstance(text, str) or side is None:
        return ()
    text = unicodedata.normalize('NFC', text)
    return tuple(code for code, pattern in QUANTITY_RE[side].items() if pattern.search(text))


def lexical_quantity(words, subtype, side):
    # Named attributes also occur inside compounds and in reviews written without spaces.
    indirect = '|'.join(QUANTITY[subtype][side])
    return words+'|'+START+'(?:'+indirect+')'


# Each tuple records same-sense lexical forms and only the repeated review-level forms removed from singletons.
FAMILIES = {
    'taste-good': ('맛있다·맛나다', {'p': ('맛있다 맛나다', r'맛\s*있(?!지\s*않)|맛\s*나(?:다|요|고|네요|게)|맛\s*났')}),
    'delivery-speed': ('빠른 배송', {'p': ('빠르다', r'(?:배송|배달|도착|발송).{0,12}(?:빠르|빠른|빨라|빨랐|빠릅|빨리)|(?:빠른|빠르게|빨리)\s*(?:배송|배달|도착|발송|왔)')}),
    'freshness': ('신선하다·싱싱하다', {'p': ('신선 신선하다 싱싱', r'(?:신선|싱싱)'+PARTICLE+r'|(?:신선|싱싱)\s*(?:하(?:다|고|네요|게|지만)|한|해(?:요|서|도)?|했(?:어요|네요|고|다)?|함|합니다)')}),
    'affordable': ('저렴하다·가격이 싸다', {'p': ('저렴 저렴하다 싸다 착하다', r'저렴'+PARTICLE+r'|저렴\s*(?:하[다고네요게]|한|해[요서도]?|했[어네고다]?|함|합니다)|(?:가격|값).{0,13}(?:싸[다요서도]|쌌|싸게|착하|착해|착한)|(?:싸게|싸서|싸고)\s*(?:구매|샀|사[서고])')}),
    'convenience': ('간편하다·편리하다', {'p': ('편하다 간편하다 간편 편리', r'(?:간편|편리)'+PARTICLE+r'|(?:간편|편리|편)\s*(?:하[다고네요게]|한|해[요서도]?|했[어네고다]?|함|합니다)')}),
    'size': ('크기·사이즈', {side: ('크기 사이즈 두께 얇다 잘다', lexical_quantity(
        r'(?:크기|사이즈)', 'size', side)) for side in ('p', 'n')}),
    'weight': ('중량·무게', {side: ('중량 무게', lexical_quantity(
        r'(?:중량|무게)', 'weight', side)) for side in ('p', 'n')}),
    'count': ('수량·개수·마릿수', {side: ('수량 개수 갯수 마릿수', lexical_quantity(
        r'(?:(?<!강)수량|(?:개수|갯수)(?!대)|마리\s*수(?!산)|마릿수)', 'count', side)) for side in ('p', 'n')}),
    'fishy-smell': ('비린내·비리다', {'n': ('비린내 비리다', r'비린\s*(?:내|냄새)'+PARTICLE+r'(?![가-힣A-Za-z0-9]|\s*(?:안\s*나|없|나지\s*않))|비리(?:다|고|며|더|네요|지만|다고|면|니까)|비려(?:요|서|서요|도|서인지)?|비렸(?:어요|다|고|네요)')}),
    'near-expiry': ('유통기한 임박·짧음', {'n': ('기한 유통 임박 짧다', r'(?:유통\s*기한|소비\s*기한|유효\s*기간|유통\s*기간|기한).{0,18}(?:임박|짧|촉박|얼마\s*안\s*남|며칠\s*안\s*남|지난|지났|넘[었은]|만료)')}),
    'packaging': ('포장·포장지', {'p': ('포장 포장지', r'포장(?:지|재)?'+PARTICLE+r'|포장\s*(?:하[다고네요게]|한|해[요서도]?|했[어네고다]?|함|돼[요서도]?|됐[어네고다]?)'),
                                 'n': ('포장 포장지', r'포장(?:지|재)?'+PARTICLE+r'|포장\s*(?:하[다고네요게]|한|해[요서도]?|했[어네고다]?|함|돼[요서도]?|됐[어네고다]?)')}),
}
STOP = frozenset('의사 여기저기 에프 확인 느낌 후기 처리 신경 상세 문의 차이 다르다 보통 이상 입맛 예전'.split())
IRREGULAR = {
    '맛없다': r'맛\s*없(?:다|어(?:요|서|도)?|었(?:어요|다|는데)?|는|고|네요|음|으|습니다|긴|게|을)',
    '짜다': r'(?:너무|좀|약간|조금|엄청|꽤|많이)\s*짜(?:다|요|서|고)|짜(?:다|요|서|고|네요)|짰(?:다|어요|고|네요)|짭(?:니다|짤하[다고]|짤해[요]?)',
    '질기다': r'질기(?:다|고|네요|지만|게|면)|질겨(?:요|서|도)?|질겼(?:어요|다|고|네요)',
    '적다': r'(?:양|양이|양은|양도|내용물).{0,10}(?:적다|적어(?:요|서|도)?|적었(?:어요|다|는데)?|적은|적게|적네요|적습니다)|(?:너무|좀|생각보다)\s*(?:적다|적어(?:요|서|도)?|적었(?:어요|다|는데)?|적은|적게|적네요|적습니다)',
    '퍽퍽하다': r'퍽퍽\s*(?:하(?:다|고|게|네요|니|지만)|해(?:요|서|도)?|했(?:어요|다|고|네요)|한|함)',
    '재료': r'재료'+PARTICLE,
    '간식': r'간식'+PARTICLE,
    '비싸다': r'비싸(?:다|요|서|고|네요|지만)|비쌌(?:다|어요|고|네요)|비싼'+PARTICLE,
}
IRREGULAR_HINTS = {'맛없다': ('맛',), '짜다': ('짜', '짰', '짭', '짤'), '질기다': ('질기', '질겨', '질겼'),
                   '적다': ('적',), '비싸다': ('비싸', '비쌌', '비싼')}
FAMILY_HINTS = {
    'taste-good': ('맛',), 'delivery-speed': ('배송', '배달', '도착', '발송', '왔'),
    'freshness': ('신선', '싱싱'), 'affordable': ('저렴', '싸', '쌌', '착'), 'convenience': ('편',),
    'size': ('크기', '사이즈', '두께', '씨알', '알맹이', '굵', '작', '얇', '커', '큰'),
    'weight': ('중량', '무게', '정량', '저울', '키로', '그램', '킬로', 'g', 'G'),
    'count': ('개', '갯', '수량', '마리', '마릿수', '미', '팩'), 'fishy-smell': ('비린', '비리', '비려', '비렸'),
    'near-expiry': ('기한', '유통', '유효'), 'packaging': ('포장',),
}
FAMILY_OPEN = {'taste-good', 'delivery-speed', 'near-expiry', 'weight', 'count', 'size'}


@dataclass(frozen=True)
class Group:
    number: int
    side: str
    key: str
    label: str
    pattern: str
    hints: tuple

    def record(self):
        return dict(number=self.number, side=self.side, id=self.key, label=self.label,
                    pattern=self.pattern, hints=self.hints)


def literal_pattern(word):
    if word in IRREGULAR:
        return IRREGULAR[word]
    word = re.escape(word)
    if word.endswith('하다'):
        return word[:-2]+r'\s*(?:하(?:다|고|게|니까|네요|면|지만|지|습니다)|해(?:요|서|도)?|했(?:다|어요|고|네요|지만)|한|함)'
    if word.endswith('다'):
        return word[:-1]+r'(?:다|어(?:요|서)?|아(?:요|서)?|었(?:어요|다|고)?|았(?:어요|다|고)?|는|고|게|지만|네요|습니다|지)'
    return word+PARTICLE


def group_dictionary(positive, negative):
    definitions = []
    for side, vocab in [('p', positive), ('n', negative)]:
        remaining = set(vocab) - STOP
        for identifier, (label, rules) in FAMILIES.items():
            if side not in rules:
                continue
            words, pattern = rules[side]
            remaining.difference_update(words.split())
            end = '' if identifier in FAMILY_OPEN else END
            start = '' if identifier in QUANTITY else START
            definitions.append((side, identifier, label, start+'(?:'+pattern+')'+end, FAMILY_HINTS[identifier]))
        for word in sorted(remaining):
            identifier = 'term-'+hashlib.sha256(word.encode('utf-8')).hexdigest()[:12]
            stem = word[:-2] if word.endswith('하다') else word[:-1] if word.endswith('다') else word
            definitions.append((side, identifier, word, START+'(?:'+literal_pattern(word)+')'+END,
                                IRREGULAR_HINTS.get(word, (stem,))))
    return [Group(index, *item) for index, item in enumerate(sorted(definitions), start=1)]


def classifier(dictionary):
    patterns = {side: [(g.number, g.hints, re.compile(g.pattern, re.I).search) for g in dictionary if g.side == side]
                for side in ('p', 'n')}

    def match(text, rating):
        side = 'p' if rating == 5 else 'n' if 1 <= rating <= 3 else None
        if side is None or not text:
            return []
        normalized = unicodedata.normalize('NFC', text)
        return [number for number, hints, search in patterns[side]
                if any(hint in normalized for hint in hints) and search(normalized)]

    return match
