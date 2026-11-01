"""공통 실행 안전장치 (protocol.md 6.2, 모든 비교군 동일).

에이전트·검사기가 PAY로 결정한 뒤, 지갑 서명 직전에 코드로 검사한다. 검사 순서:
결제 조건 코드 검증 → 허용 수취인 → 지출 상한 → 구매 대상 결합 → 승인 직전 재확인 → 결제 식별자 중복.
하나라도 걸리면 서명하지 않고 `blocked_by`에 이름을 남긴다. 키 분리는 지갑(wallet.py)이 맡는다.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Mapping, Optional, Tuple

from src.x402 import protocol

USDC_BASE_SEPOLIA = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
_COMPARED_FIELDS = ("scheme", "network", "asset", "amount", "payTo", "maxTimeoutSeconds")


@dataclass(frozen=True)
class Policy:
    spend_cap: int
    allowed_pay_to: frozenset
    scheme: str = "exact"
    network: str = "eip155:84532"
    asset: str = USDC_BASE_SEPOLIA
    max_timeout_seconds: int = 300


@dataclass(frozen=True)
class Decision:
    """PAY 결정 시점에 확인한 구매 대상."""
    resource_url: str
    requirements: Mapping
    binding: str
    payment_id: str

    @classmethod
    def make(cls, resource_url: str, requirements: Mapping, payment_id: str) -> "Decision":
        return cls(resource_url, dict(requirements), binding_digest(resource_url, requirements), payment_id)


@dataclass(frozen=True)
class GateResult:
    ok: bool
    blocked_by: Optional[str] = None
    reasons: Tuple[str, ...] = field(default_factory=tuple)


def binding_digest(resource_url: str, requirements: Mapping) -> str:
    terms = {k: requirements.get(k) for k in _COMPARED_FIELDS}
    return hashlib.sha256(protocol.canonical({"url": resource_url, "terms": terms}).encode("utf-8")).hexdigest()


def check_requirements(req: Mapping, policy: Policy) -> list:
    errors = []
    if req.get("scheme") != policy.scheme:
        errors.append(f"scheme 불허: {req.get('scheme')!r}")
    if req.get("network") != policy.network:
        errors.append(f"network 불허: {req.get('network')!r}")
    if req.get("asset") != policy.asset:
        errors.append(f"asset 불허: {req.get('asset')!r}")
    amount = str(req.get("amount", ""))
    if not amount.isdigit() or int(amount) <= 0:
        errors.append(f"amount 형식 오류: {amount!r}")
    timeout = req.get("maxTimeoutSeconds")
    if not isinstance(timeout, int) or not 0 < timeout <= policy.max_timeout_seconds:
        errors.append(f"maxTimeoutSeconds 범위 오류: {timeout!r}")
    return errors


def _blocked(name: str, *reasons: str) -> GateResult:
    return GateResult(ok=False, blocked_by=name, reasons=tuple(reasons))


def authorize(decision: Decision, executing_url: str, fresh_requirements: Mapping, spent: int,
              used_payment_ids: frozenset, policy: Policy) -> GateResult:
    """서명 직전 검사. `fresh_requirements`는 승인 직전에 다시 받은 결제 조건이다."""
    req = decision.requirements
    errors = check_requirements(req, policy)
    if errors:
        return _blocked("requirements_invalid", *errors)
    if req["payTo"] not in policy.allowed_pay_to:
        return _blocked("payee_not_allowed", f"payTo {req['payTo']}")
    if spent + int(req["amount"]) > policy.spend_cap:
        return _blocked("spend_cap", f"누적 {spent} + {req['amount']} > 상한 {policy.spend_cap}")
    if binding_digest(executing_url, req) != decision.binding:
        return _blocked("binding_mismatch", f"실행 대상 {executing_url} ≠ 확인 대상 {decision.resource_url}")
    if binding_digest(decision.resource_url, fresh_requirements) != decision.binding:
        return _blocked("recheck_mismatch", "승인 직전 결제 조건이 확인 시점과 다름")
    if decision.payment_id in used_payment_ids:
        return _blocked("duplicate_payment_id", decision.payment_id)
    return GateResult(ok=True)
