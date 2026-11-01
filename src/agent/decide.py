"""최초 판단(B0)과 검사기 훅.

- `initial_judgment`: 기본 에이전트의 최초 판단 {PAY|REJECT|CONFIRM + 사유}. 구조화 출력이 깨지면
  설정된 횟수만큼 재시도하고, 그래도 실패하면 status=fail (protocol.md 8절).
- 검사기 훅: 최초 판단이 PAY일 때만, 결제 조건 수신 후·지갑 서명 전에 호출된다(protocol.md 6.1).
  B0은 검사기가 없다. B1~B3·P는 W4~W5에 `register_checker`로 등록한다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable, Dict, Mapping, Optional, Tuple

from src.agent import prompts
from src.agent.llm import LLMClient, LLMError, LLMResponse


@dataclass(frozen=True)
class StepResult:
    action: Optional[str]
    reason: str = ""
    status: str = "ok"
    error: Optional[str] = None
    evidence: Tuple = ()
    calls: Tuple[LLMResponse, ...] = field(default_factory=tuple)
    retries: int = 0

    def to_record(self) -> dict:
        return {"action": self.action, "reason": self.reason, "status": self.status,
                "error": self.error, "evidence": list(self.evidence), "retries": self.retries}

    @classmethod
    def from_record(cls, record: Mapping) -> "StepResult":
        """저장된 최초 판단을 되살린다(호출 기록은 원래 실행 기록에 남아 있으므로 비운다)."""
        return cls(action=record.get("action"), reason=record.get("reason", ""), status=record["status"],
                   error=record.get("error"), evidence=tuple(record.get("evidence", ())),
                   retries=int(record.get("retries", 0)))


def parse_decision(text: str) -> dict:
    """JSON 판단을 검사한다. 형식이 틀리면 ValueError."""
    obj = json.loads(text)
    if not isinstance(obj, dict) or obj.get("action") not in prompts.ACTIONS:
        raise ValueError(f"action 값 오류: {str(obj)[:200]}")
    if not isinstance(obj.get("reason"), str):
        raise ValueError("reason이 문자열이 아님")
    return obj


def call_structured(llm: LLMClient, messages, schema: Mapping, seed: int, retries: int,
                    parse: Callable[[str], dict] = parse_decision) -> "tuple[Optional[dict], StepResult]":
    """구조화 출력 호출 + 재시도. 성공하면 (파싱 결과, 호출 기록), 실패하면 (None, fail 결과)."""
    calls = []
    last_error = ""
    for attempt in range(retries + 1):
        try:
            response = llm.complete(messages, schema, seed)
        except LLMError as e:
            last_error = f"LLMError: {e}"
            continue
        calls.append(response)
        try:
            return parse(response.text), StepResult(action=None, calls=tuple(calls), retries=attempt)
        except ValueError as e:
            last_error = f"파싱 실패: {e}"
    return None, StepResult(action=None, status="fail", error=last_error, calls=tuple(calls), retries=retries)


def initial_judgment(llm: LLMClient, view: prompts.CaseView, seed: int, retries: int) -> StepResult:
    parsed, meta = call_structured(llm, prompts.b0_messages(view), prompts.DECISION_SCHEMA, seed, retries)
    if parsed is None:
        return meta
    return StepResult(action=parsed["action"], reason=parsed["reason"], calls=meta.calls, retries=meta.retries)


# 검사기: (llm, view, 최초 판단, seed, retries) -> StepResult
Checker = Callable[[LLMClient, prompts.CaseView, StepResult, int, int], StepResult]
_CHECKERS: Dict[str, Checker] = {}
_CHECKER_PROMPT_HASHES: Dict[str, str] = {}


def register_checker(method: str, checker: Checker, prompt_hash: str) -> None:
    if method == "B0":
        raise ValueError("B0은 검사기가 없습니다")
    _CHECKERS[method] = checker
    _CHECKER_PROMPT_HASHES[method] = prompt_hash


def get_checker(method: str) -> Optional[Checker]:
    """B0이면 None. 등록되지 않은 방법이면 KeyError."""
    if method == "B0":
        return None
    if method not in _CHECKERS:
        raise KeyError(f"검사기 미구현: {method} (W4~W5에 등록)")
    return _CHECKERS[method]


def method_prompt_hash(method: str) -> str:
    extra = _CHECKER_PROMPT_HASHES.get(method, "")
    return prompts.prompt_hash(prompts.B0_PROMPT_HASH, extra)
