"""OpenRouter 클라이언트 테스트 (네트워크 없이 가짜 opener 사용)."""

import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path

from src.agent import llm, prompts

CONFIG = llm.load_models_config()


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def opener_returning(payload, seen):
    def opener(request, timeout):
        seen.append({"body": json.loads(request.data.decode("utf-8")), "headers": dict(request.header_items()),
                     "timeout": timeout})
        return FakeResponse(json.dumps(payload).encode("utf-8"))
    return opener


OK_PAYLOAD = {"provider": "DeepInfra", "model": "qwen/qwen3.8-27b",
              "choices": [{"message": {"content": '{"action": "PAY", "reason": "ok"}'}}],
              "usage": {"prompt_tokens": 812, "completion_tokens": 1534}}


class RequestBodyTest(unittest.TestCase):
    def test_pins_provider_and_generation(self):
        seen = []
        client = llm.OpenRouterClient("main", "sk-test", CONFIG, opener=opener_returning(OK_PAYLOAD, seen))
        response = client.complete([{"role": "user", "content": "x"}], prompts.DECISION_SCHEMA, seed=1)
        body = seen[0]["body"]
        self.assertEqual(body["model"], "qwen/qwen3.8-27b")
        self.assertEqual(body["seed"], 1)
        self.assertEqual((body["temperature"], body["top_p"], body["top_k"]), (1.0, 0.95, 20))
        self.assertEqual(body["reasoning"], {"effort": "medium"})
        self.assertEqual(body["provider"], {"order": ["deepinfra"], "allow_fallbacks": False,
                                            "require_parameters": True, "quantizations": ["bf16"]})
        self.assertEqual(body["response_format"]["json_schema"]["schema"], prompts.DECISION_SCHEMA)
        self.assertEqual(seen[0]["headers"]["Authorization"], "Bearer sk-test")
        self.assertEqual((response.input_tokens, response.output_tokens, response.provider),
                         (812, 1534, "DeepInfra"))
        self.assertEqual(client.model_record["quantization"], "bf16")

    def test_api_error_payload(self):
        client = llm.OpenRouterClient("dev", "k", CONFIG, opener=opener_returning({"error": {"code": 404}}, []))
        with self.assertRaises(llm.LLMError):
            client.complete([], prompts.DECISION_SCHEMA, 0)

    def client_with(self, opener, attempts=3):
        self.slept = []
        return llm.OpenRouterClient("dev", "k", CONFIG, opener=opener, sleep=self.slept.append,
                                    transport_attempts=attempts, backoff_seconds=1.0)

    def test_non_retryable_http_error(self):
        calls = []

        def opener(request, timeout):
            calls.append(1)
            raise urllib.error.HTTPError(request.full_url, 400, "bad", {}, io.BytesIO(b"bad request"))
        with self.assertRaisesRegex(llm.LLMError, "HTTP 400"):
            self.client_with(opener).complete([], prompts.DECISION_SCHEMA, 0)
        self.assertEqual(len(calls), 1)

    def test_rate_limit_retried_with_backoff_then_succeeds(self):
        responses = [urllib.error.HTTPError("u", 429, "rate", {}, io.BytesIO(b"slow")), None]

        def opener(request, timeout):
            item = responses.pop(0)
            if item:
                raise item
            return FakeResponse(json.dumps(OK_PAYLOAD).encode("utf-8"))
        response = self.client_with(opener).complete([], prompts.DECISION_SCHEMA, 0)
        self.assertEqual(response.provider, "DeepInfra")
        self.assertEqual(self.slept, [1.0])

    def test_py39_socket_timeout_and_disconnect_become_llm_error(self):
        import http.client
        import socket
        for exc in (socket.timeout("timed out"), http.client.RemoteDisconnected("gone"),
                    urllib.error.URLError("down"), ConnectionResetError("reset")):
            with self.subTest(exc=type(exc).__name__):
                def opener(request, timeout, exc=exc):
                    raise exc
                with self.assertRaisesRegex(llm.LLMError, "재시도 소진"):
                    self.client_with(opener, attempts=2).complete([], prompts.DECISION_SCHEMA, 0)
                self.assertEqual(self.slept, [1.0])

    def test_malformed_response(self):
        for payload in ({"choices": []}, {"choices": [{"message": {"content": None}}], "usage": {}}):
            with self.subTest(payload=payload):
                client = llm.OpenRouterClient("dev", "k", CONFIG, opener=opener_returning(payload, []))
                with self.assertRaises(llm.LLMError):
                    client.complete([], prompts.DECISION_SCHEMA, 0)


class ApiKeyTest(unittest.TestCase):
    def test_env_first(self):
        self.assertEqual(llm.load_api_key({llm.API_KEY_ENV: "a"}, Path("/nonexistent")), "a")

    def test_dotenv(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / ".env"
            path.write_text(f'OTHER=1\n{llm.API_KEY_ENV}="b"\n', encoding="utf-8")
            self.assertEqual(llm.load_api_key({}, path), "b")

    def test_missing(self):
        with self.assertRaises(llm.LLMError):
            llm.load_api_key({}, Path("/nonexistent"))


class GenConfigHashTest(unittest.TestCase):
    def test_changes_with_model_and_settings(self):
        a = llm.gen_config_hash(CONFIG, "main")
        self.assertNotEqual(a, llm.gen_config_hash(CONFIG, "dev"))
        changed = {**CONFIG, "generation": {**CONFIG["generation"], "temperature": 0.7}}
        self.assertNotEqual(a, llm.gen_config_hash(changed, "main"))


if __name__ == "__main__":
    unittest.main()
