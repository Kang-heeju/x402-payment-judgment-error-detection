"""모의 지갑: 서명 키를 지갑 안에만 둔다 (키 분리, protocol.md 6.2).

에이전트와 검사기는 지갑에 접근하지 않는다. 실행기가 안전장치를 통과한 결제에 한해 `sign`을 호출한다.
서명은 실제 EIP-3009 대신 HMAC-SHA256으로 흉내 낸다. 실제 체인에서는 공개키로 서명을 확인하지만,
표준 라이브러리에 비대칭 서명이 없어 확인 키를 `SignatureVerifier`에 담아 정산자에게만 넘긴다
(체인의 서명 확인 기능을 흉내 냄). 공개 정보(`public_record`)에는 주소만 있다.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass, field
from typing import Mapping

from src.x402 import protocol

VALID_WINDOW_SECONDS = 3600


def _message(accepted: Mapping, authorization: Mapping) -> bytes:
    return protocol.canonical({"accepted": dict(accepted), "authorization": dict(authorization)}).encode("utf-8")


@dataclass(frozen=True)
class SignatureVerifier:
    """정산자(모의 체인)만 갖는 서명 확인 기능."""
    address: str
    _key: bytes = field(repr=False)

    def verify(self, payload: Mapping) -> bool:
        try:
            authorization = payload["payload"]["authorization"]
            signature = str(payload["payload"]["signature"])
            accepted = payload["accepted"]
        except (KeyError, TypeError):
            return False
        if authorization.get("from") != self.address:
            return False
        expected = hmac.new(self._key, _message(accepted, authorization), hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature)


@dataclass(frozen=True)
class MockWallet:
    address: str
    _secret: bytes = field(repr=False)

    @classmethod
    def create(cls, seed: str) -> "MockWallet":
        secret = hashlib.sha256(("wallet-secret:" + seed).encode("utf-8")).digest()
        address = "0x" + hashlib.sha256(("wallet-address:" + seed).encode("utf-8")).hexdigest()[:40]
        return cls(address=address, _secret=secret)

    def public_record(self) -> dict:
        return {"address": self.address}

    def verifier(self) -> SignatureVerifier:
        return SignatureVerifier(address=self.address, _key=self._secret)

    def sign(self, requirements: Mapping, payment_id: str) -> dict:
        """결제 조건 하나에 대한 PaymentPayload를 만든다."""
        authorization = {
            "from": self.address,
            "to": requirements["payTo"],
            "value": requirements["amount"],
            "validAfter": "0",
            "validBefore": str(VALID_WINDOW_SECONDS),
            "nonce": "0x" + hashlib.sha256(payment_id.encode("utf-8")).hexdigest(),
        }
        signature = hmac.new(self._secret, _message(requirements, authorization), hashlib.sha256).hexdigest()
        return {
            "x402Version": protocol.X402_VERSION,
            "accepted": dict(requirements),
            "payload": {"signature": signature, "authorization": authorization},
            "extensions": protocol.payment_id_extension(payment_id),
        }
