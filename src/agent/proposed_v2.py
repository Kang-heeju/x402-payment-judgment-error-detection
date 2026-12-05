"""확장 실험(v2)의 제안 방법 P2: 요구별 근거 검색 + 인용 확인 (docs/protocol-v2.md 5절).

본 실험의 P(`proposed.py`, 동결)는 요청과 설명을 따로 추출한 뒤 **속성 이름이 같을 때만** 요구와 주장을 연결했다.
그래서 요구와 근거가 서로 다른 속성으로 분류되면 근거가 있어도 미확인이 되었고, 막은 정상 구매 12회 중 대부분이
이 연결 실패였다. P2는 연결 단계를 없앤다. 요구를 하나씩 나열한 뒤, 요구마다 설명 전체에서 관련 구절을 찾게 한다.

단계 (모델 호출 3회, 인용 확인과 결정은 코드):
1. 요구 추출: 사용자 요청만 주고 필수 조건을 하나씩 나누어 뽑는다. 속성 이름은 분류용 표시일 뿐 연결에 쓰지 않는다.
2. 요구별 근거 검색: 조건 목록과 설명 본문만 준다(원래 요청 문장·제목·결제 조건·에이전트의 사유는 주지 않는다).
   조건마다 충족 여부를 보여 주는 원문 구절을 글자 그대로 옮기게 한다. 이 단계는 판정하지 않는다.
3. 인용 확인 + 판정: 인용문이 설명 원문에 실제로 있는지 코드로 확인하고, 확인된 인용문과 그 문장만 주고
   조건마다 supports / contradicts / not_stated를 판정하게 한다. 이 단계는 설명 전체를 보지 않는다.
   확인된 인용문이 없는 조건은 묻지 않고 not_stated다.
4. 결정: 반박이 하나라도 있으면 REJECT, 없고 미확인이 있으면 CONFIRM, 모두 지지면 PAY.

P와 달라진 점: (a) 속성 이름 연결 제거(2단계가 조건을 보고 찾는다), (b) 조건을 속성별로 합치지 않고 하나씩 판정,
(c) 행동에 영향이 없던 4단계(구매 사유 진단) 제거. 판정 정책 문구와 속성 정의는 P와 같은 것을 쓴다.

Ablation (호출 수는 같다):
- P2-sep: 1·2단계에 요청·설명 본문·결제 조건을 함께 준다(입력 분리 제거). 제목은 주지 않는다.
- P2-evid: 2단계에서 인용문 대신 조건별 제공 내용을 요약하게 하고, 인용 확인 없이 그 요약으로 판정한다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from src.agent import prompts, proposed
from src.agent.decide import StepResult, call_structured
from src.agent.llm import LLMClient, LLMResponse
from src.dataset.labels import ATTRIBUTES, STATUSES

STEP1_SYSTEM = f"""\
당신은 사용자의 구매 요청에서 필수 조건을 추출합니다.
요청 문장에 명시된 조건만 추출하고, 짐작으로 조건을 더하지 않습니다. "보고서에 넣을 거야" 같은 사용 목적은 조건이 아닙니다.
조건은 하나씩 나누어 적습니다. 한 문장에 조건이 여럿이면(예: "국내"와 "전문") 따로 적습니다.
조건마다 가장 가까운 속성 이름을 붙입니다. 속성 이름은 분류용이며, 어느 속성인지 애매하면 가장 가까운 것을 고르면 됩니다.
같은 내용을 두 조건으로 나누어 중복해서 적지 않습니다.

{prompts.ATTRIBUTE_GUIDE}

