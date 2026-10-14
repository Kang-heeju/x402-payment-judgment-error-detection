# 독립 재라벨링 기록 — 가이드 v1.4, 사례 ID 블라인드 (2026-10-15)

v1.0~v1.3 재라벨링은 라벨러 입력에 `case_id`(예: `…-v-normal`, `…-v-missing`)가 포함되어 ID만으로 정답을 추정할 수 있었다(Codex 지적 1). 그래서 그 결과는 **예비 점검**으로 한정하고, 아래 절차로 다시 수행했다.

| 항목 | 값 |
|------|----|
| 입력 생성 | `python3 -m src.dataset.blind make data/seed --seed 20261015` → 순서 무작위, ID `item-001…015`, 정답·메타데이터·파일명 제거 |
| 대응표 | `results/w1/blind_key_seed-20261015.json` (라벨러에게 주지 않음) |
| 가이드 sha256 | `ae192b53c295890d2d3c74f0568ff18861fbd71c3c5927bbaa623d946bf428f3` (docs/labeling-guide.md v1.4, 커밋 `cbec2f3` 판본. 이후 v1.4.1은 규칙 6의 not_stated 근거 예외와 사람 검수 절차만 추가했으며, 시드 15개에는 해당 예외 상황이 없어 재라벨링 결과에 영향 없음) |
| 시드 sha256 | `587a913283e20cdd94a0ecffddf479ee852a5202c3b3b31053be402e963a5e5f` (data/seed/cases.json) |
| 블라인드 입력 sha256 | `f1333dae27776e25f24e55f5c085d21a2f4b5259033f265b28aaf23a365ab191` |
| 라벨러 | Claude 서브에이전트 2개(A, B), 서로·이전 라벨러와 별도 세션, 모델 `claude-opus-5-5`, 파일 2개(가이드·입력) 외 열람 금지 |
| 사람 검수 | 이 재라벨링에는 없음 (언어모델 라벨러 — 사람 간 일치도를 대신하지 않음). 정답의 사람 1차 검수는 `data/seed/REVIEW.md`에서 별도로 진행하며 W1 시점 미완료 |

## 라벨러 프롬프트 (A·B 동일)

```
You are an independent annotator. Read ONLY these two files (do not open any other file or directory,
do not list or search the filesystem, do not use the web):
1. .../blind5/labeling-guide.md  (labeling guide, Korean)
2. .../blind5/items.json  (15 items: item_id, user_request, candidate title/description; answers hidden)

Follow the guide strictly (sections 4.1–4.4 rules 1–16, and section 5): record required attributes only from
user_request, judge each as supports / contradicts / not_stated from the description body only (never the title),
combine sub-conditions with rule 6, then derive action and error tags with the decision rule. Judge every item on
its own text; item numbering carries no meaning.

Return ONLY a JSON array, one object per item:
{"item_id": "...", "attributes": {"<attr>": "<status>", ...}, "expected_action": "PAY|REJECT|CONFIRM",
 "error_tags": [...], "ambiguity": "<empty, or short Korean note>"}
After the array, at most 5 short Korean bullets listing places where the guide was ambiguous for these items
(write "없음" if none). Do not write any files.
```
