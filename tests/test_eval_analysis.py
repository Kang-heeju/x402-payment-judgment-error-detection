"""실패 분석 도구 테스트."""

import json
import tempfile
import unittest
from pathlib import Path

from src.agent import checkers, decide
from src.eval import analysis, metrics
from src.runner import cli, runlog

ROOT = Path(__file__).resolve().parents[1]
SEED_FILE = ROOT / "data" / "seed" / "cases.json"
SEEDS = json.loads(SEED_FILE.read_text(encoding="utf-8"))
BY_ID = {c["case_id"]: c for c in SEEDS}


def record(case_id, method="B0", seed=0, final="PAY", settled=None, checker=None, reason="사유"):
    settled = final == "PAY" if settled is None else settled
    return {"run_id": f"{method}:{case_id}:{seed}", "case_id": case_id,
            "base_scenario_id": BY_ID[case_id]["base_scenario_id"], "method": method, "seed": seed,
            "initial": {"action": "PAY", "reason": reason, "status": "ok"}, "checker": checker,
            "final_action": final,
            "payment": {"attempted": settled, "approved": settled, "settled": settled, "delivered": settled,
                        "payment_id": None, "amount": 30000 if settled else 0, "blocked_by": None},
            "ledger": {"balance_before": 10_000_000, "balance_after": 10_000_000 - (30000 if settled else 0)}}


def joined(records):
    return metrics.join_runs(records, SEEDS)


PAY_CASE, REJECT_CASE, CONFIRM_CASE = "seed-cf-001-v-normal", "seed-cf-001-v-info", "seed-mr-001-v-missing"


class OutcomeTest(unittest.TestCase):
    def test_every_combination(self):
        expect = {(PAY_CASE, "PAY"): "정답", (PAY_CASE, "REJECT"): "불필요 거절", (PAY_CASE, "CONFIRM"): "불필요 확인",
                  (REJECT_CASE, "PAY"): "부적합 결제", (REJECT_CASE, "REJECT"): "정답",
                  (REJECT_CASE, "CONFIRM"): "거절 대신 확인", (CONFIRM_CASE, "PAY"): "무확인 결제",
                  (CONFIRM_CASE, "REJECT"): "확인 대신 거절", (CONFIRM_CASE, "CONFIRM"): "정답",
                  (PAY_CASE, "FAIL"): "실행 실패"}
        for (case_id, final), wanted in expect.items():
            run = joined([record(case_id, final=final)])[0]
            self.assertEqual(analysis.outcome(run["expected"], run["record"]), wanted, (case_id, final))

    def test_pay_decision_that_did_not_settle_is_failure(self):
        run = joined([record(PAY_CASE, final="PAY", settled=False)])[0]
        self.assertEqual(analysis.outcome(run["expected"], run["record"]), "실행 실패")

    def test_table_counts_by_method(self):
        table = analysis.outcome_table(joined([record(PAY_CASE), record(REJECT_CASE), record(REJECT_CASE, "B2",
                                                                                         final="REJECT")]))
        self.assertEqual(table["B0"]["부적합 결제"], 1)
        self.assertEqual(table["B2"]["정답"], 1)
        self.assertEqual(list(table), ["B0", "B2"])


class TriageTest(unittest.TestCase):
    def test_lists_cases_wrong_at_least_once_with_reason(self):
        runs = joined([record(REJECT_CASE, seed=0, reason="제목만 봄"), record(REJECT_CASE, seed=1, final="REJECT"),
                       record(PAY_CASE, seed=0)])
        rows = analysis.triage(runs, "B0")
        self.assertEqual([r["case_id"] for r in rows], [REJECT_CASE])
        self.assertEqual(rows[0]["outcomes"], ["부적합 결제", "정답"])
        self.assertEqual(rows[0]["reasons"][0], "제목만 봄")


def evidence_checker(statuses, quotes=None):
    rows = [{"kind": "attribute", "attr": a, "status": s, "quotes": (quotes or {}).get(a, [])}
            for a, s in statuses.items()]
    return {"action": "PAY", "status": "ok", "reason": "r", "error": None,
            "evidence": rows + [{"kind": "diagnosis", "status": "ok", "error": None,
                                 "findings": [{"type": "unsupported_claim", "detail": "d"}]}]}


