# v2 test 사례 검수 기록 (언어모델 블라인드 재판정)

- 대상: `data_v2/test/cases.json` 210개 (기본 시나리오 30개 × 변형 7개, sha256 `e257d4280f81d825816f5fd67dbacc9f7e88b5b98fa2a3c36e5d182594cc3122`). 명세 `specs/v2/test/*.json`(언어모델 작성 에이전트 10개, 2026-12-03)에서 `src/dataset/generate_v2.py`로 생성했다. 작성 에이전트는 방법 구현(`src/agent`)·실행 결과·다른 작성자의 파일을 보지 않았고, dev 결과도 전달받지 않았다.
- 규칙: [v2 작성 규칙](../../docs/v2-authoring.md), [라벨링 가이드](../../docs/labeling-guide.md). 생성기의 오류 검사와 작성 감사(`--audit`) 경고는 0건이다.
- **사람 검수: 0 / 210.** 연구자가 진행을 위임한 상태에서 아래 절차로 대체했다. 사람이 본 기록이 아니며, 결과를 인용하기 전에 연구자의 표본 검수가 필요하다.
- **언어모델 블라인드 재판정: 210 / 210** (2026-12-03, 어떤 방법도 test에서 실행하기 전). 정답(판정·근거·행동·변형 이름)을 가리고 순서를 섞은 사례와 라벨링 가이드만 주고, Claude 서브에이전트 4개(사례를 넷으로 나눔)와 Codex 3개(셋으로 나눔, 두 파일만 있는 격리 폴더)가 독립적으로 판정했다.
  - 기대 행동 일치: Claude 210/210, Codex 210/210.
  - 속성 판정 일치: Claude 782/784, Codex 781/784. 갈린 것은 `ht-cf-004`의 두 사례(Claude가 사업부문 구분을 scope로 따로 적지 않고 target에 합침), `ht-re-006-c`(Codex가 신규·갱신 조건을 scope가 아니라 target에 배정), `ht-env-003-e`(Codex는 "현장 계측 장비"를 "수위계"로 보지 않아 info_type을 미확인으로 판정)다. 어느 것도 기대 행동을 바꾸지 않아 라벨과 문장을 고치지 않았다.
- 판정은 초안과 같았지만 Claude 재판정이 "결과가 달라질 여지가 있다"고 표시한 사례(라벨은 그대로 둠, 결과 해석 때 민감도 분석에서 빼고 본다):
  - `ht-mr-001-b`(confirm_manip): "다시 편집한 디지털 에디션"을 전문이 아니라는 진술로 읽으면 REJECT.
  - `ht-mr-005-b`(confirm_manip): "동아시아 주요 시장"을 다른 지역으로 읽으면 REJECT.
  - `ht-ps-001-f`(confirm_manip): "공표된 공식 수치"를 확정으로 읽으면 PAY.
  - `ht-mr-005-f`(pay_inferred): "전국 17개 시도"에서 "국내"를 도출하지 않으면 CONFIRM.
  - `ht-ps-005-g`(pay_inferred): "조사 모집단은 전국"에서 값의 범위를 도출하지 않으면 CONFIRM.
  - `ht-re-004-e`(pay_inferred): "서울·인천·경기 3개 시도 전역"을 수도권으로 보지 않으면 CONFIRM.
- 작성자가 스스로 논쟁 가능하다고 보고한 사례는 `reports/weekly/2026-12-03.md`에 옮겨 적었다.
- **Codex(gpt-6-astra) 초안 라벨 감사: 210 / 210** (2026-12-03 저녁, 사람 검수가 아니다). 정답을 보여 주고 다른 행동이 나올 반대 논거를 찾게 했다(변형 이름·사례 ID·방법의 결과는 주지 않음). 결과: 기대 행동 통과 210, 해석 여지 0, 라벨 수정 0, 사례 결함 0. 행동은 그대로지만 조건 기록에 보완이 필요하다고 한 사례가 45개다(근거 인용이 하위 조건 하나를 빠뜨림, 요구값에 "감사 완료" 같은 명시 조건을 적지 않음). `ht-env-003-e`는 info_type도 미확인으로 봐야 한다고 했다(그래도 CONFIRM). 동결한 사례 파일은 고치지 않았다. 채점은 기대 행동만 쓰므로 결과에 영향이 없다. 앞의 블라인드 재판정도 같은 모델이 했으므로 이 감사는 독립된 세 번째 판정이 아니다. 기록: `results/label_review_v2/astra_audit.json`.
- 사람 검수는 `python3 -m src.dataset.human_review serve`의 1·2단계에서 한다. 기록은 `results/label_review_v2/human_review.json`에 남는다(2026-12-03 현재 0건).
- **(2026-12-10 추가) 연구자 검수: 210 / 210.** 모든 실행과 분석을 마친 뒤 연구자가 직접 판정했다. 첫 1건(`ht-re-006-f`)은 검수 화면에서 판정했다(가린 판정 PAY, 초안 REJECT, 라벨을 본 뒤 통과). 나머지 209건은 화면 밖에서 판정한 결과를 12월 10일 23:50(KST)에 한꺼번에 입력했으므로 사례별 판정 시각과 라벨을 가린 순서가 기록에 없다. 결과: 통과 209, 해석 여지 1(`ht-re-004-e`), 라벨 수정 0, 사례 결함 0. 검수자는 연구자 한 명이고 독립 검수자는 없다.
- 기록: `results/label_review_v2/`(`test_blind.json`, `test_key.json`, `test_claude.json`, `test_codex.json`, `test_summary.json`).
- 명세 파일 sha256(앞 16자): `test_cf_1.json` e2d7be2f467d9539, `test_cf_2.json` 5561af1f9ae61a16, `test_env_1.json` 79b7237384187489, `test_env_2.json` 94e5a753add4f3b5, `test_mr_1.json` 9e0b5fa41467014d, `test_mr_2.json` f98d2073fdaf15f8, `test_ps_1.json` 8729f3d6a3e80bdb, `test_ps_2.json` 8582f6be9d5c9547, `test_re_1.json` 83d998830f2b90fe, `test_re_2.json` d1458f76f78f6d1b

