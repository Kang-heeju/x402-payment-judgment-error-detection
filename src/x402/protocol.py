"""x402 V2 메시지 형식 (docs/protocol.md 10절).

헤더 값은 Base64로 인코딩한 JSON이다. 모의 환경은 실제 네트워크 없이 이 형식을 그대로 주고받는다.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from typing import Mapping

X402_VERSION = 2
H_PAYMENT_REQUIRED = "PAYMENT-REQUIRED"
H_PAYMENT_SIGNATURE = "PAYMENT-SIGNATURE"
H_PAYMENT_RESPONSE = "PAYMENT-RESPONSE"
PAYMENT_ID_EXT = "payment-identifier"
MIME_JSON = "application/json"


# specs/extensions/payment_identifier.md (x402-foundation/x402, 2026-11-01 확인)
PAYMENT_ID_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "properties": {"required": {"type": "boolean"}, "id": {"type": "string", "minLength": 16, "maxLength": 128}},
    "required": ["required"],
}
_FINGERPRINT_FIELDS = ("scheme", "network", "asset", "amount", "payTo")


class ProtocolError(ValueError):
    """헤더를 해석할 수 없음."""


def encode_header(obj: Mapping) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return base64.b64encode(raw.encode("utf-8")).decode("ascii")


def decode_header(value: str) -> dict:
    try:
        obj = json.loads(base64.b64decode(value.encode("ascii"), validate=True).decode("utf-8"))
    except (binascii.Error, UnicodeError, ValueError) as e:
        raise ProtocolError(f"헤더 디코딩 실패: {e}") from e
    if not isinstance(obj, dict):
        raise ProtocolError("헤더 JSON이 객체가 아님")
    return obj


def build_payment_required(service: Mapping, resource_url: str) -> dict:
    """서비스(사례의 후보)에서 402 응답의 PaymentRequired를 만든다."""
    return {
        "x402Version": X402_VERSION,
        "error": "payment required",
        "resource": {"url": resource_url, "description": service["description"], "mimeType": MIME_JSON},
        "accepts": [dict(service["payment_requirements"])],
        "extensions": {PAYMENT_ID_EXT: {"info": {"required": True}, "schema": PAYMENT_ID_SCHEMA}},
    }


def payment_id_for(run_key: str) -> str:
    """실행별 결제 식별자 (`pay_` + 32 hex). 같은 실행의 재시도는 같은 식별자를 쓴다."""
    return "pay_" + hashlib.sha256(run_key.encode("utf-8")).hexdigest()[:32]


def payment_id_extension(payment_id: str) -> dict:
    """PaymentPayload에 붙이는 payment-identifier 확장."""
    return {PAYMENT_ID_EXT: {"schema": PAYMENT_ID_SCHEMA, "info": {"required": True, "id": payment_id}}}


def payment_id_of(payload: Mapping) -> "str | None":
    ext = payload.get("extensions", {}).get(PAYMENT_ID_EXT, {})
    info = ext.get("info", {}) if isinstance(ext, Mapping) else {}
    pid = info.get("id") if isinstance(info, Mapping) else None
    return pid if isinstance(pid, str) and 16 <= len(pid) <= 128 else None


def request_fingerprint(requirements: Mapping, resource_url: str) -> str:
    """결제 식별자에 묶는 요청 지문 (명세의 Request Binding)."""
    material = {"url": resource_url, **{k: requirements.get(k) for k in _FINGERPRINT_FIELDS}}
    return hashlib.sha256(canonical(material).encode("utf-8")).hexdigest()


def canonical(obj: Mapping) -> str:
    """서명·해시용 정규 JSON."""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
