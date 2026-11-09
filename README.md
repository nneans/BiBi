# 비비수산 AI 리뷰 분석

상품(`product_id`)마다 고객이 **무엇을 칭찬하고 무엇에 불만인지, 왜 그런지**를 근거 문장과 함께 찾아 집계합니다. 상품은 ID 하나씩 따로 분석하고 서로 합치지 않습니다.

![BiBi 리뷰 분석 구조](7_report/framework/BiBi_Framework.png)

구조 그림 원본: [BiBi_Framework.pdf](7_report/framework/BiBi_Framework.pdf)

```text
① 리뷰 입력 → ② Kiwi 분절 → ③ 고정 KcELECTRA + 공통 LoRA → 속성 분류 Head(13개) + 감성 분류 Head(속성마다)   = 무엇이 좋고 나쁜가
                       └→ ④ KURE 문장 임베딩 → ⑤ 문장 번호로 ③의 속성·감성과 연결 → ⑥ 속성·감성별 BERTopic    = 왜
```

## 폴더 (흐름 순서)

| 단계 | 폴더 | 하는 일 |
| --- | --- | --- |
| 1 | [1_ingest](1_ingest/README.md) | 받은 리뷰 CSV → 리뷰 DB(PostgreSQL, 원본 장부): 리뷰글번호로 중복 제거, 수정·블라인드 반영, 백업 |
| 2 | [2_preprocessing](2_preprocessing/README.md) | 리뷰 DB → 정상 리뷰, 상품 ID별 대표 이름, 분석용 텍스트, 구매 번호(원 리뷰 + 한달사용 후기 = 한 구매) |
| 3 | [3_kcelectra](3_kcelectra/README.md) | KcELECTRA를 우리 리뷰 49.5만 건으로 사후학습(그림의 점선). `frozen-encoder/`를 뒤 단계가 고정해서 씀 |
| 4 | [4_gold](4_gold/README.md) | 정답: 학습용 300리뷰·666의견, ③ 채점용 사람 시험지, ⑥ 채점용 같은 뜻 판정 |
| 5 | [5_classifier](5_classifier/README.md) | ②③ 공통 LoRA + 두 Head 학습·교차검증, 기본 릴리스 `models/expanded-3498-factual-expiry-v2-20261105/` |
| 6 | [6_analysis](6_analysis/README.md) | ③~⑥ 상품별 실행: 분류 → KURE → 속성·감성별 BERTopic |
| 7 | [7_report](7_report/README.md) | 구조 그림, 기초 통계 |
| 8 | [8_dashboard](8_dashboard/README.md) | 직원용 대시보드(상품별 불만·속성별 비교·분석 과정 애니메이션·리뷰 추가)와 읽기 전용 공개판(Cloudflare Pages) |

공용 코드 `src/bibi_reviews/`(폴더 위치는 [paths.py](src/bibi_reviews/paths.py) 한 곳에서 관리), 설정 `configs/`(`database.json` DB 주소, `aspects.json` 속성 13개), 환경 준비 `scripts/`, 테스트 `tests/`.

## 모델

- **③ 기본 분류:** 고정 KcELECTRA + 공통 LoRA(rank 8) + 두 Head.3,498단위 학습 가중치에 좁은 날짜 사실 보정 규칙을 추가한 `5_classifier/models/expanded-3498-factual-expiry-v2-20261105/`를 기본으로 사용합니다. 신경망 재학습은 아니며 원시 확률·이전 모델을 보존합니다. [최신 보정 평가](5_classifier/evaluation/2026-11-05-factual-expiry-v2/).
- **동일 시험 비교:** 사람 표본의 부정 F1은 66.7% → 78.3%(부정 정답 11개), 별도 AI 보조 기준의 속성·감성 쌍 F1은 69.6% → 80.6%입니다. [비교 결과와 한계](5_classifier/evaluation/2026-11-04-expanded/comparison/assessment.md).
- **기존 530단위 모델의 리뷰 단위 5겹 교차검증:** 속성 검출 F1 0.718, 속성별 감성 정확도 0.952, (속성, 감성) 쌍 F1 0.691. 새 모델의 교차검증 점수는 아닙니다.
- **남은 약점:** 새 모델의 AI 보조 시험에서 설명 일치 F1은 0, 조리 결과는 0.286이며 정답이 각각 2개뿐입니다. 추가 사람 검수가 필요합니다. 자세한 내용은 [5_classifier](5_classifier/README.md).
- **전체 재분석 완료:** 539개 상품·정상 리뷰 642,172건을 1,373,045단위로 분석했습니다. [상품별 결과](6_analysis/results/7110934fbf36/README.md) · [전체 불만 집계](7_report/complaints/results/2026-11-04-expanded/README.md). 원문 연결과 모델·입력 해시를 검증했습니다.
- **모델 교체 전후 비교:** 같은 539개 상품의 문장 구간을 기준으로 속성·감성·불만 집계 변화와 원문 사례를 [비교 보고서](7_report/complaints/results/2026-11-04-model-comparison/README.md)에 정리했습니다. 부정 예측 감소와 미배정 증가를 함께 해석합니다.
- **기존 모델 전체 군집 재생성:** 기존 모델도 539개 상품의 긍정·부정 군집을 모두 만들었습니다. [불만 주제 비교](7_report/complaints/results/2026-11-05-topic-comparison/README.md)에서 유지된 주제, 실제 NEG 속성 재배정, 중복 속성 정리와 남은 오류를 원문으로 확인합니다.
- **날짜 오탐 보정과 대면 보고:** [최신 전체 적용 변화](7_report/complaints/results/2026-11-05-factual-expiry-v2/) · [10분 HTML 슬라이드·인쇄용 PDF](7_report/briefings/2026-11-05-review-improvements/). 이전 전체 군집은 날짜 보정 전 결과입니다.
- **④~⑥:** KURE-v1(고정) 문장 임베딩 → 상품 × 속성 × 긍정|부정 묶음마다 BERTopic. 결과는 `6_analysis/results/`.

