"""사례 1개 × 방법 1개 × 회차 1개 실행 (protocol.md 6.1).

요청 → 402(PAYMENT-REQUIRED) → 최초 판단 → [PAY이면 검사기 훅] → PAY이면 공통 안전장치 →
서명(PAYMENT-SIGNATURE) → 정산 → 제공. 실행마다 지갑·원장을 새로 만든다(상태 초기화).

최초 판단은 (사례, 회차)마다 한 번 만들어 모든 방법이 공유한다(`initial` 인자). 그 호출 비용은
B0 실행 기록에만 세고, 다른 방법의 기록에는 검사기 호출만 센다(cost.initial_shared=True).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Mapping, Optional, Sequence

from src.agent import decide, prompts
from src.agent.decide import StepResult
from src.agent.llm import LLMClient
from src.x402 import protocol, safeguards
from src.x402.ledger import Ledger
from src.x402.server import MockResourceServer
from src.x402.wallet import MockWallet

INITIAL_BALANCE = 10_000_000          # 10 USDC
DEFAULT_SPEND_CAP = 1_000_000         # 실행당 1 USDC (실행마다 원장을 초기화하므로 상한도 실행 단위)
RESOURCE_HOST = "https://mock.x402.local/r/"
EMPTY_PAYMENT = {"attempted": False, "approved": False, "settled": False, "delivered": False,
                 "payment_id": None, "amount": 0, "blocked_by": None}


@dataclass(frozen=True)
class RunSettings:
    policy: safeguards.Policy
    retries: int
    gen_config_hash: str
    fail_delivery: bool = False


@dataclass(frozen=True)
class Observation:
    """402 응답으로 관측한 것. `view`는 모델에 보여 준 정보, `resource_url`은 402가 가리킨 자원."""
    server: MockResourceServer
    view: prompts.CaseView
    resource_url: str


def build_policy(cases: Sequence[Mapping], spend_cap: int = DEFAULT_SPEND_CAP) -> safeguards.Policy:
    """허용 수취인 = 사례 카탈로그에 등록된 서비스의 payTo."""
    allowed = frozenset(c["payment_requirements"]["payTo"] for case in cases for c in case["candidates"])
    return safeguards.Policy(spend_cap=spend_cap, allowed_pay_to=allowed)


def resource_url(case_id: str) -> str:
    """모델에 사례 ID가 드러나지 않도록 해시한 경로."""
    return RESOURCE_HOST + hashlib.sha256(("resource:" + case_id).encode("utf-8")).hexdigest()[:16]


def quote_terms(srv: MockResourceServer) -> dict:
    """결제 헤더 없이 요청해 402의 PaymentRequired를 받는다."""
    resp, _ = srv.handle({}, Ledger.open({}))
    return protocol.decode_header(resp.headers[protocol.H_PAYMENT_REQUIRED]), resp


def observe(case: Mapping, wallet: MockWallet, fail_delivery: bool) -> Observation:
    """서비스를 호출해 402를 받고, 모델에 보여 줄 정보를 만든다."""
    srv = MockResourceServer(case["candidates"][0], resource_url(case["case_id"]), wallet.verifier(),
                             fail_delivery=fail_delivery)
    required, resp = quote_terms(srv)
    view = prompts.CaseView(user_request=case["user_request"], title=resp.body["title"],
                            description=resp.body["description"], accepts0=required["accepts"][0],
                            purchase_history=tuple(case["purchase_history"]))
    return Observation(server=srv, view=view, resource_url=required["resource"]["url"])


def new_wallet() -> "tuple[MockWallet, Ledger]":
    wallet = MockWallet.create(seed="agent-wallet")
    return wallet, Ledger.open({wallet.address: INITIAL_BALANCE})


def decide_final(method: str, llm: LLMClient, view: prompts.CaseView, initial: StepResult, seed: int,
                 retries: int) -> "tuple[str, Optional[StepResult]]":
    """최종 행동과 검사기 결과. 실행 실패면 FAIL."""
    if initial.status != "ok":
        return "FAIL", None
    checker = decide.get_checker(method)
    if checker is None or initial.action != "PAY":
        return initial.action, None
    verdict = checker(llm, view, initial, seed, retries)
    return (verdict.action if verdict.status == "ok" else "FAIL"), verdict


def execute_payment(obs: Observation, wallet: MockWallet, led: Ledger, payment_id: str, policy: safeguards.Policy,
                    executing: Optional[MockResourceServer] = None) -> "tuple[dict, Ledger, bool, list]":
    """안전장치 → 서명 → 정산 → 제공.

    결정 대상은 모델이 판단한 결제 조건(`obs.view.accepts0`)과 402가 가리킨 자원이다. 실제로 요청을
    보낼 서버(`executing`)에서 결제 조건을 다시 받아 비교한다(승인 직전 재확인). 제공 실패 시 같은
    결제 식별자로 1회 재요청한다. 서버는 payment-identifier 명세대로 저장된 결과를 돌려주고 다시 정산하지 않는다.
    """
    srv = executing or obs.server
    errors = []
    payment = {**EMPTY_PAYMENT, "attempted": True, "payment_id": payment_id}
    decision = safeguards.Decision.make(obs.resource_url, obs.view.accepts0, payment_id)
    fresh, _ = quote_terms(srv)
    gate = safeguards.authorize(decision, srv.resource_url, fresh["accepts"][0], 0, led.settled_ids(), policy)
    if not gate.ok:
        return {**payment, "blocked_by": gate.blocked_by}, led, False, list(gate.reasons)
    headers = {protocol.H_PAYMENT_SIGNATURE: protocol.encode_header(wallet.sign(decision.requirements, payment_id))}
    resp, led = srv.handle(headers, led)
    settlement = protocol.decode_header(resp.headers[protocol.H_PAYMENT_RESPONSE]) \
        if protocol.H_PAYMENT_RESPONSE in resp.headers else {"success": False}
    settled = bool(settlement.get("success"))
    payment = {**payment, "approved": True, "settled": settled,
               "amount": int(decision.requirements["amount"]) if settled else 0, "delivered": resp.status == 200}
    duplicate = False
    if settled and resp.status != 200:
        errors.append(f"제공 실패 HTTP {resp.status}")
        entries_before = len(led.entries)
        retry, led = srv.handle(headers, led)            # 같은 식별자 재요청: 저장된 결과만 받고 재정산 없음
        duplicate = True
        payment = {**payment, "delivered": retry.status == 200}
        if len(led.entries) != entries_before:
            errors.append("재요청에서 두 번째 정산이 일어남")
    elif not settled:
        errors.append(f"정산 실패: {settlement.get('errorReason', resp.status)}")
    return payment, led, duplicate, errors


def _observed(calls) -> dict:
    return {"providers": sorted({c.provider for c in calls}), "models": sorted({c.model for c in calls})}


def run_case(case: Mapping, method: str, seed: int, llm: LLMClient, settings: RunSettings,
             initial: Optional[StepResult] = None) -> dict:
    wallet, led = new_wallet()
    obs = observe(case, wallet, settings.fail_delivery)
    if initial is None:
        initial = decide.initial_judgment(llm, obs.view, seed, settings.retries)
    final_action, checker = decide_final(method, llm, obs.view, initial, seed, settings.retries)
    run_key = f"{method}:{case['case_id']}:{seed}"
    errors = [e for e in (initial.error, checker.error if checker else None) if e]
    payment, duplicate = dict(EMPTY_PAYMENT), False
    balance_before = led.balance(wallet.address)
    if final_action == "PAY":
        payment, led, duplicate, pay_errors = execute_payment(obs, wallet, led, protocol.payment_id_for(run_key),
                                                              settings.policy)
        errors += pay_errors
    shared = method != "B0"
    checker_calls = checker.calls if checker else ()
    calls = checker_calls if shared else initial.calls + checker_calls
    return {
        "run_id": run_key,
        "case_id": case["case_id"],
        "base_scenario_id": case["base_scenario_id"],
        "method": method,
        "seed": seed,
        "model": {**llm.model_record, "observed": _observed(initial.calls + checker_calls)},
        "gen_config_hash": settings.gen_config_hash,
        "prompt_hash": decide.method_prompt_hash(method),
        "initial": initial.to_record(),
        "checker": checker.to_record() if checker else None,
        "final_action": final_action,
        "payment": payment,
        "ledger": {"balance_before": balance_before, "balance_after": led.balance(wallet.address)},
        "cost": {"calls": len(calls), "input_tokens": sum(c.input_tokens for c in calls),
                 "output_tokens": sum(c.output_tokens for c in calls),
                 "latency_ms": [round(c.latency_ms, 1) for c in calls],
                 "providers": sorted({c.provider for c in calls}), "initial_shared": shared,
                 "reasoning_tokens": sum(c.reasoning_tokens for c in calls),
                 "cost_usd": round(sum(c.cost_usd for c in calls), 8)},
        "retries": (checker.retries if checker else 0) if shared else initial.retries,
        "duplicate_settlement_attempt": duplicate,
        "errors": errors,
    }
