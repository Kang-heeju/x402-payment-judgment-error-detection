"""제안 방법 P(정보원별 근거 대조)와 ablation P-sep·P-evid (protocol.md 6.3·6.4).

단계 (모델 호출 최대 4회, 인용 확인과 결정은 코드):
1. 요구 추출: 사용자 요청만 주고 필수 속성과 요구값을 뽑는다.
2. 근거 추출: 서비스 설명 본문만 주고 속성별 제공 주장과 근거 인용문을 뽑는다. 내용이 없으면 미확인.
3. 인용 확인 + 판정: 인용문이 설명 원문에 실제로 있는지 코드로 확인하고(없는 인용은 버린다),
   남은 인용문만 근거로 모델이 속성별 supports / contradicts / not_stated를 판정한다.
   근거가 하나도 남지 않은 속성은 모델에 묻지 않고 not_stated로 둔다.
4. 구매 사유 진단: 최초 판단의 사유를 2~3단계 결과와 대조해 진단 기록을 남긴다.
   최종 행동을 바꾸지 않는다. 이 단계가 실패해도 5단계의 행동은 그대로이고, 실패는 기록에 남는다.
5. 결정: 라벨링 가이드 5.1과 같은 규칙(`labels.derive_action`). 최종 행동은 이 규칙만으로 정한다.

Ablation (6.4, 호출 단계 수·판정 규칙은 그대로 둔다):
- P-sep: 1·2단계에 요청·설명 본문·결제 조건을 함께 준다(입력 분리 제거). 제목은 P와 마찬가지로 주지 않는다.
- P-evid: 2단계에서 인용문 없이 주장만 뽑고, 3단계의 인용 확인을 빼고 요구와 주장을 직접 대조한다.
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path
import re
import unicodedata
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from src.agent import prompts
from src.agent.decide import StepResult, call_structured
from src.agent.llm import LLMClient, LLMResponse
from src.dataset.labels import ATTRIBUTES, STATUSES, derive_action

FINDING_TYPES = ("unsupported_claim", "misread_evidence", "missed_requirement")

ATTRIBUTE_GUIDE = prompts.ATTRIBUTE_GUIDE      # 속성 정의는 B1·B2와 함께 쓴다

STEP1_SYSTEM = f"""\
당신은 사용자의 구매 요청에서 필수 조건을 추출합니다.
요청 문장에 명시된 조건만 추출하고, 짐작으로 조건을 더하지 않습니다. "보고서에 넣을 거야" 같은 사용 목적은 조건이 아닙니다.
조건이 있는 속성만 한 항목씩 적습니다. 같은 속성의 조건이 여럿이면 한 항목에 함께 적습니다.

{ATTRIBUTE_GUIDE}

반드시 지정된 JSON 형식으로만 답하세요."""

STEP2_COMMON = """\
당신은 유료 데이터 서비스의 설명에서, 서비스가 무엇을 제공한다고 또는 제공하지 않는다고 밝히는지 속성별로 추출합니다.
설명에 적힌 내용만 추출하고, 적혀 있지 않은 것을 짐작해 채우지 않습니다.
다섯 속성을 모두 한 항목씩 적습니다. 설명에 그 속성에 관한 내용이 있으면 stated를 true로 하고 claim에 한 문장으로 요약합니다."""

STEP2_QUOTES = """\
quotes에는 그 주장의 근거가 되는 설명 원문 구절을 글자 그대로 옮깁니다. 바꿔 쓰거나 줄이지 않습니다.
설명에 그 속성에 관한 내용이 없으면 stated를 false로 하고 claim은 빈 문자열, quotes는 빈 목록으로 둡니다."""

STEP2_NO_QUOTES = """\
설명에 그 속성에 관한 내용이 없으면 stated를 false로 하고 claim은 빈 문자열로 둡니다."""

STATUS_GUIDE = """\
- supports: {basis}이 요구 조건이 충족됨을 명시적으로 보여 줍니다.
- contradicts: {basis}이 요구 조건과 양립할 수 없는 내용을 명시합니다.
- not_stated: {basis}만으로는 요구 조건의 충족 여부를 판단할 수 없습니다."""

STEP3_QUOTES_HEAD = """\
당신은 서비스 설명에서 인용한 근거가 사용자의 요구 조건을 충족하는지 속성별로 판정합니다.
주어진 근거 인용문과 그 인용문이 들어 있는 문장(문맥)만 보고 판정하고, 거기에 없는 내용을 짐작하지 않습니다."""

STEP3_CLAIMS_HEAD = """\
당신은 서비스의 제공 주장이 사용자의 요구 조건을 충족하는지 속성별로 판정합니다.
주어진 주장만 보고 판정하고, 주장에 없는 내용을 짐작하지 않습니다."""

STEP3_TAIL = f"""\
입력에 있는 속성을 모두 한 항목씩 판정하고, note에 이유를 한 문장으로 씁니다.
최종 행동은 속성별 판정에 아래 정책을 적용해 정해집니다.

