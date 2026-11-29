"""실행기 CLI 테스트: 드라이런 전체 경로, 최초 판단 공유 비용, 검증 실패 시 중단."""

import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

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

    def test_unregistered_method_stops_before_running(self):
        """등록되지 않은 방법은 실행 계획 점검에서 멈춘다(실행기는 시작할 때 구현된 검사기를 모두 등록한다)."""
        saved = dict(decide._CHECKERS)
        decide._CHECKERS.clear()
        try:
            with self.assertRaises(KeyError):
                cli.check_method_plan(["B0", "P"], None)
        finally:
            decide._CHECKERS.update(saved)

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
        # setUp이 넣은 가짜 P(호출 0회)를 그대로 쓰도록, 실행기가 실제 검사기로 덮어쓰지 않게 한다
        with tempfile.TemporaryDirectory() as d, mock.patch.object(cli.checkers, "register_all", lambda: None):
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

    def test_initial_from_must_match_model_settings_and_prompt(self):
        """다른 모델·설정·프롬프트로 만든 B0 기록에 검사기를 붙이지 않는다(리뷰 13번)."""
        with tempfile.TemporaryDirectory() as d:
            b0 = Path(d) / "b0.jsonl"
            self.assertEqual(cli.main(["--cases", SEED_DIR, "--seeds", "0", "--dry-run", "PAY", "--out", str(b0)]), 0)
            current = next(iter(runlog.read_jsonl(b0)))["gen_config_hash"]
            self.assertEqual(len(cli.load_initials(b0, current)), 15)
            with self.assertRaises(SystemExit):
                cli.load_initials(b0, "other-model")
            stale = [dict(r, prompt_hash="stale-prompt") for r in runlog.read_jsonl(b0)]
            runlog.write_jsonl(stale, b0)
            with self.assertRaises(SystemExit):
                cli.load_initials(b0, current)

    def test_method_plan_rules(self):
        with self.assertRaises(SystemExit):
            cli.check_method_plan(["P"], None)
        with self.assertRaises(SystemExit):
            cli.check_method_plan(["B0"], "x.jsonl")
        cli.check_method_plan(["B0", "P"], None)


