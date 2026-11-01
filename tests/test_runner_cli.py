"""실행기 CLI 테스트: 드라이런 전체 경로, 최초 판단 공유 비용, 검증 실패 시 중단."""

import json
import tempfile
import unittest
from pathlib import Path

from src.agent import decide
from src.agent.decide import StepResult
from src.agent.llm import LLMResponse, ScriptedLLM
from src.runner import cli, execute, runlog

ROOT = Path(__file__).resolve().parents[1]
SEED_DIR = str(ROOT / "data" / "seed")


class DryRunTest(unittest.TestCase):
    def test_end_to_end_pay(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "runs.jsonl"
            code = cli.main(["--cases", SEED_DIR, "--seeds", "0", "1", "--dry-run", "PAY", "--out", str(out),
                             "--workers", "2"])
            self.assertEqual(code, 0)
            records = list(runlog.read_jsonl(out))
            self.assertEqual(len(records), 30)
            self.assertTrue(all(r["payment"]["settled"] for r in records))
            self.assertEqual(sorted({r["seed"] for r in records}), [0, 1])
            meta = json.loads(out.with_suffix(".meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["n_records"], 30)
            self.assertEqual(meta["dry_run"], "PAY")

    def test_unimplemented_method_stops_before_running(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(KeyError):
                cli.main(["--cases", SEED_DIR, "--methods", "B1", "--dry-run", "PAY", "--out", f"{d}/x.jsonl"])

    def test_invalid_cases_stop(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad.json"
            bad.write_text(json.dumps([{"case_id": "x"}]), encoding="utf-8")
            with self.assertRaises(SystemExit):
                cli.load_valid_cases([str(bad)])


class SharedInitialCostTest(unittest.TestCase):
    def setUp(self):
        self.case = json.loads((ROOT / "data" / "seed" / "cases.json").read_text(encoding="utf-8"))[0]
        self.settings = execute.RunSettings(policy=execute.build_policy([self.case]), retries=1, gen_config_hash="t")
        decide.register_checker("P", lambda llm, view, init, seed, r: StepResult(action="PAY"), "h")
        decide.register_checker("B1", lambda llm, view, init, seed, r: StepResult(action="REJECT"), "h1")

    def tearDown(self):
        for m in ("P", "B1"):
            decide._CHECKERS.pop(m, None)
            decide._CHECKER_PROMPT_HASHES.pop(m, None)

    def costs(self, methods):
        llm = ScriptedLLM(['{"action": "PAY", "reason": "r"}'])
        records = cli.run_pair(self.case, 0, methods, llm, self.settings)
        self.assertEqual(len(llm.calls), 1)
        return {r["method"]: r["cost"]["calls"] for r in records}, records

    def test_initial_cost_only_on_b0_regardless_of_order(self):
        a, records = self.costs(["B0", "P", "B1"])
        b, _ = self.costs(["B1", "P", "B0"])
        self.assertEqual(a, {"B0": 1, "P": 0, "B1": 0})
        self.assertEqual(a, b)
        self.assertEqual(len({json.dumps(r["initial"], sort_keys=True) for r in records}), 1)
        self.assertEqual(records[1]["model"]["observed"]["providers"], ["scripted"])

    def test_initial_from_reuses_b0_judgment(self):
        with tempfile.TemporaryDirectory() as d:
            b0 = Path(d) / "b0.jsonl"
            self.assertEqual(cli.main(["--cases", SEED_DIR, "--seeds", "0", "--dry-run", "PAY", "--out", str(b0)]), 0)
            initials = cli.load_initials(b0)
            self.assertEqual(len(initials), 15)
            out = Path(d) / "p.jsonl"
            self.assertEqual(cli.main(["--cases", SEED_DIR, "--seeds", "0", "--methods", "P", "--dry-run", "REJECT",
                                       "--initial-from", str(b0), "--out", str(out)]), 0)
            records = list(runlog.read_jsonl(out))
            self.assertTrue(all(r["initial"]["action"] == "PAY" for r in records))   # 드라이런 REJECT가 아니라 B0 판단
            self.assertTrue(all(r["cost"]["calls"] == 0 for r in records))

    def test_method_plan_rules(self):
        with self.assertRaises(SystemExit):
            cli.check_method_plan(["P"], None)
        with self.assertRaises(SystemExit):
            cli.check_method_plan(["B0"], "x.jsonl")
        cli.check_method_plan(["B0", "P"], None)


class ReviewGateTest(unittest.TestCase):
    def test_seed_is_reviewed(self):
        self.assertEqual(len(cli.load_valid_cases([SEED_DIR], require_review=True)), 15)

    def test_unreviewed_dev_refused(self):
        with self.assertRaises(SystemExit):
            cli.load_valid_cases([str(ROOT / "data" / "dev")], require_review=True)
        self.assertEqual(len(cli.load_valid_cases([str(ROOT / "data" / "dev")], require_review=False)), 50)


class JobFailureTest(unittest.TestCase):
    def test_one_job_error_does_not_lose_others(self):
        class Boom(ScriptedLLM):
            def complete(self, messages, schema, seed):
                if seed == 1:
                    raise RuntimeError("예상 밖 오류")
                return LLMResponse('{"action": "REJECT", "reason": "r"}', 1, 1, 1.0, "x", "x")
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "runs.jsonl"
            original = cli.make_client
            cli.make_client = lambda args, config: Boom([])
            try:
                code = cli.main(["--cases", SEED_DIR, "--seeds", "0", "1", "--allow-unreviewed", "--out", str(out)])
            finally:
                cli.make_client = original
            self.assertEqual(code, 1)
            records = list(runlog.read_jsonl(out))
            self.assertEqual(len(records), 15)
            self.assertTrue(all(r["seed"] == 0 for r in records))


class AccountAbortTest(unittest.TestCase):
    def test_account_error_stops_run_without_fail_records(self):
        from src.agent.llm import AccountError

        class NoCredit(ScriptedLLM):
            def complete(self, messages, schema, seed):
                raise AccountError("HTTP 402: in_flight_budget_exhausted")
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "runs.jsonl"
            original = cli.make_client
            cli.make_client = lambda args, config: NoCredit([])
            try:
                code = cli.main(["--cases", SEED_DIR, "--seeds", "0", "--allow-unreviewed", "--workers", "1",
                                 "--out", str(out)])
            finally:
                cli.make_client = original
            self.assertEqual(code, 2)
            self.assertFalse(out.exists())
            partial = out.with_name(out.name + ".partial")
            self.assertEqual(partial.read_text(encoding="utf-8"), "")

    def test_credit_check(self):
        model = {"price_usd_per_mtok": {"output": 2.0}}
        gen = {"max_tokens": 10_000}
        with self.assertRaises(SystemExit):
            cli.check_credits("k", 4, model, gen, remaining=lambda k: 0.0)
        with self.assertLogs("runner", level="WARNING"):
            cli.check_credits("k", 4, model, gen, remaining=lambda k: 0.05)
        self.assertEqual(cli.check_credits("k", 4, model, gen, remaining=lambda k: 5.0), 5.0)


if __name__ == "__main__":
    unittest.main()
