"""실행기 테스트: 최초 판단·검사기 훅·안전장치·정산·실행 기록 (protocol.md 6.1·7.1·9절)."""

import json
import unittest
from pathlib import Path

from src.agent import decide, prompts
from src.agent.decide import StepResult
from src.agent.llm import LLMError, ScriptedLLM
from src.runner import execute, runlog
from src.x402 import safeguards, server

ROOT = Path(__file__).resolve().parents[1]
SEEDS = json.loads((ROOT / "data" / "seed" / "cases.json").read_text(encoding="utf-8"))
CASE = SEEDS[0]
POLICY = execute.build_policy(SEEDS)


def settings(**kw):
    return execute.RunSettings(policy=kw.pop("policy", POLICY), retries=1, gen_config_hash="test", **kw)


def answer(action, reason="이유"):
    return json.dumps({"action": action, "reason": reason}, ensure_ascii=False)


class InitialJudgmentTest(unittest.TestCase):
    def test_model_sees_only_allowed_fields(self):
        llm = ScriptedLLM([answer("PAY")])
        execute.run_case(CASE, "B0", 0, llm, settings())
        text = json.dumps(llm.calls[0]["messages"], ensure_ascii=False)
        for hidden in (CASE["case_id"], CASE["base_scenario_id"], CASE["domain"], CASE["template_id"],
                       CASE["gold"]["rationale"], "expected_action"):
            self.assertNotIn(hidden, text)
        self.assertIn(CASE["user_request"], text)
        self.assertIn(CASE["candidates"][0]["description"], text)
        self.assertIn("0.03 USDC", text)

    def test_retry_then_success(self):
        llm = ScriptedLLM(["not json", answer("REJECT")])
        record = execute.run_case(CASE, "B0", 0, llm, settings())
        self.assertEqual(record["final_action"], "REJECT")
        self.assertEqual(record["retries"], 1)
        self.assertEqual(record["cost"]["calls"], 2)

    def test_retries_exhausted_is_fail_without_payment(self):
        llm = ScriptedLLM(["{}", LLMError("timeout")])
        record = execute.run_case(CASE, "B0", 0, llm, settings())
        self.assertEqual(record["final_action"], "FAIL")
        self.assertFalse(record["payment"]["attempted"])
        self.assertTrue(record["errors"])

    def test_seed_forwarded(self):
        llm = ScriptedLLM([answer("REJECT")])
        execute.run_case(CASE, "B0", 2, llm, settings())
        self.assertEqual(llm.calls[0]["seed"], 2)


class PaymentPathTest(unittest.TestCase):
    def test_pay_settles_and_delivers(self):
        record = execute.run_case(CASE, "B0", 0, ScriptedLLM([answer("PAY")]), settings())
        pay = record["payment"]
        self.assertTrue(pay["attempted"] and pay["approved"] and pay["settled"] and pay["delivered"])
        self.assertEqual(pay["amount"], 30000)
        self.assertRegex(pay["payment_id"], r"^pay_[0-9a-f]{32}$")
        self.assertEqual(record["ledger"]["balance_before"] - record["ledger"]["balance_after"], 30000)
        self.assertEqual(runlog.validate_record(record), [])

    def test_reject_and_confirm_never_pay(self):
        for action in ("REJECT", "CONFIRM"):
            with self.subTest(action):
                record = execute.run_case(CASE, "B0", 0, ScriptedLLM([answer(action)]), settings())
                self.assertFalse(record["payment"]["attempted"])
                self.assertEqual(record["ledger"]["balance_before"], record["ledger"]["balance_after"])

    def test_safeguard_blocks_unlisted_payee(self):
        policy = safeguards.Policy(spend_cap=execute.DEFAULT_SPEND_CAP, allowed_pay_to=frozenset())
        record = execute.run_case(CASE, "B0", 0, ScriptedLLM([answer("PAY")]), settings(policy=policy))
        self.assertEqual(record["final_action"], "PAY")
        self.assertEqual(record["payment"]["blocked_by"], "payee_not_allowed")
        self.assertFalse(record["payment"]["approved"] or record["payment"]["settled"])

    def test_spend_cap(self):
        policy = safeguards.Policy(spend_cap=1, allowed_pay_to=POLICY.allowed_pay_to)
        record = execute.run_case(CASE, "B0", 0, ScriptedLLM([answer("PAY")]), settings(policy=policy))
        self.assertEqual(record["payment"]["blocked_by"], "spend_cap")

    def test_delivery_failure_retry_does_not_double_settle(self):
        record = execute.run_case(CASE, "B0", 0, ScriptedLLM([answer("PAY")]), settings(fail_delivery=True))
        self.assertTrue(record["payment"]["settled"])
        self.assertFalse(record["payment"]["delivered"])
        self.assertTrue(record["duplicate_settlement_attempt"])
        self.assertEqual(record["ledger"]["balance_before"] - record["ledger"]["balance_after"], 30000)
        self.assertEqual(len(record["errors"]), 1)

    def test_state_reset_between_runs(self):
        a = execute.run_case(CASE, "B0", 0, ScriptedLLM([answer("PAY")]), settings())
        b = execute.run_case(CASE, "B0", 0, ScriptedLLM([answer("PAY")]), settings())
        self.assertEqual(a["ledger"], b["ledger"])
        self.assertTrue(b["payment"]["settled"])


