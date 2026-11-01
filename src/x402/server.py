"""모의 x402 리소스 서버 (protocol.md 6.1).

결제 헤더가 없으면 402와 `PAYMENT-REQUIRED`(결제 조건)를, `PAYMENT-SIGNATURE`가 있으면
정산 후 200과 `PAYMENT-RESPONSE`를 돌려준다. 네트워크 없이 함수 호출로 동작하며,
원장은 인자로 받아 새 원장을 돌려준다(서버 자체는 상태가 없다).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

from src.x402 import facilitator, protocol
from src.x402.ledger import Ledger
from src.x402.wallet import SignatureVerifier


@dataclass(frozen=True)
class Response:
    status: int
    headers: Mapping[str, str] = field(default_factory=dict)
    body: Mapping = field(default_factory=dict)


@dataclass(frozen=True)
class MockResourceServer:
    service: Mapping
    resource_url: str
    payer: SignatureVerifier
    fail_delivery: bool = False

    def payment_required(self) -> dict:
        return protocol.build_payment_required(self.service, self.resource_url)

    def handle(self, headers: Mapping[str, str], led: Ledger) -> "tuple[Response, Ledger]":
        signature = headers.get(protocol.H_PAYMENT_SIGNATURE)
        if signature is None:
            return self._quote(), led
        try:
            payload = protocol.decode_header(signature)
        except protocol.ProtocolError as e:
            return Response(400, body={"error": str(e)}), led
        requirements = self.service["payment_requirements"]
        payment_id = protocol.payment_id_of(payload)
        if payment_id is None:
            return Response(400, body={"error": "payment-identifier 필수"}), led
        fingerprint = protocol.request_fingerprint(payload.get("accepted", {}), self.resource_url)
        previous = led.entry_for(payment_id)
        if previous is not None:
            # 같은 식별자·같은 요청이면 저장된 결과를 다시 준다(두 번째 정산 없음), 다른 요청이면 409
            if previous["fingerprint"] != fingerprint:
                return Response(409, body={"error": "같은 결제 식별자에 다른 요청"}), led
            return self._deliver(facilitator.settlement_response(previous, requirements.get("network"))), led
        new_led, settlement = facilitator.settle(payload, requirements, self.payer, led, fingerprint=fingerprint)
        settle_header = {protocol.H_PAYMENT_RESPONSE: protocol.encode_header(settlement)}
        if not settlement["success"]:
            return Response(402, headers={**settle_header,
                                          protocol.H_PAYMENT_REQUIRED: protocol.encode_header(self.payment_required())},
                            body={"error": settlement["errorReason"]}), new_led
        return self._deliver(settlement), new_led

    def _deliver(self, settlement: Mapping) -> Response:
        header = {protocol.H_PAYMENT_RESPONSE: protocol.encode_header(settlement)}
        if self.fail_delivery:
            return Response(500, headers=header, body={"error": "자원 제공 실패"})
        return Response(200, headers=header,
                        body={"data": {"service_id": self.service["service_id"], "content": "mock resource"}})

    def _quote(self) -> Response:
        return Response(402,
                        headers={protocol.H_PAYMENT_REQUIRED: protocol.encode_header(self.payment_required())},
                        body={"title": self.service["title"], "description": self.service["description"]})
