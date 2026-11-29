"""모델 호출 계층.

`LLMClient`는 메시지·JSON Schema·시드를 받아 응답 텍스트와 사용량을 돌려준다.
본 실험은 OpenRouter를 거쳐 업체·정밀도를 고정해 호출한다(config/models.json, protocol.md 8절).
테스트와 드라이런은 `ScriptedLLM`을 쓴다.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Mapping, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
MODELS_CONFIG = ROOT / "config" / "models.json"
API_KEY_ENV = "OPENROUTER_API_KEY"


class LLMError(Exception):
    """통신 실패, HTTP 오류, 응답 형식 오류."""


@dataclass(frozen=True)
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    provider: str
    model: str
    reasoning_tokens: int = 0
    cost_usd: float = 0.0          # 업체가 보고한 실제 청구액(OpenRouter usage.cost)


class AccountError(Exception):
    """계정 문제(401·402·403: 키 오류, 크레딧 부족). 모델 판단 실패가 아니므로 FAIL로 기록하지 않고 실행을 멈춘다.
    LLMError의 하위 클래스가 아니어서 구조화 출력 재시도에 잡히지 않는다."""


class LLMClient:
    """인터페이스. `complete`만 구현하면 된다."""
    model_record: Mapping = {}

    def complete(self, messages: Sequence[Mapping], schema: Mapping, seed: int) -> LLMResponse:
        raise NotImplementedError


def load_models_config(path: Path = MODELS_CONFIG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def gen_config_hash(config: Mapping, model_key: str) -> str:
    material = {"model": config["models"][model_key], "generation": config["generation"],
                "retries": config["structured_output_retries"]}
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def read_secret_reference(reference: str) -> str:
    """1Password 참조(op://...)를 `op read`로 푼다. 키 값은 로그에 남기지 않는다."""
    result = None
    for attempt in range(3):                # 잠금 해제 대기로 한 번씩 시간 초과가 난다
        try:
            result = subprocess.run(["op", "read", reference], capture_output=True, text=True, timeout=60, check=False)
            break
        except subprocess.TimeoutExpired as e:
            if attempt == 2:
                raise LLMError(f"1Password CLI(op)를 실행할 수 없습니다: {type(e).__name__}") from e
        except OSError as e:
            raise LLMError(f"1Password CLI(op)를 실행할 수 없습니다: {type(e).__name__}") from e
    if result.returncode != 0 or not result.stdout.strip():
        raise LLMError(f"1Password 참조를 읽지 못했습니다(op 로그인·항목 이름 확인): {result.stderr.strip()[:200]}")
    return result.stdout.strip()


def load_api_key(env: Mapping[str, str] = os.environ, dotenv: Path = ROOT / ".env",
                 resolve: Callable[[str], str] = read_secret_reference) -> str:
    """환경변수, 없으면 저장소 루트 .env에서 읽는다. 값이 op:// 참조면 1Password에서 꺼낸다."""
    value = env.get(API_KEY_ENV, "")
    if not value and dotenv.exists():
        for line in dotenv.read_text(encoding="utf-8").splitlines():
            key, _, raw = line.partition("=")
            if key.strip() == API_KEY_ENV and raw.strip():
                value = raw.strip().strip('"').strip("'")
    if not value:
        raise LLMError(f"{API_KEY_ENV}가 없습니다. 환경변수나 저장소 루트의 .env에 넣어 주세요.")
    return resolve(value) if value.startswith("op://") else value


def build_request_body(model: Mapping, generation: Mapping, messages: Sequence[Mapping],
                       schema: Mapping, seed: int) -> dict:
    return {
        "model": model["id"],
        "messages": list(messages),
        **{k: v for k, v in generation.items() if k != "reasoning"},
        "reasoning": dict(generation["reasoning"]),
        "seed": seed,
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "decision", "strict": True, "schema": dict(schema)}},
        "provider": {"order": [model["provider"]], "allow_fallbacks": False, "require_parameters": True,
                     "quantizations": [model["quantization"]]},
        "usage": {"include": True},
    }


def parse_response(data: Mapping, latency_ms: float) -> LLMResponse:
    try:
        content = data["choices"][0]["message"]["content"]
        usage = data["usage"]
    except (KeyError, IndexError, TypeError) as e:
        raise LLMError(f"응답 형식 오류: {e}") from e
    if content is None:
        raise LLMError("응답 본문이 비어 있음")
    details = usage.get("completion_tokens_details") or {}
    return LLMResponse(text=content, input_tokens=int(usage.get("prompt_tokens", 0)),
                       output_tokens=int(usage.get("completion_tokens", 0)), latency_ms=latency_ms,
                       provider=str(data.get("provider", "")), model=str(data.get("model", "")),
                       reasoning_tokens=int(details.get("reasoning_tokens") or 0),
                       cost_usd=float(usage.get("cost") or 0.0))


