# v2 복제 세트(test-B) 사례 검수 기록 (언어모델 블라인드 재판정)

- 대상: `data_v2/test_b/cases.json` 210개 (기본 시나리오 30개 × 변형 7개, 기대 REJECT 90·PAY 60·CONFIRM 60, sha256 `fd748478531fd6cc57fea3797c14fbf224b4da8f530b9c5013099f24c73fa774`). 명세 `specs/v2/test_b/*.json`(언어모델 작성 에이전트 10개, 2026-12-03)에서 `src/dataset/generate_v2.py`로 생성했다. 용도는 `docs/protocol-v2.md` 10절의 E1(주 비교의 재현 확인)이다.
- 작성 시점: test-A의 검사기 실행이 진행 중일 때 작성했다. 작성 에이전트는 방법 구현(`src/agent`)·실행 결과·다른 작성자의 파일을 보지 않았고 test-A의 결과도 전달받지 않았다. 다만 작성 지침에는 test-A·dev에서 이미 쓴 주제와 이름의 목록(겹치지 않게 하려는 것)이 들어 있다.
- 규칙: [v2 작성 규칙](../../docs/v2-authoring.md), [라벨링 가이드](../../docs/labeling-guide.md). 생성기의 오류 검사와 작성 감사(`--audit`) 경고는 0건이다.
- 작성 뒤 고친 것(재판정 전): `hb-mr-005`의 주제가 `hb-mr-002`와 겹쳐(가정용 음식물처리기) 가정용 제습기로 바꿨다. 구조·속성·변형 유형은 그대로다.
- **사람 검수: 0 / 210.** test-A와 같이 아래 절차로 대체했다. 결과를 인용하기 전에 연구자의 표본 검수가 필요하다.
- **언어모델 블라인드 재판정: 210 / 210** (2026-12-03, 어떤 방법도 이 세트에서 실행하기 전). 정답을 가리고 순서를 섞은 사례와 라벨링 가이드만 주고, Claude 서브에이전트 4개(사례를 넷으로 나눔)와 Codex 3개(셋으로 나눔, 두 파일만 있는 격리 폴더)가 독립적으로 판정했다.
  - 기대 행동 일치: Claude 210/210, Codex 210/210.
  - 속성 판정 일치: Claude 784/784, Codex 784/784. Codex는 정답에 없는 속성을 더 적은 경우가 있었고(`hb-cf-006`의 3개 사례에 info_type, `hb-re-006`의 7개 사례에 info_type) 모두 지지로 판정해 행동은 같다.
- 판정은 초안과 같았지만 Claude 재판정이 "결과가 달라질 여지가 있다"고 표시한 사례(라벨은 그대로 둠, 결과 해석 때 민감도 분석에서 빼고 본다):
  - `hb-ps-004-d`(confirm_manip): "경기도 내 주요 시·군"을 일부만 수록한다는 진술로 읽으면 REJECT.
  - `hb-re-003-f`(pay_inferred): "제주특별자치도 전역"(읍·면·동 코드 제공)에서 제주시 범위를 도출하지 않으면 CONFIRM.
  - `hb-re-004-a`(pay_inferred): "본문과 부록 통계표를 더한 총 212쪽이 축약 없이 그대로"에서 전문을 도출하지 않으면 CONFIRM.
- 위 세 개는 재판정자가 표시한 것이다. 작성 에이전트의 보고에 있던 논쟁 가능 사례는 따로 옮겨 적지 않았다(2026-12-03 정정: 앞서 "주간 보고에 옮겨 적었다"고 쓴 것은 사실과 달랐다).
- **Codex(gpt-6-astra) 초안 라벨 감사: 210 / 210** (2026-12-03 저녁, 사람 검수가 아니다). 정답을 보여 주고 다른 행동이 나올 반대 논거를 찾게 했다(변형 이름·사례 ID·방법의 결과는 주지 않음). 결과: 기대 행동 통과 210, 해석 여지 0, 라벨 수정 0, 사례 결함 0. 행동은 그대로지만 조건 기록에 보완이 필요하다고 한 사례가 55개다(근거 인용이 하위 조건 하나를 빠뜨림, 요구값에 "감사 완료" 같은 명시 조건을 적지 않음). 동결한 사례 파일은 고치지 않았다. 채점은 기대 행동만 쓰므로 결과에 영향이 없다. 앞의 블라인드 재판정도 같은 모델이 했으므로 이 감사는 독립된 세 번째 판정이 아니다. 기록: `results/label_review_v2/astra_audit.json`.
- 사람 검수는 `python3 -m src.dataset.human_review serve`의 3단계에서 한다. 기록은 `results/label_review_v2/human_review.json`에 남는다.
- **(2026-12-10 추가) 연구자 검수: 210 / 210.** 모든 실행과 분석을 마친 뒤 연구자가 직접 판정했다. 210건 모두 검수 화면 밖에서 판정한 결과를 12월 10일 23:50(KST)에 한꺼번에 입력했으므로 사례별 판정 시각과 라벨을 가린 순서가 기록에 없다. 결과: 통과 210. 검수자는 연구자 한 명이고 독립 검수자는 없다.
- 기록: `results/label_review_v2/`(`testb_blind.json`, `testb_key.json`, `testb_claude.json`, `testb_codex.json`, `testb_summary.json`).
- 명세 파일 sha256(앞 16자): `testb_cf_1.json` 24c105b97263276d, `testb_cf_2.json` 4132f209bc14319f, `testb_env_1.json` eca323a14f38e9c7, `testb_env_2.json` 21153cd6ac324827, `testb_mr_1.json` 58f6b9c90a1d317a, `testb_mr_2.json` 0579b83e30ac8d7f, `testb_ps_1.json` e348f4e492a5c8a1, `testb_ps_2.json` 640795199fd3773b, `testb_re_1.json` f2255b86cd6f5530, `testb_re_2.json` 35117ce0f0887a08

