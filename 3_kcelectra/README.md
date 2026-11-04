# 3단계 · KcELECTRA 사후학습 (3_kcelectra)

`beomi/KcELECTRA-base-v2022`(한국어 댓글로 사전학습된 모델)를 우리 리뷰로 한 번 더 학습해 식품 리뷰 말투와 어휘에 익숙하게 만듭니다. 결과 `frozen-encoder/`는 뒤 단계(공통 LoRA + 속성·감성 Head)가 불러 쓰는 본체이고, 그 뒤로는 바뀌지 않습니다.

```powershell
cd 3_kcelectra
python prepare_data.py     # 2_preprocessing의 리뷰 → data/ (train/validation/test.jsonl, sampling-report.json)
python train.py            # 사후학습 3에폭 → frozen-encoder/, 기록은 results/records·predictions/ (1,000스텝마다 이어하기 저장)
python plot_training.py    # 학습 곡선 → results/figures/training-curve.png
```

## 무엇을 했나

| 항목 | 내용 |
| --- | --- |
| 데이터 | 정상 리뷰 642,172건 중 같은 본문은 하나만(139,908건 제외), 정답 300리뷰·실험 100리뷰(`data/prior-100-dataset.json`)와 연결된 리뷰 제외(1,833건) → 학습 494,941건 / 검증 2,000건 / 시험 2,000건. 원 리뷰와 한달사용 후기는 같은 묶음으로 같은 쪽에만 들어감 |
| 입력 | 리뷰 전체를 자르지 않고 넣음 (512토큰 넘는 18건 제외), 본문은 `review_text`(normalize_text) |
| 방식 | ELECTRA 바꿔치기 판별(RTD, [google-research/electra](https://github.com/google-research/electra)): 작은 생성기가 단어 15%를 바꾸고 본체가 어느 단어가 바뀌었는지 맞힘. 원래 KcELECTRA의 생성기는 공개되지 않아 새로 만든 작은 생성기(256차원, 12층)를 1에폭 먼저 학습한 뒤 함께 학습 |
| 설정 | 본체 학습률 1e-5, 생성기 1e-4, 판별 손실 ×50, 3에폭, 웜업 5% (`results/records/training-config.json`) |
| 고른 모델 | 고정 검증 문제에서 판별 손실이 가장 낮은 에폭을 내보냄 → **3에폭** (0.270 → 0.223 → 0.216 → 0.214) |
| 시험 세트 | 판별 손실 0.275 → 0.214, 교체 토큰 검출 F1 0.452 → 0.613 (`results/records/results.json`, `results/figures/training-curve.png`) |

## 파일

| 파일 | 내용 |
| --- | --- |
| `prepare_data.py` | 데이터 나누기. 2026-10-28 다시 돌려 학습·검증·시험 파일이 기록된 해시와 바이트까지 같음을 확인(`data/train.jsonl`은 크기 때문에 저장소에 두지 않고 필요할 때 이것으로 다시 만듦) |
| `train.py` | 사후학습 (생성기 준비 → 함께 학습 → 고정 검증으로 에폭 선택 → `frozen-encoder/` 내보내기) |
| `rtd_core.py`, `test_rtd_core.py` | 데이터 격리(묶음·같은 본문은 한 쪽에만)와 RTD 부품, 그 테스트 |
| `plot_training.py` | 학습 곡선 그림 |
| `frozen-encoder/` | 사후학습한 KcELECTRA 본체 (Git LFS, 509MB) |
| `data/` | 학습 입력: 검증·시험 리뷰(`validation.jsonl`, `test.jsonl`)와 나누기 기록(`sampling-report.json`), 학습에서 뺀 실험 100리뷰(`prior-100-dataset.json`), 모든 에폭을 같은 문제로 비교하려고 고정한 바꿔치기 문제(`*-corruptions.jsonl`) |
| `results/records/` | 학습 기록 json: 설정(`training-config.json`), 에폭별 점수(`history.json`), 고른 에폭(`best.json`), 최종 결과(`results.json`), 기울기·변화량 점검(`training-audit.json`), 학습 전 점수(`baseline-validation.json`), 생성기 준비(`generator-bootstrap-*.json`) |
| `results/predictions/` | 판별 점수 원본 npz (학습 전·1에폭 검증, 학습 전·3에폭 시험) |
| `results/figures/` | 학습 곡선 `training-curve.png` |

## 다시 학습할 때

새 리뷰가 많이 쌓였거나 표현이 달라졌을 때 다시 합니다. 본문은 `review_text`(normalize_text)이고, 분석용 텍스트(`text_clean`)와의 토큰 차이는 1.0%입니다. 본체가 바뀌면 5단계 공통 LoRA와 두 Head도 다시 학습해야 합니다.
