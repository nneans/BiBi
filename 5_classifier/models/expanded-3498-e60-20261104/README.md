# 3,498단위 보강 분류 모델

기존 530단위와 AI 초안·독립 AI 검토를 거친 2,968단위를 합쳐 학습했습니다. 사람 검수 완료 학습 자료로 간주하지 않습니다.

- 데이터: `5_classifier/data/gold-units-expanded-20261104.jsonl`
- 구조: 고정 사후학습 KcELECTRA + query/value LoRA(rank 8) + 속성 13개/속성별 감성 5개 Head
- 설정: 60에폭, 배치 16, 학습률 0.0003, seed 20261029, 희소 속성 가중, 두 판정 기준 0.5
- 저장 파일: adapter_config.json, adapter_model.safetensors, heads.pt, joint.json
- 기존 모델 보존: `5_classifier/model/`

동일 시험 문장의 사람 부정 F1은 기존 66.7% → 보강 78.3%(134개, 부정 정답 11개), 별도 AI 기준의 속성·감성 쌍 F1은 69.6% → 80.6%(398개)입니다. 전체 감성 일치율은 78.4% → 79.1%이며, 일부 기존 정답을 새로 놓칩니다. AI 점수는 사람 정답 기준 점수가 아닙니다.

[평가 보고서](../../evaluation/2026-11-04-expanded/comparison/comparison.md), [사례와 한계](../../evaluation/2026-11-04-expanded/comparison/assessment.md), [학습·평가 고정 설정](../../evaluation/2026-11-04-expanded/protocol.json).

판정 기준은 보정하지 않았고 `joint.json`의 unvalidated/uncalibrated 상태를 유지합니다. 비교 이후 사용자의 명시적인 요청에 따라 `paths.JOINT_MODEL`의 기본 모델로 전환했습니다. 재학습과 비교 명령은 [분류 README](../../README.md)에 있습니다.

[전체 리뷰 재분석 결과](../../../6_analysis/results/7110934fbf36/README.md): 539개 상품·정상 리뷰 642,172건·1,373,045개 분석 단위. 원문·구매 묶음·문장 위치·모델 연결 검증을 통과했습니다.
