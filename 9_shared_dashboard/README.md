# 9단계 · 공용 리뷰 대시보드 · 회사 호스팅 · 분석 PC 워커 인계 (`9_shared_dashboard`)

> **정리 기준일:** 2026-11-30  
> **원본 운영 저장소:** `https://github.com/BibiInovation/Naver-review-dashboard` (비공개)  
> **기준 모델/데이터 저장소:** `https://github.com/nneans/BiBi` (고정 커밋 `ea4bcfa6a872213e9fefb3a16fd2d19244a22f02`)  
> **회사 공용 대시보드 주소:** https://bibi.company-host-code-only.workers.dev  
> **운영 DB 프로젝트:** Supabase 조직 `BibiInovation` / 프로젝트 `bibi-seafood-dashboard`

이 폴더는 `1_ingest` ~ `8_dashboard`(기존 사내 TailAdmin React/FastAPI 대시보드) 이후, **2026년 11월 18일 ~ 11월 30일** 동안 실제 회사 인계·운영을 위해 구축하고 검증한 **공용 리뷰 대시보드(Cloudflare Workers + Supabase), Windows 분석 PC 워커, 일반 Claude 구독 기반 사전·사후 검수 파이프라인, 검수함·기간/주간 보고서, 기업 인계 매뉴얼**을 `nneans/BiBi` 저장소에 통합 정리한 산출물입니다. 기존 `8_dashboard/`는 그대로 보존합니다.

---

## 1. 핵심 업데이트 요약 (v23 로컬판 → v27+ 회사 공용 운영판)

### 1) 공용 대시보드 전환 및 v27 지표/동기화 개편
- 로컬 브라우저(IndexedDB) 전용이던 v23 대시보드를 **공용 비밀번호 인증(`PBKDF2-SHA256 100,000회`, HttpOnly/SameSite=Strict/Secure 12시간 세션) + Supabase 기반 다중 PC 실시간 공유(30초 폴링 + `revision`/`history_revision` 분리 증분 동기화)**로 전환했습니다.
- 공개 화면 및 API에서 공용 리뷰 전체 삭제를 차단했습니다.
- **v26/v27 지표 정비:** 전체 기간 기본값, 다크 모드, 539개 상품 전체 검색, 구형 모델 값 제거 및 13개 상품 분류 정규화, AI 기간(2026년 7~9월, 기준일 2026-10-13) 고정, 속성 비율 순위에 Wilson 95% 하한 반영.
- 기존 업로드 32,222건의 `raw_txt`/`review_id`/`related_review_id` 메타데이터 복원 및 리뷰글번호 우선 중복 제거(번호 없는 과거 파일은 상품·등록일·본문 기반 키 사용). 기준 리뷰 642,172건 + 추가 업로드 32,222건 = **674,394건** 유지 검증 완료.

### 2) 회사 Cloudflare Workers 호스팅 전환 및 비공개 자산 서빙
- ChatGPT Sites에서 회사 Cloudflare Workers(`bibi.company-host-code-only.workers.dev`)로 코드만 배포하고, 대시보드 정적·데이터 자산(gzip)은 Supabase에 비공개 저장한 뒤 세션 검증을 거쳐 스트리밍 전달(`bibi_company_asset`)하도록 변경했습니다.
- 호스트별 독립 DB RPC 토큰(`company_host_token_hash`)을 적용했습니다.

### 3) AI 불만 분류 모델 보정(88건) 및 LoRA 추가 학습 실험
- 검수 리뷰 354건(직접 판정 + 블라인드 판정 대조) 중 직전 모델과 다른 **88건(56개 상품: 원본 28건 + 최근 업로드 60건)**에 본문 해시 매칭 보정을 적용했습니다(오탐 정정 29건, 누락 불만 복구 13건, 불만 이유·근거 정정 46건).
- 독립 검수 349건 + 기존 학습 문장 1,100개로 LoRA/분류 헤드 추가 학습을 실험했으나, 새 표본 72건 검증에서 기존 모델과 성능이 동일(오탐 2건, 누락 0건, 근거 일치 18/23)해 운영 워커는 **기존 고정 LoRA 가중치 + 88건 보정**을 유지하고 추가 학습판은 별도 비교 실험판으로 분리했습니다.

### 4) 일반 Claude 구독(API 미사용) 기반 사전·사후 검수 자동화
- 유료 API 키 대신 **일반 Claude 구독(웹 파일 교환 / Claude Desktop 로컬 예약 작업)**으로 연동했습니다.
- 처리 흐름: **엑셀 업로드 → Claude 사전 검수 → 로컬 KcELECTRA+LoRA 분류 → 모델 이유별 Claude 사후 검수(지지/기각/보류 + 원문 근거 추출) → 대시보드 반영** (`claude-inbox` 폴더 + Claude Desktop Scheduled Task + Windows 5분 폴링).
- 4~5점 고평점 불만, 복수 불만 누락 의심, MIXED/REVIEW 판정, 문맥 대조 리뷰를 우선 선별하는 사후 검수 로직(`post_review_selection.py`)을 도입했습니다.

### 5) 4·5점 고평점 리뷰 속 숨은 AI 불만 조회
- 별점에만 의존하지 않도록 4·5점 리뷰 중 AI가 불만으로 분류한 건수·이유별 집계·원문 및 근거 구절을 별도 화면에서 조회할 수 있도록 추가했습니다.
- 5점 AI 불만 31,663건 중 이유별 100건 블라인드 원문 검수 결과(실제 불만 62건, 불만 없음 33건, 보류 5건)를 바탕으로 사후 검수 워크플로를 연계했습니다.