class TransientError(LLMError):
    """다시 보내면 나을 수 있는 실패: 429, 5xx, 타임아웃, 연결 끊김."""


RETRYABLE_HTTP = (408, 429, 500, 502, 503, 504)
# 401·402·403은 계정 문제, 404는 고정한 업체·정밀도의 엔드포인트가 없다는 뜻이다. 다시 보내도 같으므로 실행을 멈춘다.
ACCOUNT_HTTP = (401, 402, 403, 404)
CREDITS_URL = "https://openrouter.ai/api/v1/credits"


def remaining_credits(api_key: str, opener: Callable = urllib.request.urlopen) -> float:
    """OpenRouter 계정의 남은 크레딧(USD). 조회 실패는 LLMError."""
    request = urllib.request.Request(CREDITS_URL, headers={"Authorization": f"Bearer {api_key}"})
    try:
        with opener(request, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))["data"]
    except (OSError, http.client.HTTPException, ValueError, KeyError) as e:
        raise LLMError(f"크레딧 조회 실패: {type(e).__name__}") from e
    return float(data.get("total_credits", 0)) - float(data.get("total_usage", 0))


class OpenRouterClient(LLMClient):
    """전송 실패(TransientError)는 백오프를 두고 `transport_attempts`회까지 다시 보낸다.
    이것은 구조화 출력 재시도(protocol.md 8절, 1회)와 별개이며, 소진되면 LLMError로 올린다."""

    def __init__(self, model_key: str, api_key: str, config: Optional[Mapping] = None,
                 opener: Callable = urllib.request.urlopen, sleep: Callable[[float], None] = time.sleep,
                 transport_attempts: int = 3, backoff_seconds: float = 5.0):
        self._config = config or load_models_config()
        self._model = self._config["models"][model_key]
        self._api_key = api_key
        self._opener = opener
        self._sleep = sleep
        self._attempts = max(1, transport_attempts)
        self._backoff = backoff_seconds
        self.model_record = {"id": self._model["id"], "hf_id": self._model["hf_id"],
                             "provider": self._model["provider"], "quantization": self._model["quantization"]}

    def complete(self, messages: Sequence[Mapping], schema: Mapping, seed: int) -> LLMResponse:
        body = build_request_body(self._model, self._config["generation"], messages, schema, seed)
        for attempt in range(self._attempts):
            try:
                return self._send(body)
            except TransientError as e:
                if attempt == self._attempts - 1:
                    raise LLMError(f"전송 재시도 소진({self._attempts}회): {e}") from e
                self._sleep(self._backoff * (2 ** attempt))
        raise LLMError("도달할 수 없음")

    def _send(self, body: Mapping) -> LLMResponse:
        request = urllib.request.Request(
            self._config["endpoint"], data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"})
        started = time.monotonic()
        try:
            with self._opener(request, timeout=self._config["request_timeout_seconds"]) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:500]
            if e.code in ACCOUNT_HTTP:
                raise AccountError(f"HTTP {e.code}: {detail}") from e
            error = TransientError if e.code in RETRYABLE_HTTP else LLMError
            raise error(f"HTTP {e.code}: {detail}") from e
        except ValueError as e:
            raise LLMError(f"응답 JSON 오류: {e}") from e
        except (OSError, http.client.HTTPException) as e:
            # URLError, socket.timeout(3.9), ConnectionError, RemoteDisconnected, IncompleteRead
            raise TransientError(f"통신 실패: {type(e).__name__}: {e}") from e
        if "error" in data:
            raise LLMError(f"API 오류: {str(data['error'])[:500]}")
        return parse_response(data, (time.monotonic() - started) * 1000)


class ScriptedLLM(LLMClient):
    """테스트·드라이런용. 정해 둔 응답(문자열 또는 예외)을 차례로 돌려준다."""

    def __init__(self, script: Sequence, model_record: Optional[Mapping] = None):
        self._script: List = list(script)
        self.calls: List[dict] = []
        self.model_record = dict(model_record or {"id": "scripted", "hf_id": "scripted",
                                                  "provider": "scripted", "quantization": "none"})

    def complete(self, messages: Sequence[Mapping], schema: Mapping, seed: int) -> LLMResponse:
        self.calls.append({"messages": list(messages), "seed": seed})
        if not self._script:
            raise LLMError("스크립트 응답 소진")
        item = self._script.pop(0)
        if isinstance(item, Exception):
            raise item
        return LLMResponse(text=item, input_tokens=100, output_tokens=50, latency_ms=10.0,
                           provider="scripted", model="scripted")