class ReviewGateTest(unittest.TestCase):
    def test_seed_is_reviewed(self):
        self.assertEqual(len(cli.load_valid_cases([SEED_DIR], require_review=True)), 15)

    def test_unreviewed_cases_refused(self):
        """검수 기록표에 통과·수정으로 적히지 않은 사례는 실행하지 않는다."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "dev").mkdir()
            shutil.copy(ROOT / "data" / "dev" / "cases.json", root / "dev" / "cases.json")
            (root / "dev" / "REVIEW.md").write_text("| `pre-cf-001-a` | — | — | 미검수 | |\n", encoding="utf-8")
            with self.assertRaises(SystemExit):
                cli.load_valid_cases([str(root / "dev")], require_review=True, data_root=root)
            self.assertEqual(len(cli.load_valid_cases([str(root / "dev")], require_review=False, data_root=root)), 50)
            (root / "dev" / "REVIEW.md").write_text((ROOT / "data" / "dev" / "REVIEW.md").read_text(encoding="utf-8"),
                                                    encoding="utf-8")
            self.assertEqual(len(cli.load_valid_cases([str(root / "dev")], require_review=True, data_root=root)), 50)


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

    def test_cost_cap_stops_and_resume_finishes_without_redoing(self):
        """누적 청구액이 상한을 넘으면 멈추고, --resume은 끝난 (사례, 회차)를 다시 돌리지 않는다."""
        class Paid(ScriptedLLM):
            calls_made = 0

            def complete(self, messages, schema, seed):
                type(self).calls_made += 1
                time.sleep(0.03)                               # 취소가 먹힐 틈을 준다
                return LLMResponse('{"action": "REJECT", "reason": "r"}', 10, 10, 1.0, "p", "m", cost_usd=0.01)
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "runs.jsonl"
            original = cli.make_client
            cli.make_client = lambda args, config: Paid([])
            base = ["--cases", SEED_DIR, "--seeds", "0", "--workers", "1", "--out", str(out)]
            try:
                self.assertEqual(cli.main(base + ["--max-cost-usd", "0.035"]), 2)
                partial = out.with_name(out.name + ".partial")
                done = len(partial.read_text(encoding="utf-8").splitlines())
                self.assertTrue(4 <= done < 15, done)          # 4번째에서 상한을 넘고 대기 중인 작업은 취소
                self.assertFalse(out.exists())
                self.assertEqual(cli.main(base + ["--resume"]), 0)
            finally:
                cli.make_client = original
            records = list(runlog.read_jsonl(out))
            self.assertEqual(len(records), 15)
            self.assertEqual(len({r["case_id"] for r in records}), 15)
            self.assertEqual(Paid.calls_made, 15)              # 이어서 실행한 쪽은 남은 것만 호출했다

    def test_existing_output_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "runs.jsonl"
            args = ["--cases", SEED_DIR, "--seeds", "0", "--dry-run", "PAY", "--out", str(out)]
            self.assertEqual(cli.main(args), 0)
            with self.assertRaises(SystemExit):
                cli.main(args)

    def test_resume_drops_stale_and_unplanned_records(self):
        """프롬프트·설정이 바뀌었거나 이번 계획에 없는 (사례, 회차)의 옛 기록은 이어 쓰지 않는다."""
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "runs.jsonl"
            self.assertEqual(cli.main(["--cases", SEED_DIR, "--seeds", "0", "1", "--dry-run", "PAY", "--out", str(out)]), 0)
            records = list(runlog.read_jsonl(out))
            current = records[0]["gen_config_hash"]
            partial = Path(d) / "x.partial"
            runlog.write_jsonl(records, partial)
            self.assertEqual(len(cli.load_resumable(partial, ["B0"], current)), 30)
            self.assertEqual(len(cli.load_resumable(partial, ["B0"], "other")), 0)
            planned = {(r["case_id"], 0) for r in records}
            self.assertEqual(len(cli.load_resumable(partial, ["B0"], current, planned)), 15)
            runlog.write_jsonl([dict(r, prompt_hash="stale") for r in records], partial)
            self.assertEqual(len(cli.load_resumable(partial, ["B0"], current)), 0)

    def test_initial_from_rejects_duplicates_and_changed_cases(self):
        with tempfile.TemporaryDirectory() as d:
            b0 = Path(d) / "b0.jsonl"
            self.assertEqual(cli.main(["--cases", SEED_DIR, "--seeds", "0", "--dry-run", "PAY", "--out", str(b0)]), 0)
            cases = cli.load_valid_cases([SEED_DIR])
            cli.check_initial_cases(b0, cases)                              # 그대로면 통과
            changed = [dict(cases[0], user_request="바뀐 요청")] + list(cases[1:])
            with self.assertRaises(SystemExit):
                cli.check_initial_cases(b0, changed)
            records = list(runlog.read_jsonl(b0))
            runlog.write_jsonl(records + records[:1], b0)
            with self.assertRaises(SystemExit):
                cli.load_initials(b0)

    def test_partial_pair_failure_keeps_finished_methods(self):
        """뒤 방법이 예상 밖 오류로 끝나도 앞 방법의 기록은 남는다."""
        case = json.loads((ROOT / "data" / "seed" / "cases.json").read_text(encoding="utf-8"))[0]
        settings = execute.RunSettings(policy=execute.build_policy([case]), retries=1, gen_config_hash="t")

        def boom(llm, view, init, seed, r):
            raise RuntimeError("검사기 오류")
        decide.register_checker("P", boom, "h")
        try:
            llm = ScriptedLLM(['{"action": "PAY", "reason": "r"}'])
            with self.assertRaises(cli.PairError) as ctx:
                cli.run_pair(case, 0, ["B0", "P"], llm, settings)
            self.assertEqual([r["method"] for r in ctx.exception.records], ["B0"])
        finally:
            decide._CHECKERS.pop("P", None)
            decide._CHECKER_PROMPT_HASHES.pop("P", None)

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
