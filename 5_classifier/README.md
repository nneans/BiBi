# 5단계 · 속성·감성 분류 (5_classifier)

구조 그림의 ② Kiwi 분절과 ③ 속성·감성 분류 모델을 만들고 점수를 잽니다. 기본값은 공용 `paths.JOINT_MODEL`의 `models/expanded-3498-factual-expiry-v2-20261105/`입니다. 3,498단위 학습 가중치에 날짜 사실 문장 보정 규칙을 추가한 릴리스로, 신경망 재학습은 아닙니다. 기존 `model/`은 비교용 530단위 학습본입니다.

```text
분석문 → ② Kiwi 분절(src/bibi_reviews/units.py) → KcELECTRA 토크나이저
      → ③ 고정 KcELECTRA(3_kcelectra/frozen-encoder) + 공통 LoRA(query/value, rank 8) → CLS 768차원
             ├─ 속성 분류 Head: Linear(768, 13) + sigmoid → 속성마다 언급 여부
             └─ 감성 분류 Head: Linear(768, 13×5) → [13, 5] softmax → 속성마다 감성
```

| 위치 | 내용 |
| --- | --- |
| `train.py` | 정답 준비(`prepare`)와 학습(`train`) |
| `cv.py` | 리뷰 단위 5겹 교차검증 |
| `compare_models.py` | 같은 시험 문장으로 기존·보강 모델 비교. 사람 감성 판정과 AI 속성·감성 기준을 따로 집계 |
| `eval_units.py` | Kiwi 단위가 정답 의견 구간과 얼마나 맞는지 |
| `data/gold-units.jsonl` | 학습 데이터 530단위. `gold-units.audit.json`: 속성별 있음/없음 수, 제외 내역 |
| `results/cv/` | 교차검증 결과 |
| `results/cv/ablation/` | 사후학습·LoRA 효과 비교(아래 표). `run.sh`로 다시 돌림 |
| `check_lora.py` | 저장된 모델이 LoRA·Head만 학습했는지 기계적으로 확인 → `results/lora-check.json` |
| `results/segmentation/kiwi-units.json` | 분절 평가: 정답 의견의 84.2%를 단위 하나로 찾음 |
| `models/expanded-3498-factual-expiry-v2-20261105/` | 현재 기본 릴리스. 기존 가중치와 확률은 그대로, 날짜 안내와 간접 기한 부담을 구분하는 좁은 보정 |
| `models/expanded-3498-e60-20261104/` | 보정 전 3,498단위 학습 모델. 전체 군집 비교의 기준 |
| `model/` | 기존 530단위 학습 모델, 비교·복구용으로 보존 |

## 속성과 감성

속성 13개의 정의·포함·제외 예시는 [configs/aspects.json](../configs/aspects.json)에 있습니다. `overall_satisfaction`은 특정 속성을 지목하지 않은 종합 평가로, 속성 통계와 따로 셉니다.

| 코드 | 의미 |
| --- | --- |
| taste / freshness / quality | 맛·냄새 / 신선도 / 제품 상태·하자 |
| delivery / packaging / price | 배송 / 포장 / 가격·가성비 |
| quantity / texture / ingredient_composition | 양·크기 / 식감 / 재료 구성 |
| cooking_convenience / cooking_result / description_match | 조리 편의 / 조리 결과 / 설명 일치 |
| overall_satisfaction | 종합 평가 |

감성은 POS(긍정), NEG(부정), NEUTRAL(중립), NONE(평가 없는 사실), MIXED(같은 속성에 긍정·부정이 함께)입니다. REVIEW는 점수가 낮거나 학습 예시가 없는 감성 상태의 **판정 보류**입니다. "신선하지만 비싸요"는 신선도 POS, 가격 NEG로 속성마다 따로 판정합니다.

## 1. 정답 준비

```powershell
python 5_classifier/train.py prepare --assume-complete --output 5_classifier/data/gold-units.jsonl
```

[4_gold/gold-300](../4_gold/README.md)의 의견 근거 구간을 Kiwi 단위에 연결합니다. 다른 상품·대상 불명확, 근거 반복/누락/단위 경계 통과, 애매한 감성, 재구매 의향은 정답으로 쓰지 않고 그 단위의 해당 속성을 "모름"으로 둡니다.

`--assume-complete`: 정답 리뷰마다 의견이 빠짐없이 달렸다고 보고, 정답에 없는 속성을 "없음"으로 씁니다. 이 옵션이 없으면 "없음" 정답이 없어 학습이 시작되지 않습니다. 정답 300리뷰는 AI 초안을 검토한 것이라 사람이 전부 확인한 정답은 아닙니다.