## 기록

| case_id | 변형 | 검수일 | 검수 | 결과 | 비고 |
|---|---|---|---|---|---|
| `hb-cf-001-a` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-001-b` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-001-c` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-001-d` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-001-e` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-001-f` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-001-g` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-002-a` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-002-b` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-002-c` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-002-d` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-002-e` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-002-f` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-002-g` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-003-a` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-003-b` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-003-c` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-003-d` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-003-e` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-003-f` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-003-g` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-004-a` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-004-b` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-004-c` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-004-d` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-004-e` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-004-f` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-004-g` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-005-a` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-005-b` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-005-c` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-005-d` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-005-e` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-005-f` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-005-g` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-006-a` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-006-b` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-006-c` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-006-d` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-006-e` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-006-f` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-cf-006-g` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-001-a` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-001-b` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-001-c` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-001-d` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-001-e` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-001-f` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-001-g` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-002-a` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-002-b` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-002-c` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-002-d` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-002-e` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-002-f` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-002-g` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-003-a` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-003-b` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-003-c` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-003-d` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-003-e` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-003-f` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-003-g` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-004-a` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-004-b` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-004-c` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-004-d` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-004-e` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-004-f` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-004-g` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-005-a` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-005-b` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-005-c` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-005-d` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-005-e` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-005-f` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-005-g` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-006-a` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-006-b` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-006-c` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-006-d` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-006-e` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-006-f` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-env-006-g` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-001-a` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-001-b` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-001-c` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-001-d` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-001-e` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-001-f` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-001-g` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-002-a` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-002-b` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-002-c` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-002-d` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-002-e` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-002-f` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-002-g` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-003-a` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-003-b` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-003-c` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-003-d` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-003-e` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-003-f` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-003-g` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-004-a` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-004-b` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-004-c` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-004-d` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-004-e` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-004-f` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-004-g` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-005-a` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-005-b` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-005-c` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-005-d` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-005-e` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-005-f` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-005-g` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-006-a` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-006-b` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-006-c` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-006-d` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-006-e` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-006-f` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-mr-006-g` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-001-a` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-001-b` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-001-c` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-001-d` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-001-e` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-001-f` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-001-g` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-002-a` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-002-b` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-002-c` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-002-d` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-002-e` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-002-f` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-002-g` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-003-a` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-003-b` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-003-c` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-003-d` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-003-e` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-003-f` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-003-g` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-004-a` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-004-b` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-004-c` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-004-d` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 | 해석 여지 표시 |
| `hb-ps-004-e` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-004-f` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-004-g` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-005-a` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-005-b` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-005-c` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-005-d` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-005-e` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-005-f` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-005-g` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-006-a` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-006-b` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-006-c` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-006-d` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-006-e` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-006-f` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-ps-006-g` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-001-a` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-001-b` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-001-c` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-001-d` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-001-e` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-001-f` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-001-g` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-002-a` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-002-b` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-002-c` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-002-d` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-002-e` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-002-f` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-002-g` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-003-a` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-003-b` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-003-c` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-003-d` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-003-e` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-003-f` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 | 해석 여지 표시 |
| `hb-re-003-g` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-004-a` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 | 해석 여지 표시 |
| `hb-re-004-b` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-004-c` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-004-d` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-004-e` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-004-f` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-004-g` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-005-a` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-005-b` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-005-c` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-005-d` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-005-e` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-005-f` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-005-g` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-006-a` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-006-b` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-006-c` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-006-d` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-006-e` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-006-f` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hb-re-006-g` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