### 6) 업로드별 진행 상태·검수함·세부 유형·검수 리뷰 추가 학습·기간/주간 보고서
- **업로드 상태 표시:** 파일별 AI 분석·게시 진행 상태를 대시보드 표에 실시간 표시(`006_upload_analysis_progress.sql`).
- **검수함 (`007_review_corrections.sql`):** 담당자가 `불만 아님(dismiss)` / `불만 누락(missed)` / `불만 이유 수정(correct)`을 원문 정확 근거와 함께 요청·확정·반려하면 다음 분석에 자동 반영됩니다.
- **세부 유형:** `크기·중량·수량(quantity)` 항목을 `size` / `weight` / `count`로 세분화했습니다(`20261124023334_quantity_subreasons.sql`).
- **검수 리뷰 추가 학습 (`008_review_training_export.sql`, `analysis-worker/검수리뷰_추가학습.md`):** 승인된 검수 리뷰를 원문 스냅샷으로 보존하고 `run-once.ps1 -PrepareTraining` / `-TrainModel`로 후보 LoRA 모델을 학습·비교할 수 있습니다.
- **기간·주간 리뷰 보고서 (`operations-client.js`, `tests/period-report.test.mjs`):** 누적 대시보드 별점·불만 데이터 기반 기간/주간 요약, 전기 대비 비교 및 인쇄·PDF 저장 기능을 추가했습니다.

### 7) 키워드 동의어 그룹화·원문 하이라이트·전체 별점(1~5점) 확장
- 유사 표현을 동의어 그룹으로 묶어 중복 없이 집계하고, 월·카테고리·상품·별점(전체 및 1~5점 개별 선택) 필터로 기존+업로드 리뷰 원문과 하이라이트를 즉시 조회(`/api/keywords/(ratings/)?(rank|reviews)`)합니다.
- 월별 사전 집계 및 업로드 청크 스테이징으로 조회·업로드 성능을 최적화했습니다.

### 8) 분석용 Windows PC 워커 및 타 PC 인계·무료 용량 대응 설계
- Windows DPAPI 토큰 저장, 10분 임대(lease) + 30초 heartbeat, 상품별 체크포인트 재개, SHA256 검증 후 atomic snapshot 전환, 한국 날짜 기준 1일 1회 실행 가드를 구현하고 인계 패키지(`handoff/analysis-worker.zip`)를 구성했습니다.
- Supabase 무료 용량 대응을 위한 **분석 PC 원본 영구 보관 + 클라우드 임시 접수/집계 전환 설계안**(`docs/2026-11-25-local-review-archive-design.md`)을 작성했습니다.

---

## 2. 폴더 구성

| 폴더 / 파일 | 내용 |
| --- | --- |
| `README.md` | 이 문서 (v23 → v27+ 전체 업데이트 및 회사 인계 총정리) |
| `SHARED_DASHBOARD_README.md` | `BibiInovation/Naver-review-dashboard` 원본 README |
| `worker/` | Cloudflare Workers API/인증/자산 서빙 핸들러 (`handler.mjs`, `password.mjs`, `analysis.mjs`, `review-corrections.mjs` 등) |
| `supabase/` | 운영 DB 마이그레이션 SQL (`001` ~ `008`, `20261124*`) 및 계약 테스트 SQL |
| `scripts/` | 대시보드 템플릿 주입, Cloudflare 배포 준비, 키워드/고평점 불만 집계 및 자산 시드 스크립트 |
| `source/dashboard-clients/` | 공용 대시보드 프론트엔드 클라이언트 모듈 (`shared-client.js`, `analysis-client.js`, `operations-client.js`, `keyword-client.js`, `high-complaints-client.js`, `metrics.js`) |
| `analysis-worker/` | Windows 분석 PC 자동 실행 워커(`runner.py`, `pipeline.py`, `post_review_selection.py`, PowerShell 설치/실행 스크립트, 모델 보정 `review-corrections.json`, 운영 문서) |
| `handoff/` | 회사 호스팅 전환 문서, 인계 안내 및 배포용 `analysis-worker.zip` |
| `docs/` | 설계·계획서 및 개선 요약 문서 (`비비수산_v26_이후_개선과_회사_운영_연계.md`, `2026-11-25-local-review-archive-design.md` 등) |
| `manuals/` | 최종 기업 인계 매뉴얼(PDF/DOCX) 및 보고용 발표자료(PPTX) |
| `tests/` | Worker API, 클라이언트, 기간 보고서, 키워드, 고평점 불만, Claude 사후검수, Supabase SQL 계약 자동 테스트 |

> **참고:** 용량이 큰 사전 빌드 정적 데이터 샤드(`source/대시보드/fl/`, `m/`, `mk/`, `img.json`, `mdl.json`, `index.html`, `dist/`)와 테스트용 브라우저 프로필·임시 파일·비밀 키 파일은 이 폴더에서 제외했습니다. 정적 자산은 운영 Supabase `bibi_company_assets` 및 `BibiInovation/Naver-review-dashboard` 빌드 스크립트(`scripts/build.mjs`, `scripts/prepare-cloudflare.mjs`)로 관리합니다.