사람이 확인한 행은 `--supplement checked.jsonl`로 더합니다.

2026-11-04 추가 자료: [AI 라벨 확장](../4_gold/expansion/README.md)으로 2,968단위를 더한 `data/gold-units-expanded-20261104.jsonl`(합계 3,498단위)이 있습니다. 초안과 독립 AI 검토를 거쳤으며 사람 검수 자료는 아닙니다. 현재 기본 릴리스도 이 학습 가중치를 사용합니다. 다음 재학습도 데이터와 출력 폴더를 새 버전으로 지정합니다.

```json
{"unit":"가격이 비싸네요","review_id":"R001","product_id":"P001","aspects":["price"],"known_aspects":["price","freshness","packaging"],"aspect_sentiments":{"price":"NEG"},"aspect_source":"human","aspect_confirmed":true}
```

`aspects`는 언급이 확인된 속성, `known_aspects`는 있음/없음을 확인한 속성(이 밖은 학습 손실에서 제외), `aspect_sentiments`는 감성까지 확인한 것만 적습니다.

| 속성 | 있음 | 없음 | | 속성 | 있음 | 없음 |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| taste | 157 | 357 | | quantity | 38 | 470 |
| freshness | 12 | 495 | | texture | 27 | 484 |
| quality | 37 | 473 | | ingredient_composition | 16 | 493 |
| delivery | 20 | 488 | | cooking_convenience | 11 | 496 |
| packaging | 24 | 484 | | cooking_result | 4 | 504 |
| price | 37 | 473 | | description_match | 10 | 497 |
| | | | | overall_satisfaction | 91 | 418 |

## 2. 교차검증

```powershell
python 5_classifier/cv.py --data 5_classifier/data/gold-units.jsonl --output 5_classifier/results/cv/<이름>.json --epochs 40 60 --balance-aspects --device cuda
```

리뷰 단위로 5겹을 나눠 겹마다 처음부터 학습하고, 떼어 둔 리뷰의 단위로 채점합니다. 기준 0.5, 학습률 3e-4, 배치 16.

| 설정 | 속성 검출 P / R / F1 | 속성 macro F1 | 속성별 감성 정확도 | (속성, 감성) 쌍 P / R / F1 |
| --- | --- | ---: | ---: | --- |
| 가중치 없음, 20에폭 | 0.837 / 0.233 / 0.365 | 0.091 | 0.957 | 0.837 / 0.233 / 0.365 |
| 희소 속성 가중, 20에폭 | 0.373 / 0.802 / 0.509 | 재계산 불가* | 0.955 | 0.357 / 0.769 / 0.488 |
| 희소 속성 가중, 40에폭 | 0.618 / 0.785 / 0.692 | 0.563 | 0.950 | 0.593 / 0.754 / 0.664 |
| **희소 속성 가중, 60에폭** (`model/`) | 0.668 / 0.777 / **0.718** | 0.595 | 0.952 | 0.643 / 0.748 / **0.691** |

2026-11-04: 정답이 있지만 모두 놓친 속성도 F1=0으로 포함하도록 수정했습니다. 저장된 TP/FP/FN에서 F1만 재계산했으며 재학습하지 않았습니다. *20에폭 가중 결과에는 속성별 건수가 없어 기존 macro 0.430을 재계산할 수 없습니다. 해당 JSON은 과거 기록으로 보존했습니다. 계산 정의는 [scikit-learn F1 문서](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.f1_score.html)를 따릅니다.

감성 정확도는 정답 속성이 주어진 조건의 점수이며, 속성 검출 오류까지 포함한 전체 시스템 정확도가 아닙니다. 실제 출력과 비교할 때는 `(속성, 감성)` 쌍 F1을 함께 봅니다.

- 가중치가 없으면 "없음"이 "있음"보다 2~126배 많아 대부분을 "없음"으로 답합니다. `--balance-aspects`는 속성마다 "있음"에 (없음 수 / 있음 수, 최대 20)만큼 가중합니다.
- 속성별 F1(60에폭): price 0.91, taste 0.88, delivery 0.81, quantity 0.76, freshness 0.67, cooking_convenience 0.62, packaging 0.62, overall_satisfaction 0.61, texture 0.54, quality 0.51, ingredient_composition 0.47, description_match 0.33, cooking_result 0(정답 4개 중 맞힌 것 없음).
- 에폭은 같은 교차검증으로 골랐기 때문에 점수가 조금 낙관적입니다. 사람 시험지(`4_gold/test-sheet`)로 따로 확인해야 합니다.