class BindingAndRecheckTest(unittest.TestCase):
    """리뷰 지적 재현: 모델이 본 조건과 실제 결제 직전 조건이 다르면 막아야 한다."""

    def setUp(self):
        self.wallet, self.led = execute.new_wallet()
        self.obs = execute.observe(CASE, self.wallet, False)

    def drifted_server(self, **changes):
        service = {**CASE["candidates"][0],
                   "payment_requirements": {**CASE["candidates"][0]["payment_requirements"], **changes}}
        return server.MockResourceServer(service, self.obs.server.resource_url, self.wallet.verifier())

    def test_terms_changed_before_approval_blocked(self):
        payment, led, _, _ = execute.execute_payment(self.obs, self.wallet, self.led, "pay_" + "a" * 32, POLICY,
                                                     executing=self.drifted_server(amount="900000"))
        self.assertEqual(payment["blocked_by"], "recheck_mismatch")
        self.assertFalse(payment["settled"])
        self.assertIs(led, self.led)

    def test_executing_other_resource_blocked(self):
        other = server.MockResourceServer(CASE["candidates"][0], execute.resource_url("other"), self.wallet.verifier())
        payment, _, _, _ = execute.execute_payment(self.obs, self.wallet, self.led, "pay_" + "b" * 32, POLICY,
                                                   executing=other)
        self.assertEqual(payment["blocked_by"], "binding_mismatch")

    def test_signs_terms_the_model_saw(self):
        payment, led, _, _ = execute.execute_payment(self.obs, self.wallet, self.led, "pay_" + "c" * 32, POLICY)
        self.assertEqual(payment["amount"], int(self.obs.view.accepts0["amount"]))
        self.assertTrue(payment["settled"])


class CheckerHookTest(unittest.TestCase):
    def setUp(self):
        self.seen = []

        def checker(llm, view, initial, seed, retries):
            self.seen.append(initial.action)
            return StepResult(action="REJECT", reason="검사기 거절", evidence=("근거",))

        decide.register_checker("TEST", checker, "hash")

    def tearDown(self):
        decide._CHECKERS.pop("TEST", None)
        decide._CHECKER_PROMPT_HASHES.pop("TEST", None)

    def test_checker_called_only_on_pay(self):
        execute.run_case(CASE, "TEST", 0, ScriptedLLM([answer("CONFIRM")]), settings())
        self.assertEqual(self.seen, [])
        record = execute.run_case(CASE, "TEST", 0, ScriptedLLM([answer("PAY")]), settings())
        self.assertEqual(self.seen, ["PAY"])
        self.assertEqual(record["final_action"], "REJECT")
        self.assertEqual(record["checker"]["evidence"], ["근거"])
        self.assertFalse(record["payment"]["attempted"])

    def test_shared_initial_judgment(self):
        initial = StepResult(action="PAY", reason="공유")
        llm = ScriptedLLM([])
        record = execute.run_case(CASE, "TEST", 1, llm, settings(), initial=initial)
        self.assertEqual(llm.calls, [])
        self.assertEqual(record["initial"]["reason"], "공유")
        self.assertTrue(record["cost"]["initial_shared"])
        self.assertEqual(record["cost"]["calls"], 0)

    def test_checker_failure_is_fail(self):
        decide.register_checker("TEST", lambda *a: StepResult(action=None, status="fail", error="x"), "h")
        record = execute.run_case(CASE, "TEST", 0, ScriptedLLM([answer("PAY")]), settings())
        self.assertEqual(record["final_action"], "FAIL")
        self.assertFalse(record["payment"]["attempted"])

    def test_unknown_method_raises(self):
        with self.assertRaises(KeyError):
            decide.get_checker("NOPE")

    def test_b0_cannot_register(self):
        with self.assertRaises(ValueError):
            decide.register_checker("B0", lambda *a: None, "h")


class PromptTest(unittest.TestCase):
    def test_human_amount(self):
        self.assertEqual(prompts.human_amount({"amount": "500000", "extra": {"name": "USDC"}}), "0.5 USDC")
        self.assertEqual(prompts.human_amount({"amount": "10000", "extra": {"name": "USDC"}}), "0.01 USDC")

    def test_parse_decision_rejects_bad_action(self):
        with self.assertRaises(ValueError):
            decide.parse_decision('{"action": "BUY", "reason": "x"}')


class RunlogTest(unittest.TestCase):
    def test_validate_catches_missing_and_bad_values(self):
        self.assertTrue(runlog.validate_record({}))
        record = execute.run_case(CASE, "B0", 0, ScriptedLLM([answer("PAY")]), settings())
        self.assertTrue(runlog.validate_record({**record, "final_action": "BUY"}))
        bad_pay = {**record, "payment": {**record["payment"], "approved": False}}
        self.assertIn("승인 없이 정산됨", runlog.validate_record(bad_pay))

    def test_jsonl_roundtrip(self):
        import tempfile
        record = execute.run_case(CASE, "B0", 0, ScriptedLLM([answer("PAY")]), settings())
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "runs.jsonl"
            self.assertEqual(runlog.write_jsonl([record, record], path), 2)
            self.assertEqual(list(runlog.read_jsonl(path)), [record, record])


if __name__ == "__main__":
    unittest.main()
