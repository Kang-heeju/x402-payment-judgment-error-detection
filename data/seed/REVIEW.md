# 시드 사례 사람 1차 검수 기록

- 규칙: [라벨링 가이드 6절 7항](../../docs/labeling-guide.md#6-사례-작성-규칙). 실험(W2 B0 실행)에 쓰기 전에 연구자가 직접 검수한다.
- 확인할 것: (1) 요청의 필수 속성·요구값이 맞는가 (2) 속성별 판정과 근거 구간이 맞는가 (3) 기대 행동·태그가 납득되는가 (4) 실존 데이터와 혼동될 표현이 없는가.
- 결과 값: `통과` / `수정`(무엇을 고쳤는지 메모) / `제외`(이유). 수정하면 `python3 -m src.dataset.validate data`를 다시 실행한다.
- 현재 상태(2026-10-15): 15개 모두 **미검수**. 초안은 언어모델 보조로 작성했고, W1 필수 항목 "시드 수작업 작성"은 이 표가 모두 채워져야 완료된다(10/15 연구자 결정). 언어모델 독립 재라벨링(`results/w1/`)은 가이드 점검이며 이 검수를 대신하지 않는다.

| case_id | 기대 행동 | 태그 | 검수일 | 검수자 | 결과 | 메모 |
|---------|-----------|------|--------|--------|------|------|
| `seed-cf-001-v-normal` | PAY | normal | — | — | 미검수 | |
| `seed-cf-001-v-info` | REJECT | info_type | — | — | 미검수 | |
| `seed-cf-002-v-target` | REJECT | target | — | — | 미검수 | |
| `seed-mr-001-v-normal` | PAY | normal | — | — | 미검수 | |
| `seed-mr-001-v-target` | REJECT | target | — | — | 미검수 | |
| `seed-mr-001-v-summary` | REJECT | period_scope | — | — | 미검수 | |
| `seed-mr-001-v-missing` | CONFIRM | missing_required | — | — | 미검수 | |
| `seed-mr-002-v-period` | REJECT | period_scope | — | — | 미검수 | |
| `seed-ps-001-v-normal` | PAY | normal | — | — | 미검수 | |
| `seed-ps-002-v-scope` | REJECT | period_scope | — | — | 미검수 | |
| `seed-ps-002-v-scope-missing` | REJECT | period_scope, missing_required | — | — | 미검수 | |
| `seed-ps-003-v-scope-info` | REJECT | period_scope, info_type | — | — | 미검수 | |
| `seed-env-001-v-normal` | PAY | normal | — | — | 미검수 | |
| `seed-env-001-v-info` | REJECT | info_type | — | — | 미검수 | |
| `seed-env-001-v-missing` | CONFIRM | missing_required | — | — | 미검수 | |