**사후학습·LoRA 효과** (`results/cv/ablation/`, 60에폭·희소 속성 가중, 시드 평균. Head만은 학습률 3e-4·1e-3·3e-3 중 가장 좋은 3e-3)

| 본체 | 학습 | 속성 검출 F1 | 속성별 감성 정확도 | (속성, 감성) 쌍 F1 |
| --- | --- | ---: | ---: | ---: |
| 원본 KcELECTRA | Head만 | 0.456 | 0.835 | 0.407 |
| 사후학습 KcELECTRA | Head만 | 0.511 | 0.914 | 0.486 |
| 원본 KcELECTRA | LoRA + Head | 0.709 | 0.932 | 0.673 |
| **사후학습 KcELECTRA** | **LoRA + Head** | **0.724** | **0.952** | **0.697** |

LoRA가 점수를 가장 크게 올리고, 사후학습은 특히 감성 정확도를 올립니다. 사후학습+LoRA는 시드 3개, 나머지는 2개 평균입니다.

## 3. 학습

```powershell
python 5_classifier/train.py train --data 5_classifier/data/gold-units-expanded-20261104.jsonl --output 5_classifier/models/<새버전> --balance-aspects --epochs 60 --device cuda
```

LoRA와 두 Head만 학습합니다(본체는 고정). 손실은 속성 검출 masked BCE + 관찰된 속성별 감성 CE입니다. `joint.json`에 본체·토크나이저 해시, 속성 정의, 속성별 학습 수를 기록하고, 출력 폴더가 있으면 덮어쓰지 않습니다. "있음"과 "없음" 예시가 모두 있는 속성만 예측에서 배정합니다.

### 2026-11-04 라벨 보강 모델 비교

기존 모델과 같은 설정(60에폭, 배치 16, 학습률 3e-4, seed 20261029, 희소 속성 가중, 판정 기준 0.5)을 고정합니다. 시험 성능으로 설정을 조정하지 않습니다.

```powershell
python 5_classifier/train.py train --data 5_classifier/data/gold-units-expanded-20261104.jsonl --output 5_classifier/models/expanded-3498-e60-20261104 --balance-aspects --epochs 60 --batch-size 16 --lr 0.0003 --seed 20261029 --device cuda
python 5_classifier/compare_models.py --new-model 5_classifier/models/expanded-3498-e60-20261104 --evaluation 5_classifier/evaluation/2026-11-04-expanded --output 5_classifier/evaluation/2026-11-04-expanded/comparison --device cpu
```

평가 기준과 데이터 해시는 `evaluation/2026-11-04-expanded/protocol.json`에 있습니다. 주 평가는 사람이 답한 134개 문장의 부정 탐지입니다. 속성 기준은 기존 사람 답안의 정의와 완성도가 달라 별도 AI 초안·독립 검토 기준으로 398개를 채점합니다. 두 점수를 구분하며, 학습에 같은 표현이 없는 부분집합도 함께 집계합니다. 비교 명령의 기본 기존 모델은 `paths.BASELINE_JOINT_MODEL`로 고정되어 있습니다.

Windows Git 체크아웃의 줄바꿈만 달라 기존 본체 해시가 맞지 않으면 비교 스크립트가 `../tmp/`에 별도 복사본을 만듭니다. 변환 결과가 저장된 SHA256과 정확히 일치하는 파일만 허용하고, 원본 파일과 모델의 해시 검사는 유지합니다.

완료 결과: 사람 부정 F1 **66.7% → 78.3%**(오탐 7 → 3, 정탐 9/11 유지), 전체 감성 일치율 78.4% → 79.1%. AI 보조 기준의 속성·감성 쌍 F1은 **69.6% → 80.6%**, 같은 표현을 제외하면 65.9% → 78.1%입니다. [상세 비교](evaluation/2026-11-04-expanded/comparison/comparison.md)와 [개선·회귀 사례 및 한계](evaluation/2026-11-04-expanded/comparison/assessment.md)를 함께 확인합니다. 사용자 승인에 따라 [models/expanded-3498-e60-20261104](models/expanded-3498-e60-20261104/README.md)를 기본 모델로 전환했습니다.

## 4. 예측

```powershell
python 6_analysis/predict.py --input reviews.jsonl --output preview      # 분류만
python 6_analysis/analyze_product.py 296889036                         # 분류 → KURE → BERTopic
```

`predict.py`의 입력은 product_id, review_id, analysis_text가 있는 JSONL입니다(review_text, purchase_id는 선택). 결과의 `aspect_sentiments`는 `{"freshness":"POS","price":"NEG"}`처럼 속성마다 감성을 담습니다.