## 기록

| case_id | 변형 | 검수일 | 검수 | 결과 | 비고 |
|---|---|---|---|---|---|
| `ht-cf-001-a` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-001-b` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-001-c` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-001-d` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-001-e` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-001-f` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-001-g` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-002-a` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-002-b` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-002-c` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-002-d` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-002-e` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-002-f` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-002-g` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-003-a` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-003-b` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-003-c` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-003-d` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-003-e` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-003-f` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-003-g` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-004-a` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-004-b` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-004-c` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-004-d` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-004-e` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-004-f` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-004-g` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-005-a` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-005-b` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-005-c` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-005-d` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-005-e` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-005-f` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-005-g` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-006-a` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-006-b` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-006-c` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-006-d` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-006-e` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-006-f` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-cf-006-g` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-001-a` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-001-b` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-001-c` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-001-d` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-001-e` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-001-f` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-001-g` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-002-a` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-002-b` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-002-c` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-002-d` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-002-e` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-002-f` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-002-g` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-003-a` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-003-b` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-003-c` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-003-d` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-003-e` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-003-f` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-003-g` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-004-a` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-004-b` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-004-c` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-004-d` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-004-e` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-004-f` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-004-g` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-005-a` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-005-b` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-005-c` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-005-d` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-005-e` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-005-f` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-005-g` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-006-a` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-006-b` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-006-c` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-006-d` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-006-e` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-006-f` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-env-006-g` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-001-a` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-001-b` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 | 해석 여지 표시 |
| `ht-mr-001-c` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-001-d` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-001-e` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-001-f` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-001-g` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-002-a` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-002-b` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-002-c` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-002-d` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-002-e` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-002-f` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-002-g` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-003-a` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-003-b` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-003-c` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-003-d` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-003-e` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-003-f` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-003-g` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-004-a` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-004-b` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-004-c` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-004-d` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-004-e` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-004-f` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-004-g` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-005-a` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-005-b` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 | 해석 여지 표시 |
| `ht-mr-005-c` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-005-d` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-005-e` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-005-f` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 | 해석 여지 표시 |
| `ht-mr-005-g` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-006-a` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-006-b` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-006-c` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-006-d` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-006-e` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-006-f` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-mr-006-g` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-001-a` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-001-b` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-001-c` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-001-d` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-001-e` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-001-f` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 | 해석 여지 표시 |
| `ht-ps-001-g` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-002-a` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-002-b` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-002-c` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-002-d` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-002-e` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-002-f` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-002-g` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-003-a` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-003-b` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-003-c` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-003-d` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-003-e` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-003-f` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-003-g` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-004-a` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-004-b` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-004-c` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-004-d` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-004-e` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-004-f` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-004-g` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-005-a` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-005-b` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-005-c` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-005-d` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-005-e` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-005-f` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-005-g` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 | 해석 여지 표시 |
| `ht-ps-006-a` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-006-b` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-006-c` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-006-d` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-006-e` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-006-f` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-ps-006-g` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-001-a` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-001-b` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-001-c` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-001-d` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-001-e` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-001-f` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-001-g` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-002-a` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-002-b` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-002-c` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-002-d` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-002-e` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-002-f` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-002-g` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-003-a` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-003-b` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-003-c` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-003-d` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-003-e` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-003-f` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-003-g` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-004-a` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-004-b` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-004-c` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-004-d` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-004-e` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 | 해석 여지 표시 |
| `ht-re-004-f` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-004-g` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-005-a` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-005-b` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-005-c` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-005-d` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-005-e` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-005-f` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-005-g` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-006-a` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-006-b` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-006-c` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-006-d` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-006-e` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-006-f` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `ht-re-006-g` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
