"""모의 정산자(facilitator): 결제 페이로드 확인과 원장 정산.

실제 x402의 /verify·/settle 역할을 함수로 흉내 낸다. 원장은 불변이므로 정산 결과로 새 원장을 돌려준다.
"""

from __future__ import annotations

from typing import Mapping

from src.x402 import ledger as ledger_mod
from src.x402 import protocol
from src.x402.ledger import Ledger
from src.x402.wallet import SignatureVerifier

_MATCH_FIELDS = ("scheme", "network", "asset", "amount", "payTo")


payment_id_of = protocol.payment_id_of


def verify(payload: Mapping, requirements: Mapping, payer: SignatureVerifier, led: Ledger) -> list:
    """오류 목록을 돌려준다. 빈 목록이면 정산 가능."""
    errors = []
    if payload.get("x402Version") != protocol.X402_VERSION:
        errors.append("x402Version 불일치")
    accepted = payload.get("accepted", {})
    mismatched = [f for f in _MATCH_FIELDS if accepted.get(f) != requirements.get(f)]
    if mismatched:
        errors.append(f"결제 조건 불일치: {mismatched}")
    authorization = payload.get("payload", {}).get("authorization", {})
    if authorization.get("to") != requirements.get("payTo") or authorization.get("value") != requirements.get("amount"):
        errors.append("서명한 수취인·금액이 결제 조건과 다름")
    if not payer.verify(payload):
        errors.append("서명 확인 실패")
    pid = payment_id_of(payload)
    if not pid:
        errors.append("결제 식별자 없음")
    elif pid in led.settled_ids():
        errors.append("이미 정산된 결제 식별자")
    if led.balance(payer.address) < int(requirements["amount"]):
        errors.append("잔액 부족")
    return errors


def settle(payload: Mapping, requirements: Mapping, payer: SignatureVerifier, led: Ledger,
           fingerprint: str = "") -> "tuple[Ledger, dict]":
    """확인 후 정산한다. 실패하면 원래 원장과 success=False 응답을 돌려준다."""
    network = requirements.get("network")
    errors = verify(payload, requirements, payer, led)
    if errors:
        return led, {"success": False, "errorReason": "; ".join(errors), "network": network,
                     "payer": payer.address, "transaction": ""}
    try:
        new_led, entry = led.settle(payment_id_of(payload), payer.address, requirements["payTo"],
                                    int(requirements["amount"]), fingerprint=fingerprint)
    except ledger_mod.LedgerError as e:
        return led, {"success": False, "errorReason": f"{type(e).__name__}: {e}", "network": network,
                     "payer": payer.address, "transaction": ""}
    return new_led, settlement_response(entry, network)


def settlement_response(entry: Mapping, network: str) -> dict:
    return {"success": True, "network": network, "payer": entry["payer"],
            "transaction": f"mock-tx-{entry['seq']:06d}", "paymentId": entry["payment_id"]}