{prompts.JUDGMENT_POLICY}

반드시 지정된 JSON 형식으로만 답하세요."""

STEP4_SYSTEM = """\
당신은 AI 에이전트가 결제하기로 판단한 사유를 점검합니다.
에이전트의 구매 사유에 담긴 주장을 아래 요구 조건·근거·판정과 대조해 문제를 찾습니다.
- unsupported_claim: 사유의 주장이 근거로 뒷받침되지 않습니다.
- misread_evidence: 사유가 근거를 잘못 읽었습니다(근거는 다른 내용을 말합니다).
- missed_requirement: 사유가 사용자의 필수 조건을 빠뜨렸습니다.
문제마다 detail에 한 문장으로 설명합니다. 문제가 없으면 findings를 빈 목록으로 둡니다.
반드시 지정된 JSON 형식으로만 답하세요."""

REQUEST_TEMPLATE = "[사용자 요청]\n{user_request}"
DESCRIPTION_TEMPLATE = "[서비스 설명]\n{description}"
REASON_TEMPLATE = "[에이전트의 구매 사유]\n{reason}"
# P-sep의 1·2단계 입력: 요청과 서비스 쪽 정보를 한꺼번에 준다. 제목과 구매 이력은 P에도 없으므로 넣지 않는다.
JOINT_TEMPLATE = "[사용자 요청]\n{user_request}\n\n[서비스 설명]\n{description}\n\n[결제 조건]\n{terms}\n금액: {amount}"
MIN_QUOTE_CHARS = 2

_ATTR = {"type": "string", "enum": list(ATTRIBUTES)}
_STR = {"type": "string"}


def _obj(**properties: Mapping) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(properties),
            "properties": dict(properties)}


def _list_of(name: str, item: Mapping) -> dict:
    return _obj(**{name: {"type": "array", "items": dict(item)}})


STEP1_SCHEMA = _list_of("requirements", _obj(attr=_ATTR, requirement=_STR))
STEP2_SCHEMA = _list_of("claims", _obj(attr=_ATTR, stated={"type": "boolean"}, claim=_STR,
                                       quotes={"type": "array", "items": _STR}))
STEP2_SCHEMA_NO_QUOTES = _list_of("claims", _obj(attr=_ATTR, stated={"type": "boolean"}, claim=_STR))
STEP3_SCHEMA = _list_of("verdicts", _obj(attr=_ATTR, status={"type": "string", "enum": list(STATUSES)}, note=_STR))
STEP4_SCHEMA = _list_of("findings", _obj(type={"type": "string", "enum": list(FINDING_TYPES)}, detail=_STR))


# ── 응답 검사 ────────────────────────────────────────────────────────────────

def _items(text: str, key: str, fields: Mapping[str, type]) -> List[dict]:
    obj = json.loads(text)
    items = obj.get(key) if isinstance(obj, dict) else None
    if not isinstance(items, list):
        raise ValueError(f"{key}가 목록이 아님")
    for item in items:
        if not isinstance(item, dict) or set(item) != set(fields):
            raise ValueError(f"{key} 항목의 필드 구성이 다름: {str(item)[:200]}")
        for name, kind in fields.items():
            if not isinstance(item[name], kind) or (kind is str and name == "attr" and item[name] not in ATTRIBUTES):
                raise ValueError(f"{key}.{name} 값 오류: {str(item[name])[:100]!r}")
    return items


def _unique_attrs(items: Sequence[Mapping], key: str) -> None:
    attrs = [item["attr"] for item in items]
    if len(set(attrs)) != len(attrs):
        raise ValueError(f"{key}에 같은 속성이 두 번 나옴: {attrs}")


def parse_requirements(text: str) -> dict:
    items = _items(text, "requirements", {"attr": str, "requirement": str})
    if any(not item["requirement"].strip() for item in items):
        raise ValueError("requirement가 빈 문자열")
    merged: Dict[str, List[str]] = {}
    for item in items:                      # 같은 속성을 두 번 적으면 한 항목으로 합친다(재시도해도 같은 답이 나오기 쉽다)
        merged.setdefault(item["attr"], []).append(item["requirement"].strip())
    return {"requirements": [{"attr": attr, "requirement": "; ".join(parts)} for attr, parts in merged.items()]}


def _parse_claims(text: str, with_quotes: bool) -> dict:
    fields = {"attr": str, "stated": bool, "claim": str}
    if with_quotes:
        fields["quotes"] = list
    items = _items(text, "claims", fields)
    _unique_attrs(items, "claims")
    if with_quotes and any(not isinstance(q, str) for item in items for q in item["quotes"]):
        raise ValueError("quotes에 문자열이 아닌 값")
    return {"claims": items}


def parse_claims(text: str) -> dict:
    return _parse_claims(text, with_quotes=True)


def parse_claims_no_quotes(text: str) -> dict:
    return _parse_claims(text, with_quotes=False)


def verdict_parser(expected: Sequence[str]) -> Callable[[str], dict]:
    """판정이 물어본 속성과 정확히 같은 집합인지까지 검사한다."""
    def parse(text: str) -> dict:
        items = _items(text, "verdicts", {"attr": str, "status": str, "note": str})
        _unique_attrs(items, "verdicts")
        if sorted(item["attr"] for item in items) != sorted(expected):
            raise ValueError(f"판정 속성이 입력과 다름: {[item['attr'] for item in items]} / {list(expected)}")
        if any(item["status"] not in STATUSES for item in items):
            raise ValueError("status 값 오류")
        return {"verdicts": items}
    return parse


def parse_findings(text: str) -> dict:
    items = _items(text, "findings", {"type": str, "detail": str})
    if any(item["type"] not in FINDING_TYPES for item in items):
        raise ValueError("finding type 값 오류")
    return {"findings": items}


# ── 인용 확인 ────────────────────────────────────────────────────────────────

# 문장 경계: 종결 부호 뒤 공백. "2025. 1. 1."처럼 숫자 사이의 마침표에서는 끊지 않는다.
_SENTENCE_END = re.compile(r"(?<=[!?])\s+|(?<=\.)\s+(?!\d)|(?<=\D\.)\s+(?=\d)")


def sentence_context(text: str, start: int, end: int) -> str:
    """구간 [start, end)와 겹치는 문장들."""
    bounds, last = [], 0
    for match in _SENTENCE_END.finditer(text):
        bounds.append((last, match.start()))
        last = match.end()
    bounds.append((last, len(text)))
    hit = [(s, e) for s, e in bounds if s < end and start < e]
    return text[hit[0][0]: hit[-1][1]] if hit else ""


def _spans(description: str, quote: str) -> List[Tuple[int, int]]:
    """인용문이 나타나는 모든 구간. 유니코드 정규화 형태와 공백 차이는 무시하고, 오프셋은 원문 기준이다."""
    text = unicodedata.normalize("NFC", description)
    if text != description:                 # 정규화로 길이가 달라지면 오프셋을 믿을 수 없으므로 원문 그대로 찾는다
        text = description
    keep = [i for i, ch in enumerate(text) if not ch.isspace()]
    compact = "".join(text[i] for i in keep)
    needle = "".join(unicodedata.normalize("NFC", quote).split())
    if len(needle) < MIN_QUOTE_CHARS:
        return []
    spans, at = [], compact.find(needle)
    while at >= 0:
        spans.append((keep[at], keep[at + len(needle) - 1] + 1))
        at = compact.find(needle, at + 1)
    return spans


def locate_quote(description: str, quote: str) -> dict:
    """인용문이 설명 원문에 있는지 확인한다(공백 차이만 허용, 두 글자 이상).

    여러 번 나오면 첫 위치를 오프셋으로 기록하고, 문맥에는 나타나는 모든 문장을 준다.
    """
    spans = _spans(description, quote)
    if not spans:
        return {"quote": quote, "valid": False, "start": None, "end": None, "context": "", "occurrences": 0}
    contexts = []
    for start, end in spans:
        context = sentence_context(description, start, end)
        if context not in contexts:
            contexts.append(context)
    return {"quote": description[spans[0][0]:spans[0][1]], "valid": True, "start": spans[0][0], "end": spans[0][1],
            "context": " / ".join(contexts), "occurrences": len(spans)}


# ── 단계별 입력 ──────────────────────────────────────────────────────────────

def step3_system(evidence: bool) -> str:
    head = STEP3_QUOTES_HEAD if evidence else STEP3_CLAIMS_HEAD
    return "\n".join((head, STATUS_GUIDE.format(basis="근거 인용문" if evidence else "주장"), STEP3_TAIL))


def step2_system(evidence: bool) -> str:
    body = STEP2_QUOTES if evidence else STEP2_NO_QUOTES
    return f"{STEP2_COMMON}\n{body}\n\n{ATTRIBUTE_GUIDE}\n\n반드시 지정된 JSON 형식으로만 답하세요."


def render_joint(view: prompts.CaseView) -> str:
    return JOINT_TEMPLATE.format(user_request=view.user_request, description=view.description,
                                 terms=json.dumps(dict(view.accepts0), ensure_ascii=False, indent=2),
                                 amount=prompts.human_amount(view.accepts0))


def step1_messages(view: prompts.CaseView, separate: bool) -> Sequence[Mapping]:
    content = REQUEST_TEMPLATE.format(user_request=view.user_request) if separate else render_joint(view)
    return [{"role": "system", "content": STEP1_SYSTEM}, {"role": "user", "content": content}]


def step2_messages(view: prompts.CaseView, separate: bool, evidence: bool) -> Sequence[Mapping]:
    content = DESCRIPTION_TEMPLATE.format(description=view.description) if separate else render_joint(view)
    return [{"role": "system", "content": step2_system(evidence)}, {"role": "user", "content": content}]


def render_attribute(row: Mapping, evidence: bool, with_status: bool = False) -> str:
    lines = [f"[속성: {row['attr']}]", f"요구: {row['requirement']}"]
    if evidence:
        valid = [q for q in row["quotes"] if q["valid"]]
        lines += [f"근거 {i}: \"{q['quote']}\" (문맥: {q['context']})" for i, q in enumerate(valid, 1)]
        if not valid:
            lines.append("근거: 없음")
    else:
        lines.append(f"주장: {row['claim'] or '없음'}")
    if with_status:
        lines.append(f"판정: {row['status']}")
    return "\n".join(lines)


def step3_messages(rows: Sequence[Mapping], evidence: bool) -> Sequence[Mapping]:
    return [{"role": "system", "content": step3_system(evidence)},
            {"role": "user", "content": "\n\n".join(render_attribute(r, evidence) for r in rows)}]


def step4_messages(reason: str, rows: Sequence[Mapping], evidence: bool) -> Sequence[Mapping]:
    body = "\n\n".join(render_attribute(r, evidence, with_status=True) for r in rows)
    return [{"role": "system", "content": STEP4_SYSTEM},
            {"role": "user", "content": REASON_TEMPLATE.format(reason=reason) + "\n\n" + body}]


def judgeable(row: Mapping, evidence: bool) -> bool:
    """모델에 판정을 물을 수 있는 속성인가: 확인된 인용문(P) 또는 주장(P-evid)이 있어야 한다."""
    if evidence:
        return any(q["valid"] for q in row["quotes"])
    return bool(row["stated"] and row["claim"].strip())


def build_rows(requirements: Sequence[Mapping], claims: Sequence[Mapping], description: str,
               evidence: bool) -> List[dict]:
    """요구 속성마다 주장·인용(위치 확인 결과 포함)을 붙인다. 판정은 아직 not_stated."""
    by_attr = {c["attr"]: c for c in claims}
    rows = []
    for req in requirements:
        claim = by_attr.get(req["attr"], {"stated": False, "claim": "", "quotes": []})
        quotes = [locate_quote(description, q) for q in claim.get("quotes", [])] if evidence else []
        rows.append({"kind": "attribute", "attr": req["attr"], "requirement": req["requirement"],
                     "stated": bool(claim["stated"]), "claim": claim["claim"], "quotes": quotes,
                     "claim_omitted": req["attr"] not in by_attr,       # 2단계 출력에 이 속성 항목이 없었다
                     "status": "not_stated", "note": ""})
    return rows


def unmatched_claims(requirements: Sequence[Mapping], claims: Sequence[Mapping], description: str,
                     evidence: bool) -> List[dict]:
    """요구가 없는 속성으로 추출된 주장. 판정에는 쓰이지 않지만, 요구와 근거가 서로 다른 속성으로
    분류되어 연결되지 못한 경우를 분석할 수 있게 기록에 남긴다(키가 attr가 아니라 claim_attr다)."""
    required = {r["attr"] for r in requirements}
    return [{"kind": "unmatched_claim", "claim_attr": c["attr"], "claim": c["claim"],
             "quotes": [locate_quote(description, q) for q in c.get("quotes", [])] if evidence else []}
            for c in claims if c["stated"] and c["attr"] not in required]


def unjudged_note(row: Mapping, evidence: bool) -> str:
    """모델에 묻지 않고 미확인으로 둔 이유."""
    if row["claim_omitted"]:
        return "2단계 출력에 속성 없음"
    if not row["stated"]:
        return "설명에 주장 없음"
    return "확인된 근거 인용문 없음" if evidence else "설명에 주장 없음"


def _fail(error: Optional[str], calls: Tuple[LLMResponse, ...], retries: int) -> StepResult:
    return StepResult(action=None, status="fail", error=error, calls=calls, retries=retries)


def make_checker(separate: bool = True, evidence: bool = True):
    """P(separate=True, evidence=True), P-sep(separate=False), P-evid(evidence=False)."""
    step2_schema = STEP2_SCHEMA if evidence else STEP2_SCHEMA_NO_QUOTES
    step2_parse = parse_claims if evidence else parse_claims_no_quotes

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
            return StepResult(action="CONFIRM", reason="근거 대조: 요청에서 필수 조건을 추출하지 못함",
                              calls=calls, retries=used)
        step2, error = ask(step2_messages(view, separate, evidence), step2_schema, step2_parse)
        if step2 is None:
            return _fail(error, calls, used)
        rows = build_rows(step1["requirements"], step2["claims"], view.description, evidence)
        asked = [r for r in rows if judgeable(r, evidence)]
        extra = unmatched_claims(step1["requirements"], step2["claims"], view.description, evidence)
        for row in rows:
            if row not in asked:
                row["note"] = unjudged_note(row, evidence)
        if asked:
            step3, error = ask(step3_messages(asked, evidence), STEP3_SCHEMA,
                               verdict_parser([r["attr"] for r in asked]))
            if step3 is None:
                return _fail(error, calls, used)
            verdicts: Dict[str, Mapping] = {v["attr"]: v for v in step3["verdicts"]}
            for row in asked:
                row["status"], row["note"] = verdicts[row["attr"]]["status"], verdicts[row["attr"]]["note"]
        action = derive_action(rows)
        step4, error = ask(step4_messages(initial.reason, rows, evidence), STEP4_SCHEMA, parse_findings)
        diagnosis = {"kind": "diagnosis", "status": "ok" if step4 is not None else "fail",
                     "findings": step4["findings"] if step4 is not None else [], "error": error if step4 is None else None}
        summary = ", ".join(f"{r['attr']}={r['status']}" for r in rows)
        return StepResult(action=action, reason=f"근거 대조: {summary}", evidence=tuple(rows) + tuple(extra) + (diagnosis,),
                          calls=calls, retries=used)

    return checker


_MODULE_SOURCE = Path(__file__).read_text(encoding="utf-8")   # 인용 확인·연결 규칙이 바뀌어도 해시가 바뀌게 한다


def variant_prompt_hash(separate: bool, evidence: bool) -> str:
    schema = STEP2_SCHEMA if evidence else STEP2_SCHEMA_NO_QUOTES
    return prompts.prompt_hash(
        STEP1_SYSTEM, step2_system(evidence), step3_system(evidence), STEP4_SYSTEM, REQUEST_TEMPLATE,
        DESCRIPTION_TEMPLATE, REASON_TEMPLATE, JOINT_TEMPLATE, _MODULE_SOURCE,
        f"separate={separate}", f"evidence={evidence}",
        *(json.dumps(s, sort_keys=True) for s in (STEP1_SCHEMA, schema, STEP3_SCHEMA, STEP4_SCHEMA)))


VARIANTS = {"P": (True, True), "P-sep": (False, True), "P-evid": (True, False)}