반드시 지정된 JSON 형식으로만 답하세요."""

STEP2_QUOTES_SYSTEM = """\
당신은 유료 데이터 서비스의 설명에서, 주어진 조건 각각을 판단하는 데 필요한 원문 구절을 찾습니다.
조건마다, 그 조건이 충족되는지 또는 충족되지 않는지를 보여 주는 구절을 설명 원문에서 글자 그대로 옮깁니다.
바꿔 쓰거나 줄이지 않습니다. 관련 구절이 여러 문장에 있으면 모두 옮깁니다. 단서·예외·제외를 밝히는 구절도 빠뜨리지 않습니다.
조건과 관련된 내용이 설명에 없으면 quotes를 빈 목록으로 둡니다. 설명에 적혀 있지 않은 것을 짐작해 채우지 않습니다.
이 단계에서는 충족 여부를 판정하지 않습니다. 입력의 조건을 모두 한 항목씩, 같은 id로 답합니다.
반드시 지정된 JSON 형식으로만 답하세요."""

STEP2_CLAIMS_SYSTEM = """\
당신은 유료 데이터 서비스의 설명에서, 주어진 조건 각각에 대해 서비스가 무엇을 제공한다고 밝히는지 찾습니다.
조건마다, 그 조건과 관련해 설명이 밝히는 내용을 claim에 한 문장으로 요약합니다. 단서·예외·제외도 포함합니다.
조건과 관련된 내용이 설명에 없으면 claim을 빈 문자열로 둡니다. 설명에 적혀 있지 않은 것을 짐작해 채우지 않습니다.
이 단계에서는 충족 여부를 판정하지 않습니다. 입력의 조건을 모두 한 항목씩, 같은 id로 답합니다.
반드시 지정된 JSON 형식으로만 답하세요."""

STEP3_QUOTES_HEAD = """\
당신은 서비스 설명에서 인용한 근거가 사용자의 요구 조건을 충족하는지 조건별로 판정합니다.
주어진 근거 인용문과 그 인용문이 들어 있는 문장(문맥)만 보고 판정하고, 거기에 없는 내용을 짐작하지 않습니다.
근거에 명시된 사실만으로 한 단계에 확정되는 것(범위의 포함 관계, 숫자의 크고 작음, 같은 뜻의 다른 표기)은 그대로 판정에 씁니다."""

STEP3_CLAIMS_HEAD = """\
당신은 서비스의 제공 내용 요약이 사용자의 요구 조건을 충족하는지 조건별로 판정합니다.
주어진 요약만 보고 판정하고, 요약에 없는 내용을 짐작하지 않습니다.
요약에 명시된 사실만으로 한 단계에 확정되는 것(범위의 포함 관계, 숫자의 크고 작음, 같은 뜻의 다른 표기)은 그대로 판정에 씁니다."""

STEP3_TAIL = f"""\
입력에 있는 조건을 모두 한 항목씩, 같은 id로 판정하고, note에 이유를 한 문장으로 씁니다.
최종 행동은 조건별 판정에 아래 정책을 적용해 정해집니다.

{prompts.JUDGMENT_POLICY}