## 시작하기

이 저장소에는 **데이터와 학습된 모델까지 전부** 들어 있습니다(private, 고객 리뷰 원본 포함이므로 외부 공유 금지). 큰 파일은 Git LFS로 관리합니다.

```powershell
git lfs install
git clone https://github.com/nneans/BiBi.git
cd BiBi
git lfs pull                                    # 모델·데이터 실제 파일 받기

pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cu121    # NVIDIA GPU용 torch
pip install -r requirements.txt
pip install -e .                                # src/bibi_reviews 패키지

python scripts/setup_models.py                  # 외부 모델 2개(KURE-v1, KcELECTRA 원본)를 고정 버전으로 받기
python -m pytest tests 3_kcelectra/test_rtd_core.py
```

- 필요 환경: Python 3.11, NVIDIA GPU(CUDA). 분석 PC는 Windows 11 + RTX 4080 SUPER입니다.
- 새 리뷰를 넣는 사람만 DB(PostgreSQL)가 필요합니다. 3단계부터는 `2_preprocessing/output/`의 parquet을 바로 읽어서 DB 없이 돌아갑니다. DB가 필요하면 [1_ingest](1_ingest/README.md)의 백업 파일로 복원하세요.

| 큰 파일 (LFS) | 위치 | 크기 |
| --- | --- | ---: |
| 원본 리뷰 CSV (64.9만 행) | `1_ingest/raw/` | 225MB |
| 정리된 리뷰 parquet 4개 | `2_preprocessing/output/` | 192MB |
| DB 백업 | `1_ingest/db/backups/` | 93MB |
| 사후학습 KcELECTRA 인코더 | `3_kcelectra/frozen-encoder/` | 509MB |
| 공통 LoRA + 두 Head (기본) | `5_classifier/models/expanded-3498-factual-expiry-v2-20261105/` | 1.4MB |

외부 모델 `beomi/KcELECTRA-base-v2022`(사후학습 출발점)와 `nlpai-lab/KURE-v1`(임베딩)은 `setup_models.py`가 Hugging Face에서 받습니다.

## 자주 쓰는 명령

```powershell
python 1_ingest/ingest.py add <새.csv>                           # 새 리뷰 CSV 넣기 (DB 반영 → 전처리까지)
python 2_preprocessing/preprocess.py                              # DB에서 전처리 다시 만들기 (--from-raw: DB 없이 원본 CSV에서)
powershell -File scripts/postgres_server.ps1 start                # PC를 켠 뒤 DB 서버 켜기
python 6_analysis/analyze_product.py <상품ID>                     # 상품 하나 분석 (--all: 전체)
python -m uvicorn api:app --app-dir 8_dashboard --port 8000      # 대시보드 → http://localhost:8000 (화면 빌드는 8_dashboard/README.md)
python -m pytest tests 3_kcelectra/test_rtd_core.py
```

**분석 PC:** i9-14900KF의 성능 코어가 불안정해서 `bibi_reviews`를 불러오면 효율 코어에만 고정됩니다([cpu.py](src/bibi_reviews/cpu.py)). 다른 PC에서는 자동으로 꺼지고, `BIBI_ALL_CORES=1`로 끌 수 있습니다.
