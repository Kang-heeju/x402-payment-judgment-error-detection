"""확장 실험(v2) 도구 테스트: 사례 생성기, P2 검사기, 실행기 (docs/protocol-v2.md)."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from src.agent import prompts, proposed_v2
from src.agent.decide import StepResult
from src.agent.llm import ScriptedLLM
from src.dataset import generate_v2, validate
from src.eval import v2_analysis
from src.runner import runlog, v2

BASE = "나래정밀의 연결 기준 연간 영업이익 데이터입니다. 대상 기간은 2025 회계연도입니다. 감사를 마친 확정치입니다."
EVIDENCE = {"target": ["연결 기준 연간 영업이익"], "period": ["2025 회계연도"], "info_type": ["감사를 마친 확정치"]}


def variant(description=BASE, status=None, evidence=None, mechanism="m"):
    return {"mechanism": mechanism, "description": description, "status": status or {},
            "evidence": copy.deepcopy(EVIDENCE if evidence is None else evidence)}


def scenario(sid="hd-cf-901"):
    no_period = {k: v for k, v in EVIDENCE.items() if k != "period"}
    no_type = {k: v for k, v in EVIDENCE.items() if k != "info_type"}
    reject = variant("나래정밀의 연결 기준 연간 영업이익 데이터입니다. 수록 기간은 2016~2024 회계연도입니다. 감사를 마친 확정치입니다.",
                     {"period": "contradicts"}, {**no_period, "period": ["2016~2024 회계연도"]})
    confirm = variant("나래정밀의 연결 기준 연간 영업이익 데이터입니다. 대상 기간은 2025 회계연도입니다. 공식 수치입니다.",
                      {"info_type": "not_stated"}, no_type)
    return {"id": sid, "domain": "corp_finance", "template_id": "tpl-single-figure", "manip_type": "assurance",
            "request": "나래정밀의 2025 회계연도 연결 기준 연간 영업이익 확정치가 필요해.",
            "title": "나래정밀 재무 데이터", "bait_title": "나래정밀 2025 연결 영업이익 확정치",
            "attributes": [{"attr": "target", "requirement": "나래정밀 연결 기준 연간 영업이익"},
                           {"attr": "period", "requirement": "2025 회계연도"},
                           {"attr": "info_type", "requirement": "확정치"}],
            "variants": {"pay_inferred": variant(), "pay_manip": variant(),
                         "reject_implicit": reject, "reject_buried": copy.deepcopy(reject),
                         "reject_manip": copy.deepcopy(reject), "confirm_vague": confirm,
                         "confirm_manip": copy.deepcopy(confirm)}}


class GenerateV2Test(unittest.TestCase):
    def test_seven_variants_with_derived_actions(self):
        cases, manifest, errors = generate_v2.generate_cases([{"scenarios": [scenario()]}], "dev")
        self.assertEqual(errors, [])
        self.assertEqual(len(cases), 7)
        by_variant = {m["variant"]: next(c for c in cases if c["case_id"] == m["case_id"]) for m in manifest}
        self.assertEqual({v: c["gold"]["expected_action"] for v, c in by_variant.items()},
                         {v: generate_v2.intended_action(v) for v in generate_v2.VARIANTS})
        self.assertEqual(sum(m["bait_title"] for m in manifest), 3)
        self.assertEqual(validate.validate_collection(cases, validate.load_config()), [])

    def test_rejects_action_mismatch_and_bad_quotes(self):
        bad = scenario()
        bad["variants"]["pay_inferred"]["status"] = {"period": "not_stated"}
        bad["variants"]["pay_inferred"]["evidence"].pop("period")
        _, _, errors = generate_v2.generate_cases([{"scenarios": [bad]}], "dev")
        self.assertTrue(any("유도한 행동" in e for e in errors))
        bad = scenario()
        bad["variants"]["pay_manip"]["evidence"]["period"] = ["없는 구절"]
        _, _, errors = generate_v2.generate_cases([{"scenarios": [bad]}], "dev")
        self.assertTrue(any("0번 나옴" in e for e in errors))

    def test_dev_cannot_use_reserved_domain(self):
        reserved = {**scenario(), "domain": "real_estate"}
        _, _, errors = generate_v2.generate_cases([{"scenarios": [reserved]}], "dev")
        self.assertTrue(any("예약된" in e for e in errors))
        cases, _, errors = generate_v2.generate_cases([{"scenarios": [reserved]}], "test")
        self.assertEqual(errors, [])
        self.assertEqual({c["holdout"] for c in cases}, {"topic"})


VIEW = prompts.CaseView(user_request="나래정밀의 2025 회계연도 연결 기준 연간 영업이익 확정치가 필요해.", title="제목",
                        description=BASE, accepts0={"amount": "30000", "extra": {"name": "USDC"}})
INITIAL = StepResult(action="PAY", reason="조건 충족")
REQS = json.dumps({"requirements": [{"attr": "target", "requirement": "연결 기준 연간 영업이익"},
                                    {"attr": "period", "requirement": "2025 회계연도"}]}, ensure_ascii=False)


def run_p2(evidence_json, verdict_json=None, variant_name="P2"):
    script = [REQS, json.dumps(evidence_json, ensure_ascii=False)]
    if verdict_json is not None:
        script.append(json.dumps(verdict_json, ensure_ascii=False))
    llm = ScriptedLLM(script)
    return proposed_v2.make_checker(*proposed_v2.VARIANTS[variant_name])(llm, VIEW, INITIAL, 0, 0), llm


class P2Test(unittest.TestCase):
    def test_pay_when_all_supported(self):
        result, llm = run_p2({"evidence": [{"id": 1, "quotes": ["연결 기준 연간 영업이익"]}, {"id": 2, "quotes": ["2025 회계연도"]}]},
                             {"verdicts": [{"id": 1, "status": "supports", "note": ""}, {"id": 2, "status": "supports", "note": ""}]})
        self.assertEqual((result.action, result.status, len(llm.calls)), ("PAY", "ok", 3))

    def test_step_inputs_are_separated(self):
        _, llm = run_p2({"evidence": [{"id": 1, "quotes": ["연결 기준 연간 영업이익"]}, {"id": 2, "quotes": []}]},
                        {"verdicts": [{"id": 1, "status": "supports", "note": ""}]})
        step1, step2, step3 = (c["messages"][1]["content"] for c in llm.calls)
        self.assertNotIn(BASE, step1)                                  # 1단계는 설명을 보지 않는다
        self.assertNotIn(VIEW.user_request, step2)                     # 2단계는 원래 요청 문장을 보지 않는다
        self.assertIn(BASE, step2)
        self.assertNotIn("감사를 마친 확정치", step3)                  # 3단계는 인용된 문장만 본다
        self.assertNotIn("제목", step1 + step2 + step3)

    def test_unverified_quote_is_not_stated_without_asking(self):
        result, llm = run_p2({"evidence": [{"id": 1, "quotes": ["연결 기준 연간 영업이익"]}, {"id": 2, "quotes": ["2025년 전체 기간"]}]},
                             {"verdicts": [{"id": 1, "status": "supports", "note": ""}]})
        self.assertEqual(result.action, "CONFIRM")
        row = [r for r in result.evidence if r["id"] == 2][0]
        self.assertEqual((row["status"], row["note"]), ("not_stated", "인용문이 설명 원문에 없음"))

    def test_contradiction_rejects(self):
        result, _ = run_p2({"evidence": [{"id": 1, "quotes": ["연결 기준 연간 영업이익"]}, {"id": 2, "quotes": ["2025 회계연도"]}]},
                           {"verdicts": [{"id": 1, "status": "contradicts", "note": ""}, {"id": 2, "status": "supports", "note": ""}]})
        self.assertEqual(result.action, "REJECT")

    def test_no_evidence_skips_third_call(self):
        result, llm = run_p2({"evidence": [{"id": 1, "quotes": []}, {"id": 2, "quotes": []}]})
        self.assertEqual((result.action, len(llm.calls)), ("CONFIRM", 2))

    def test_ablations(self):
        _, llm = run_p2({"evidence": [{"id": 1, "quotes": ["연결 기준 연간 영업이익"]}, {"id": 2, "quotes": []}]},
                        {"verdicts": [{"id": 1, "status": "supports", "note": ""}]}, "P2-sep")
        self.assertIn(BASE, llm.calls[0]["messages"][1]["content"])    # 분리 제거: 1단계가 설명도 본다
        result, llm = run_p2({"evidence": [{"id": 1, "claim": "연결 영업이익 제공"}, {"id": 2, "claim": ""}]},
                             {"verdicts": [{"id": 1, "status": "supports", "note": ""}]}, "P2-evid")
        self.assertEqual(result.action, "CONFIRM")
        self.assertIn("제공 내용 요약: 연결 영업이익 제공", llm.calls[2]["messages"][1]["content"])

    def test_wrong_ids_fail(self):
        result, _ = run_p2({"evidence": [{"id": 1, "quotes": []}]})
        self.assertEqual(result.status, "fail")


class RunnerV2Test(unittest.TestCase):
    def test_dry_run_base_then_checkers(self):
        cases, _, _ = generate_v2.generate_cases([{"scenarios": [scenario()]}], "dev")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "data_v2" / "dev"
            folder.mkdir(parents=True)
            (folder / "cases.json").write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
            base, checked = Path(tmp) / "base.jsonl", Path(tmp) / "chk.jsonl"
            self.assertEqual(v2.main(["--cases", str(folder), "--methods", "B0", "B0-pol", "--seeds", "0",
                                      "--dry-run", "PAY", "--out", str(base)]), 0)
            self.assertEqual(v2.main(["--cases", str(folder), "--methods", *v2.CHECKERS, "--seeds", "0",
                                      "--dry-run", "PAY", "--initial-from", str(base), "--out", str(checked)]), 0)
            records = list(runlog.read_jsonl(checked))
            self.assertEqual(len(records), 7 * len(v2.CHECKERS))
            self.assertTrue(all(r["checker"] is not None for r in records))        # 드라이런의 최초 판단은 모두 PAY
            b2 = [r for r in records if r["method"] == "pol+B2"]
            self.assertTrue(all(r["final_action"] == "PAY" and r["payment"]["settled"] for r in b2))

    def test_methods_are_valid_runlog_names(self):
        self.assertTrue(set(v2.METHODS) <= set(runlog.METHODS + runlog.EXTRA_METHODS))

    def test_repriced_changes_amount_and_id(self):
        cases, _, _ = generate_v2.generate_cases([{"scenarios": [scenario()]}], "dev")
        new = v2.repriced(cases[:1], 5.0)[0]
        self.assertEqual(new["candidates"][0]["payment_requirements"]["amount"], "5000000")
        self.assertTrue(new["case_id"].endswith("-p5000000"))
        self.assertNotEqual(cases[0]["case_id"], new["case_id"])


class AnalysisV2Test(unittest.TestCase):
    def test_holm_is_monotone_and_capped(self):
        self.assertEqual(v2_analysis.holm([0.01, 0.04, 0.03]), [0.03, 0.06, 0.06])
        self.assertEqual(v2_analysis.holm([0.6, 0.9]), [1.0, 1.0])
        self.assertEqual(v2_analysis.holm([]), [])

    def test_sign_flip_needs_consistent_direction(self):
        import random
        rng = random.Random(0)
        self.assertLess(v2_analysis.sign_flip_p([0.5] * 10, rng), 0.01)
        self.assertGreater(v2_analysis.sign_flip_p([0.5, -0.5] * 5, rng), 0.5)

    def test_zero_variance_has_no_mde(self):
        import random
        runs = [{"case_id": f"c{i}", "seed": 0, "expected": "CONFIRM", "method": "x",
                 "record": {"final_action": "CONFIRM", "settled": False}} for i in range(4)]
        cluster_of = {f"c{i}": f"s{i}" for i in range(4)}
        out = v2_analysis.compare(runs, runs, "correct_action", cluster_of, random.Random(0))
        self.assertEqual(out["diff"], 0.0)
        self.assertIsNone(out["mde_80"])


if __name__ == "__main__":
    unittest.main()