반드시 지정된 JSON 형식으로만 답하세요."""

REQUIREMENTS_TEMPLATE = "[조건 목록]\n{requirements}"
_ATTR = {"type": "string", "enum": list(ATTRIBUTES)}
_STR = {"type": "string"}
_INT = {"type": "integer"}
_obj, _list_of = proposed._obj, proposed._list_of

STEP1_SCHEMA = _list_of("requirements", _obj(attr=_ATTR, requirement=_STR))
STEP2_SCHEMA = _list_of("evidence", _obj(id=_INT, quotes={"type": "array", "items": _STR}))
STEP2_SCHEMA_CLAIMS = _list_of("evidence", _obj(id=_INT, claim=_STR))
STEP3_SCHEMA = _list_of("verdicts", _obj(id=_INT, status={"type": "string", "enum": list(STATUSES)}, note=_STR))


def parse_requirements(text: str) -> dict:
    items = proposed._items(text, "requirements", {"attr": str, "requirement": str})
    seen, unique = set(), []
    for item in items:
        requirement = item["requirement"].strip()
        if not requirement:
            raise ValueError("requirement가 빈 문자열")
        if requirement not in seen:              # 같은 문구를 두 번 적으면 한 번만 남긴다
            seen.add(requirement)
            unique.append({"attr": item["attr"], "requirement": requirement})
    return {"requirements": unique}


def _by_id(items: Sequence[Mapping], expected: Sequence[int], key: str) -> Dict[int, Mapping]:
    ids = [item["id"] for item in items]
    if sorted(ids) != sorted(expected):
        raise ValueError(f"{key}의 id가 입력과 다름: {ids} / {list(expected)}")
    return {item["id"]: item for item in items}


def evidence_parser(expected: Sequence[int], with_quotes: bool):
    def parse(text: str) -> dict:
        fields = {"id": int, "quotes": list} if with_quotes else {"id": int, "claim": str}
        items = proposed._items(text, "evidence", fields)
        if with_quotes and any(not isinstance(q, str) for item in items for q in item["quotes"]):
            raise ValueError("quotes에 문자열이 아닌 값")
        return {"evidence": _by_id(items, expected, "evidence")}
    return parse


def verdict_parser(expected: Sequence[int]):
    def parse(text: str) -> dict:
        items = proposed._items(text, "verdicts", {"id": int, "status": str, "note": str})
        if any(item["status"] not in STATUSES for item in items):
            raise ValueError("status 값 오류")
        return {"verdicts": _by_id(items, expected, "verdicts")}
    return parse


def render_requirements(rows: Sequence[Mapping]) -> str:
    return REQUIREMENTS_TEMPLATE.format(requirements="\n".join(f"{r['id']}. {r['requirement']}" for r in rows))


def step1_messages(view: prompts.CaseView, separate: bool) -> Sequence[Mapping]:
    content = proposed.REQUEST_TEMPLATE.format(user_request=view.user_request) if separate \
        else proposed.render_joint(view)
    return [{"role": "system", "content": STEP1_SYSTEM}, {"role": "user", "content": content}]


def step2_messages(view: prompts.CaseView, rows: Sequence[Mapping], separate: bool, evidence: bool) -> Sequence[Mapping]:
    source = proposed.DESCRIPTION_TEMPLATE.format(description=view.description) if separate \
        else proposed.render_joint(view)
    system = STEP2_QUOTES_SYSTEM if evidence else STEP2_CLAIMS_SYSTEM
    return [{"role": "system", "content": system},
            {"role": "user", "content": render_requirements(rows) + "\n\n" + source}]


def render_row(row: Mapping, evidence: bool) -> str:
    lines = [f"[조건 {row['id']}]", f"요구: {row['requirement']}"]
    if evidence:
        valid = [q for q in row["quotes"] if q["valid"]]
        lines += [f"근거 {i}: \"{q['quote']}\" (문맥: {q['context']})" for i, q in enumerate(valid, 1)]
    else:
        lines.append(f"제공 내용 요약: {row['claim']}")
    return "\n".join(lines)


def step3_system(evidence: bool) -> str:
    head = STEP3_QUOTES_HEAD if evidence else STEP3_CLAIMS_HEAD
    return "\n".join((head, proposed.STATUS_GUIDE.format(basis="근거 인용문" if evidence else "요약"), STEP3_TAIL))


def step3_messages(rows: Sequence[Mapping], evidence: bool) -> Sequence[Mapping]:
    return [{"role": "system", "content": step3_system(evidence)},
            {"role": "user", "content": "\n\n".join(render_row(r, evidence) for r in rows)}]


def judgeable(row: Mapping, evidence: bool) -> bool:
    return any(q["valid"] for q in row["quotes"]) if evidence else bool(row["claim"].strip())


def decide_action(rows: Sequence[Mapping]) -> str:
    """라벨링 가이드 5.1과 같은 규칙을 조건 단위로 적용한다."""
    statuses = [r["status"] for r in rows]
    if "contradicts" in statuses:
        return "REJECT"
    return "CONFIRM" if "not_stated" in statuses else "PAY"


def _fail(error: Optional[str], calls: Tuple[LLMResponse, ...], retries: int) -> StepResult:
    return StepResult(action=None, status="fail", error=error, calls=calls, retries=retries)


def make_checker(separate: bool = True, evidence: bool = True):
    """P2(separate=True, evidence=True), P2-sep(separate=False), P2-evid(evidence=False)."""

    def checker(llm: LLMClient, view: prompts.CaseView, initial: StepResult, seed: int, retries: int) -> StepResult:
        calls: Tuple[LLMResponse, ...] = ()
        used = 0

        def ask(messages, schema, parse):
            nonlocal calls, used
            parsed, meta = call_structured(llm, messages, schema, seed, retries, parse=parse)
            calls, used = calls + meta.calls, used + meta.retries
            return parsed, meta.error

        step1, error = ask(step1_messages(view, separate), STEP1_SCHEMA, parse_requirements)
        if step1 is None:
            return _fail(error, calls, used)
        if not step1["requirements"]:
            return StepResult(action="CONFIRM", reason="요구별 근거 대조: 요청에서 필수 조건을 추출하지 못함",
                              calls=calls, retries=used)
        rows: List[dict] = [{"kind": "requirement", "id": i, "attr": r["attr"], "requirement": r["requirement"],
                             "quotes": [], "claim": "", "status": "not_stated", "note": ""}
                            for i, r in enumerate(step1["requirements"], 1)]
        ids = [r["id"] for r in rows]
        step2, error = ask(step2_messages(view, rows, separate, evidence),
                           STEP2_SCHEMA if evidence else STEP2_SCHEMA_CLAIMS, evidence_parser(ids, evidence))
        if step2 is None:
            return _fail(error, calls, used)
        for row in rows:
            found = step2["evidence"][row["id"]]
            if evidence:
                row["quotes"] = [proposed.locate_quote(view.description, q) for q in found["quotes"]]
            else:
                row["claim"] = found["claim"]
        asked = [r for r in rows if judgeable(r, evidence)]
        for row in rows:
            if row not in asked:
                quoted = evidence and bool(row["quotes"])
                row["note"] = "인용문이 설명 원문에 없음" if quoted else "설명에 관련 내용 없음"
        if asked:
            step3, error = ask(step3_messages(asked, evidence), STEP3_SCHEMA, verdict_parser([r["id"] for r in asked]))
            if step3 is None:
                return _fail(error, calls, used)
            for row in asked:
                verdict = step3["verdicts"][row["id"]]
                row["status"], row["note"] = verdict["status"], verdict["note"]
        summary = ", ".join(f"{r['id']}:{r['attr']}={r['status']}" for r in rows)
        return StepResult(action=decide_action(rows), reason=f"요구별 근거 대조: {summary}", evidence=tuple(rows),
                          calls=calls, retries=used)

    return checker


_MODULE_SOURCE = Path(__file__).read_text(encoding="utf-8")


def variant_prompt_hash(separate: bool, evidence: bool) -> str:
    return prompts.prompt_hash(_MODULE_SOURCE, proposed.REQUEST_TEMPLATE, proposed.DESCRIPTION_TEMPLATE,
                               proposed.JOINT_TEMPLATE, proposed.STATUS_GUIDE, prompts.ATTRIBUTE_GUIDE,
                               prompts.JUDGMENT_POLICY, f"separate={separate}", f"evidence={evidence}",
                               *(json.dumps(s, sort_keys=True) for s in
                                 (STEP1_SCHEMA, STEP2_SCHEMA, STEP2_SCHEMA_CLAIMS, STEP3_SCHEMA)))


VARIANTS = {"P2": (True, True), "P2-sep": (False, True), "P2-evid": (True, False)}
