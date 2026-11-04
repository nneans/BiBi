# 4단계 · 정답 데이터 (4_gold)

모델을 학습하고 채점할 때 기준이 되는 정답입니다.

| 위치 | 쓰는 곳 | 내용 |
| --- | --- | --- |
| `gold-300/gold-300-final.json` | ③ 학습 (5_classifier) | 300리뷰 · 666의견(근거 구간, 속성, 감성, 대상). GPT 초안 → Claude가 300개 전부 읽고 수정 → 사람은 애매한 6항목만 결정. **사람이 전부 검수한 정답은 아님**(`meta.not_fully_human_verified`) |
| `gold-300/process/` | — | 최종 정답을 만든 과정: 원본 리뷰 묶음(`review_bundle.json`), 빈 라벨 시트(`gold-300.json`), GPT 초안(`labeling.json`), Claude 수정 기록(`review-changes.json`), 사람 검수용 시트(`verify-300.json`, 아직 0개 완료)와 만든 스크립트. 정답을 사람이 전부 검수하려면 `verify-300.json`을 쓰면 됨 |
| [test-sheet/](test-sheet/README.md) | ③ 채점 | 학습에 쓰지 않는 사람 시험지 400문장(134문장 판정, 수정 이력 포함 저장 240회) |
| `same-meaning/judgments.json` | ⑥ 채점 | 의견 148쌍을 사람이 같은 뜻인지 판정(같음 55 · 다름 93 · 애매 2). KURE를 고른 근거이고, 군집이 같은 뜻을 잘 묶는지 잴 때 씀. `pairs.json`(쌍), `pair-sources.json`(출처), `labels-original.txt`(처음 받은 라벨 원문) |
| [labeling-guide.md](labeling-guide.md) | — | 정답을 만들 때 쓴 기준 |
| [expansion/](expansion/README.md) | ③ 추가 학습용 | 296상품에서 3,000단위 AI 초안+다른 모델 독립 검토. 대상 불명확 32개 제외, **2,968단위 추가·기존 530 포함 3,498단위 합본**. 사람 검수 정답과 구분하며 재학습 전 |

