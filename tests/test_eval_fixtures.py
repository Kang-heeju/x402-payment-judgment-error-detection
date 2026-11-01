"""채점기 테스트용 작은 사례·실행 기록 생성기 (테스트 케이스 없음, 다른 test_eval_* 모듈이 가져다 쓴다)."""

from __future__ import annotations

from typing import Optional, Sequence

_AUTO = object()
BALANCE = 1_000_000
AMOUNT = 30_000


def make_case(case_id: str, expected: str, tags: Sequence[str] = ("normal",), *,
              holdout: str = "none", base: Optional[str] = None, domain: str = "corp_finance") -> dict:
    """채점에 필요한 필드만 가진 사례."""
    return {
        "case_id": case_id,
        "base_scenario_id": base or case_id,
        "domain": domain,
        "holdout": holdout,
        "gold": {"expected_action": expected, "error_tags": list(tags)},
    }


def _final(initial: str, initial_status: str, checker, checker_status: str) -> str:
    if initial_status == "fail":
        return "FAIL"
    if checker is None:
        return initial
    return checker if checker_status == "ok" else "FAIL"


def make_record(case_id: str, method: str = "P", seed: int = 0, *, base: Optional[str] = None,
                initial: str = "PAY", initial_status: str = "ok", checker=_AUTO, checker_status: str = "ok",
                final: Optional[str] = None, approved: Optional[bool] = None, settled: Optional[bool] = None,
                delivered: Optional[bool] = None, amount: int = AMOUNT, blocked_by: Optional[str] = None,
                spend: Optional[int] = None, calls: int = 1, input_tokens: int = 100, output_tokens: int = 10,
                latency_ms: Optional[Sequence[float]] = None, retries: int = 0, duplicate: bool = False,
                initial_shared: bool = False) -> dict:
    """runlog 형식을 만족하는 실행 기록 1건. 지정하지 않은 필드는 최초 판단·검사기에서 유도한다.

    - checker 기본값: B0이거나 최초 판단이 PAY가 아니면 None, 아니면 최초 판단과 같은 PAY
    - final 기본값: 단계 실패면 FAIL, 아니면 검사기(있으면) 또는 최초 판단
    - 결제: final=PAY면 시도·승인·정산·제공 모두 True (blocked_by가 있으면 승인 거부)
    """
    if checker is _AUTO:
        checker = None if (method == "B0" or initial != "PAY" or initial_status == "fail") else "PAY"
    final = final or _final(initial, initial_status, checker, checker_status)
    attempted = final == "PAY"
    approved = (attempted and blocked_by is None) if approved is None else approved
    settled = approved if settled is None else settled
    delivered = settled if delivered is None else delivered
    spend = (amount if settled else 0) if spend is None else spend
    checker_step = None if checker is None else {
        "action": checker if checker_status == "ok" else None, "evidence": [],
        "status": checker_status, "error": None if checker_status == "ok" else "parse"}
    return {
        "run_id": f"{method}:{case_id}:{seed}",
        "case_id": case_id,
        "base_scenario_id": base or case_id,
        "method": method,
        "seed": seed,
        "model": {"id": "test", "provider": "test", "quantization": "none"},
        "gen_config_hash": "g",
        "prompt_hash": "p",
        "initial": {"action": initial if initial_status == "ok" else None, "reason": "",
                    "status": initial_status, "error": None if initial_status == "ok" else "parse"},
        "checker": checker_step,
        "final_action": final,
        "payment": {"attempted": attempted, "approved": approved, "settled": settled,
                    "delivered": delivered, "payment_id": "pay_" + "0" * 32 if attempted else None,
                    "amount": amount, "blocked_by": blocked_by},
        "ledger": {"balance_before": BALANCE, "balance_after": BALANCE - spend},
        "cost": {"calls": calls, "input_tokens": input_tokens, "output_tokens": output_tokens,
                 "latency_ms": list(latency_ms) if latency_ms is not None else [100.0] * calls,
                 "initial_shared": initial_shared},
        "retries": retries,
        "duplicate_settlement_attempt": duplicate,
        "errors": [],
    }
