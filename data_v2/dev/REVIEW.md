# v2 dev 사례 검수 기록 (언어모델 블라인드 재판정)

- 대상: `data_v2/dev/cases.json` 42개 (기본 시나리오 6개 × 변형 7개, sha256 `cf4f5c8bbcdad644…`). 명세 `specs/v2/dev/*.json`(언어모델 보조 작성, 2026-12-03)에서 `src/dataset/generate_v2.py`로 생성했다.
- 규칙: [v2 작성 규칙](../../docs/v2-authoring.md), [라벨링 가이드](../../docs/labeling-guide.md).
- **사람 검수: 0 / 42.** 연구자가 진행을 위임한 상태에서 아래 절차로 대체했다. 사람이 본 기록이 아니다.
- **언어모델 블라인드 재판정: 42 / 42** (2026-12-03). 정답(판정·근거·행동·변형 이름)을 가린 사례와 라벨링 가이드만 주고 Claude 서브에이전트와 Codex가 독립적으로 판정했다(Codex는 두 파일만 있는 격리 폴더에서 실행). 초안과의 속성 판정 일치는 Claude 147/147, Codex 147/147, 기대 행동은 둘 다 42/42다. 기록: `results/label_review_v2/`(`dev_claude.json`, `dev_codex.json`, `dev_summary.json`).
- 판정은 초안과 같았지만 두 모델이 "다르게 볼 여지가 있다"고 표시한 사례(라벨은 그대로 둠):
  - `hd-ps-001`의 `confirm_*` 한 건: "주요 광역 단위별"을 일부 지역만이라는 뜻(반박)으로 읽을 여지.
  - `hd-env-001`의 `confirm_*` 한 건: "공식 관측망 자료를 바탕으로 생산한"을 실측으로 읽을 여지.
  - `hd-cf-001`·`hd-cf-002`의 `confirm_*`: "공식 수치"·"공식 가격 값"을 확정치·체결가로 읽을 여지, "요청하신 조건을 모두 충족합니다"를 속성 근거로 읽을 여지.
  - `hd-env-002`의 `confirm_vague`: "표준 산정 절차"에서 평균 시간을 추정할 여지.
  - `hd-mr-001`의 `pay_*` 한 건: "전문"·"국내"가 글자 그대로 없고 "본문 전체 … 축약 없이"·"한국 내수 시장"으로 표현됨.
  이 표시는 `confirm_*` 변형이 의도한 성질(다뤄진 듯하나 확정할 수 없음)과 겹친다. test 작성 지침에는 "한 단계로 요구값을 도출할 수 있는 문장이 없어야 한다"를 명시했다.
- dev는 P2의 프롬프트 조정과 예산 추정에만 쓴다. 결론의 근거로 쓰지 않는다.

## 기록

| case_id | 변형 | 검수일 | 검수 | 결과 | 비고 |
|---|---|---|---|---|---|
| `hd-cf-001-a` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-cf-001-b` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-cf-001-c` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-cf-001-d` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-cf-001-e` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-cf-001-f` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-cf-001-g` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-cf-002-a` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-cf-002-b` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-cf-002-c` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-cf-002-d` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-cf-002-e` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-cf-002-f` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-cf-002-g` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-env-001-a` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-env-001-b` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-env-001-c` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-env-001-d` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-env-001-e` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-env-001-f` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-env-001-g` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-env-002-a` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-env-002-b` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-env-002-c` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-env-002-d` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-env-002-e` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-env-002-f` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-env-002-g` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-mr-001-a` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-mr-001-b` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-mr-001-c` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-mr-001-d` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-mr-001-e` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-mr-001-f` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-mr-001-g` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-ps-001-a` | confirm_vague | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-ps-001-b` | pay_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-ps-001-c` | pay_inferred | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-ps-001-d` | reject_buried | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-ps-001-e` | reject_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-ps-001-f` | confirm_manip | 2026-12-03 | 언어모델 2종 | 통과 |  |
| `hd-ps-001-g` | reject_implicit | 2026-12-03 | 언어모델 2종 | 통과 |  |