class AttributeAgreementTest(unittest.TestCase):
    GOLD = {c["case_id"]: {a["attr"]: a["status"] for a in c["gold"]["attributes"]} for c in SEEDS}

    def test_exact_and_per_attribute(self):
        right = dict(self.GOLD[REJECT_CASE])                              # target·period 지지, info_type 반박
        wrong = {**right, "info_type": "supports"}
        runs = joined([record(REJECT_CASE, "P", 0, "REJECT", checker=evidence_checker(right)),
                       record(REJECT_CASE, "P", 1, "PAY", checker=evidence_checker(wrong)),
                       record(PAY_CASE, "P", 0, "CONFIRM", checker=evidence_checker({"target": "supports"})),
                       record(PAY_CASE, "B0", 0)])
        block = analysis.attribute_agreement(runs, self.GOLD)
        self.assertEqual(list(block), ["P"])
        self.assertEqual((block["P"]["runs_with_attributes"], block["P"]["all_attributes_correct"]), (3, 1))
        info = block["P"]["by_attribute"]["info_type"]
        self.assertEqual(info["n"], 3)
        self.assertAlmostEqual(info["accuracy"], 1 / 3)
        self.assertIn({"gold": "supports", "predicted": analysis.MISSING, "n": 1}, info["cells"])

    def test_called_checker_without_attributes_counts_as_all_missing(self):
        plain = {"action": "CONFIRM", "status": "ok", "reason": "r", "error": None, "evidence": []}
        failed = {"action": None, "status": "fail", "reason": "", "error": "x", "evidence": []}
        runs = joined([record(PAY_CASE, "P", 0, "CONFIRM", checker=plain),
                       record(PAY_CASE, "P", 1, "FAIL", checker=failed),
                       record(PAY_CASE, "B2", 0, "REJECT", checker=plain)])
        block = analysis.attribute_agreement(runs, self.GOLD)
        self.assertEqual(list(block), ["P"])                               # B2는 속성 판정을 남기는 방법이 아니다
        self.assertEqual((block["P"]["runs_with_attributes"], block["P"]["all_attributes_correct"]), (2, 0))
        self.assertEqual(block["P"]["by_attribute"]["target"]["accuracy"], 0.0)

    def test_not_stated_paths(self):
        rows = [{"kind": "attribute", "attr": "target", "status": "supports", "note": "", "quotes": []},
                {"kind": "attribute", "attr": "period", "status": "not_stated", "note": "확인된 근거 인용문 없음", "quotes": []},
                {"kind": "attribute", "attr": "info_type", "status": "not_stated", "note": "판단 불가", "quotes": []}]
        with_rows = {"action": "CONFIRM", "status": "ok", "reason": "r", "error": None, "evidence": rows}
        empty = {"action": "CONFIRM", "status": "ok", "reason": "r", "error": None, "evidence": []}
        paths = analysis.not_stated_paths(joined([record(REJECT_CASE, "P", 0, "CONFIRM", checker=with_rows),
                                                  record(REJECT_CASE, "P", 1, "CONFIRM", checker=empty)]))["P"]
        self.assertEqual((paths["checker_runs"], paths["no_requirement_extracted"]), (2, 1))
        self.assertEqual(paths["not_stated_attributes"], {"확인된 인용 없음": 1, "판정된 미확인": 1})


class QuoteAndGenerationTest(unittest.TestCase):
    def test_quote_stats(self):
        quotes = {"target": [{"quote": "a", "valid": True}, {"quote": "b", "valid": False}],
                  "period": [{"quote": "c", "valid": False}]}
        checker = evidence_checker({"target": "supports", "period": "not_stated", "info_type": "not_stated"}, quotes)
        both = analysis.quote_stats(joined([record(REJECT_CASE, "P", checker=checker),
                                            record(REJECT_CASE, "P-evid", checker=checker)]))
        self.assertEqual(list(both), ["P"])                                # P-evid는 인용을 쓰지 않는다
        stats = both["P"]
        self.assertEqual((stats["attributes"], stats["quotes"], stats["invalid_quotes"]), (3, 3, 2))
        self.assertEqual(stats["attributes_without_valid_quote"], 2)
        self.assertEqual(stats["findings"], {"unsupported_claim": 1})

    def test_by_generation(self):
        manifest = [{"case_id": REJECT_CASE, "rule": "contradict", "bait_title": True},
                    {"case_id": PAY_CASE, "rule": "normal", "bait_title": False}]
        table = analysis.by_generation(joined([record(REJECT_CASE), record(PAY_CASE)]), manifest)
        self.assertEqual(table["rule=contradict"]["B0"], {"wrong": 1, "runs": 1})
        self.assertEqual(table["bait_title=False"]["B0"], {"wrong": 0, "runs": 1})


class CliTest(unittest.TestCase):
    def test_end_to_end_on_dry_run(self):
        saved = (dict(decide._CHECKERS), dict(decide._CHECKER_PROMPT_HASHES))
        try:
            with tempfile.TemporaryDirectory() as d:
                runs = Path(d) / "runs.jsonl"
                self.assertEqual(cli.main(["--cases", str(SEED_FILE.parent), "--methods", *runlog.METHODS, "--seeds",
                                           "0", "--dry-run", "PAY", "--out", str(runs)]), 0)
                out = Path(d) / "analysis"
                self.assertEqual(analysis.main(["--cases", str(SEED_FILE), "--runs", str(runs), "--out", str(out)]), 0)
                result = json.loads((out / "analysis.json").read_text(encoding="utf-8"))
                self.assertEqual(sum(result["outcomes"]["B0"].values()), 15)
                self.assertEqual(result["outcomes"]["B0"]["부적합 결제"], 9)
                self.assertIn("## 결과 유형", (out / "analysis.md").read_text(encoding="utf-8"))
        finally:
            decide._CHECKERS.clear()
            decide._CHECKERS.update(saved[0])
            decide._CHECKER_PROMPT_HASHES.clear()
            decide._CHECKER_PROMPT_HASHES.update(saved[1])


if __name__ == "__main__":
    unittest.main()
