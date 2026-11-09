# 전체 구조 그림 (7_report/framework)

[BiBi_Framework.pdf](BiBi_Framework.pdf) (README용 이미지: `BiBi_Framework.png`): ① 리뷰 입력 → ② Kiwi 분절 → ③ 속성·감성 분류 → ④ KURE 임베딩 → ⑤ 문장별 정보 통합 → ⑥ 속성·감성별 BERTopic.

| 위치 | 내용 |
| --- | --- |
| `figure-assets/` | 그림 ④·⑤·⑥에 넣은 점 그림과 개념도. 설명용 예시이며 실제 계산 결과가 아님 |

PCA·t-SNE·UMAP 2D는 보여 주기 위한 투영입니다. 실제 군집은 BERTopic이 UMAP 5차원 + HDBSCAN으로 정합니다.
