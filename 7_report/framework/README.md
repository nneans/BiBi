# 전체 구조 그림 (7_report/framework)

[BiBi_Framework.pdf](BiBi_Framework.pdf) (README용 이미지: `BiBi_Framework.png`): ① 리뷰 입력 → ② Kiwi 분절 → ③ 속성·감성 분류 → ④ KURE 임베딩 → ⑤ 문장별 정보 통합 → ⑥ 속성·감성별 BERTopic.

| 위치 | 내용 |
| --- | --- |
| `figure-assets/` | 그림 ④·⑤·⑥에 넣은 점 그림과 개념도. 설명용 예시이며 실제 계산 결과가 아님 |
| `past-results/kure-pca-tsne-presentation.*` | 실제 리뷰 1,000문장의 KURE 임베딩 PCA·t-SNE. 색은 군집이 아니라 선택 문장과 최근접 5개 표시 |
| `past-results/bertopic-actual-clusters-presentation.*`, `past-results/actual-umap-shrimp-negative.*` | 칵테일새우(4320235869) 부정 문장 5,347종의 실제 BERTopic 군집(UMAP 2D). 단위 감성만 쓰던 이전 분석의 결과로 그린 것이라 속성 구분이 없음 |

PCA·t-SNE·UMAP 2D는 보여 주기 위한 투영입니다. 실제 군집은 BERTopic이 UMAP 5차원 + HDBSCAN으로 정합니다.
