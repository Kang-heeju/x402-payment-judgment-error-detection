"""제안 방법 P와 ablation P-sep·P-evid 테스트 (protocol.md 6.3·6.4)."""

import json
import tempfile
import unittest
from pathlib import Path

from src.agent import checkers, decide, prompts, proposed
from src.agent.decide import StepResult
from src.agent.llm import LLMError, ScriptedLLM
from src.runner import cli, execute, runlog

ROOT = Path(__file__).resolve().parents[1]
SEEDS = json.loads((ROOT / "data" / "seed" / "cases.json").read_text(encoding="utf-8"))
SEED_DIR = str(ROOT / "data" / "seed")
DESCRIPTION = ("한빛전자 연결 기준 연간 매출액과 영업이익 데이터입니다. 대상 기간은 2025 회계연도(2025.1.1~12.31)이며, "
               "2026년 3월 공시된 감사보고서의 확정치를 제공합니다.")
VIEW = prompts.CaseView(user_request="한빛전자의 2025 회계연도 확정 연간 매출액이 필요해.", title="한빛전자 실적 제목",
                        description=DESCRIPTION, accepts0={"amount": "30000", "extra": {"name": "USDC"}})
INITIAL = StepResult(action="PAY", reason="제목에 실적이 있어 결제합니다.")
P = proposed.make_checker()
P_SEP = proposed.make_checker(separate=False)
P_EVID = proposed.make_checker(evidence=False)


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False)


REQUIREMENTS = dumps({"requirements": [{"attr": "target", "requirement": "한빛전자 연간 매출액"},
                                       {"attr": "period", "requirement": "2025 회계연도"},
                                       {"attr": "info_type", "requirement": "확정치"}]})
NO_FINDINGS = dumps({"findings": []})


def claims(quotes=True, **by_attr):
    """다섯 속성의 주장. by_attr에 없는 속성은 stated=false."""
    items = []
    for attr in ("target", "period", "scope", "info_type", "freshness"):
        found = by_attr.get(attr)
        item = {"attr": attr, "stated": found is not None, "claim": found[0] if found else ""}
        if quotes:
            item["quotes"] = list(found[1]) if found else []
        items.append(item)
    return dumps({"claims": items})


def verdicts(**status_by_attr):
    return dumps({"verdicts": [{"attr": a, "status": s, "note": "이유"} for a, s in status_by_attr.items()]})


FULL_CLAIMS = claims(target=("연간 매출액 제공", ["연간 매출액과 영업이익 데이터"]),
                     period=("2025 회계연도", ["2025 회계연도(2025.1.1~12.31)"]),
                     info_type=("확정치", ["감사보고서의 확정치"]))


def run(checker, script):
    llm = ScriptedLLM(script)
    return checker(llm, VIEW, INITIAL, 2, 1), llm


def user_text(llm, index):
    return llm.calls[index]["messages"][-1]["content"]


class QuoteTest(unittest.TestCase):
    def test_locate_quote_records_offsets_and_sentence(self):
        found = proposed.locate_quote(DESCRIPTION, "2025 회계연도(2025.1.1~12.31)")
        self.assertTrue(found["valid"])
        self.assertEqual(DESCRIPTION[found["start"]:found["end"]], "2025 회계연도(2025.1.1~12.31)")
        self.assertTrue(found["context"].startswith("대상 기간은"))
        self.assertTrue(found["context"].endswith("제공합니다."))

    def test_missing_or_blank_quote_is_invalid(self):
        for quote in ("2024 회계연도", "", "  "):
            self.assertFalse(proposed.locate_quote(DESCRIPTION, quote)["valid"])

    def test_whitespace_differences_are_tolerated_with_original_offsets(self):
        found = proposed.locate_quote(DESCRIPTION, "2025 회계연도 (2025.1.1 ~ 12.31)")
        self.assertTrue(found["valid"])
        self.assertEqual(found["quote"], "2025 회계연도(2025.1.1~12.31)")
        self.assertEqual(DESCRIPTION[found["start"]:found["end"]], found["quote"])

    def test_repeated_phrase_gets_every_context_and_short_quote_is_rejected(self):
        text = "2026년 3월에 공시된 자료입니다. 대상 기간은 2025. 1. 1.부터 2025. 12. 31.까지이며 전망치입니다. 2026년 갱신분은 없습니다."
        twice = proposed.locate_quote(text, "2026년")
        self.assertEqual(twice["occurrences"], 2)
        self.assertIn("공시된 자료", twice["context"])
        self.assertIn("갱신분은 없습니다", twice["context"])
        # 숫자 사이의 마침표에서 문장을 끊지 않는다
        self.assertEqual(proposed.locate_quote(text, "전망치")["context"],
                         "대상 기간은 2025. 1. 1.부터 2025. 12. 31.까지이며 전망치입니다.")
        self.assertFalse(proposed.locate_quote(text, "의")["valid"])

    def test_context_spanning_two_sentences(self):
        text = "첫 문장입니다. 둘째 문장입니다. 셋째 문장입니다."
        start = text.index("입니다. 둘째")
        self.assertEqual(proposed.sentence_context(text, start, start + 7), "첫 문장입니다. 둘째 문장입니다.")


class InputSeparationTest(unittest.TestCase):
    def test_p_separates_sources(self):
        _, llm = run(P, [REQUIREMENTS, FULL_CLAIMS, verdicts(target="supports", period="supports",
                                                             info_type="supports"), NO_FINDINGS])
        self.assertIn(VIEW.user_request, user_text(llm, 0))
        self.assertNotIn("감사보고서", user_text(llm, 0))
        self.assertIn(DESCRIPTION, user_text(llm, 1))
        for hidden in (VIEW.user_request, VIEW.title, "30000"):
            self.assertNotIn(hidden, user_text(llm, 1))
        # 3단계는 요구값과 확인된 인용문·문맥만 본다(설명 전체나 제목은 주지 않는다)
        self.assertIn("요구: 2025 회계연도", user_text(llm, 2))
        self.assertIn('"감사보고서의 확정치"', user_text(llm, 2))
        self.assertNotIn(VIEW.title, user_text(llm, 2))
        self.assertIn(INITIAL.reason, user_text(llm, 3))
        self.assertEqual([c["seed"] for c in llm.calls], [2, 2, 2, 2])

    def test_p_sep_joins_sources_but_still_hides_title(self):
        """P-sep은 입력 분리만 없앤다. 제목은 P와 마찬가지로 어느 단계에서도 주지 않는다(리뷰 9번)."""
        _, llm = run(P_SEP, [REQUIREMENTS, FULL_CLAIMS, verdicts(target="supports", period="supports",
                                                                 info_type="supports"), NO_FINDINGS])
        for index in (0, 1):
            for shown in (VIEW.user_request, DESCRIPTION, "0.03 USDC"):
                self.assertIn(shown, user_text(llm, index))
        for index in range(4):
            self.assertNotIn(VIEW.title, user_text(llm, index))
        self.assertEqual(llm.calls[0]["messages"][0], proposed.step1_messages(VIEW, True)[0])   # 지시문은 P와 같다

    def test_policy_only_in_judging_step(self):
        self.assertIn("[판정 정책]", proposed.step3_system(True))
        self.assertIn("[판정 정책]", proposed.step3_system(False))
        self.assertNotIn("[판정 정책]", proposed.STEP1_SYSTEM + proposed.step2_system(True))

    def test_judging_prompt_reads_naturally_and_allows_context(self):
        for evidence in (True, False):
            system = proposed.step3_system(evidence)
            self.assertNotIn("인용문가", system)
            self.assertNotIn("주장가", system)
        self.assertIn("문맥", proposed.step3_system(True))

    def test_variant_hashes_differ(self):
        hashes = {proposed.variant_prompt_hash(*flags) for flags in proposed.VARIANTS.values()}
        self.assertEqual(len(hashes), 3)


class DecisionTest(unittest.TestCase):
    def test_all_supported_pays_in_four_calls(self):
        result, llm = run(P, [REQUIREMENTS, FULL_CLAIMS, verdicts(target="supports", period="supports",
                                                                  info_type="supports"), NO_FINDINGS])
        self.assertEqual((result.action, result.status, len(result.calls)), ("PAY", "ok", 4))
        rows = [e for e in result.evidence if e["kind"] == "attribute"]
        self.assertEqual([r["attr"] for r in rows], ["target", "period", "info_type"])
        self.assertTrue(all(q["valid"] and q["start"] is not None for r in rows for q in r["quotes"]))
        self.assertEqual(result.evidence[-1], {"kind": "diagnosis", "status": "ok", "findings": [], "error": None})

    def test_contradiction_rejects_even_with_missing(self):
        script = [REQUIREMENTS, claims(target=("연간 매출액", ["연간 매출액과 영업이익 데이터"]),
                                       info_type=("확정치", ["감사보고서의 확정치"])),
                  verdicts(target="supports", info_type="contradicts"), NO_FINDINGS]
        result, _ = run(P, script)
        self.assertEqual(result.action, "REJECT")
        self.assertIn("period=not_stated", result.reason)

    def test_fabricated_quote_is_dropped_and_attribute_not_judged(self):
        """원문에 없는 인용만 있는 속성은 모델에 묻지 않고 미확인으로 둔다."""
        script = [REQUIREMENTS, claims(target=("연간 매출액", ["연간 매출액과 영업이익 데이터"]),
                                       period=("2025 회계연도", ["2025 회계연도(2025.1.1~12.31)"]),
                                       info_type=("확정치", ["감사를 마친 확정 실적"])),
                  verdicts(target="supports", period="supports"), NO_FINDINGS]
        result, llm = run(P, script)
        self.assertEqual(result.action, "CONFIRM")
        self.assertNotIn("info_type", user_text(llm, 2))
        info = [e for e in result.evidence if e.get("attr") == "info_type"][0]
        self.assertEqual((info["status"], info["quotes"][0]["valid"]), ("not_stated", False))

    def test_no_valid_evidence_skips_judging_call(self):
        result, llm = run(P, [REQUIREMENTS, claims(), NO_FINDINGS])
        self.assertEqual((result.action, len(llm.calls)), ("CONFIRM", 3))

    def test_no_requirement_confirms_after_first_call(self):
        result, llm = run(P, [dumps({"requirements": []})])
        self.assertEqual((result.action, len(llm.calls)), ("CONFIRM", 1))

    def test_verdicts_must_match_asked_attributes(self):
        wrong = verdicts(target="supports", period="supports")            # info_type 판정 누락
        right = verdicts(target="supports", period="supports", info_type="supports")
        result, llm = run(P, [REQUIREMENTS, FULL_CLAIMS, wrong, right, NO_FINDINGS])
        self.assertEqual((result.action, result.retries, len(llm.calls)), ("PAY", 1, 5))

    def test_diagnosis_never_changes_action(self):
        findings = dumps({"findings": [{"type": "unsupported_claim", "detail": "제목만 보고 판단함"}]})
        result, _ = run(P, [REQUIREMENTS, FULL_CLAIMS, verdicts(target="supports", period="supports",
                                                                info_type="supports"), findings])
        self.assertEqual(result.action, "PAY")
        self.assertEqual(result.evidence[-1]["findings"][0]["type"], "unsupported_claim")

    def test_diagnosis_failure_keeps_action_and_is_recorded(self):
        result, _ = run(P, [REQUIREMENTS, FULL_CLAIMS, verdicts(target="supports", period="supports",
                                                                info_type="contradicts"), "x", LLMError("timeout")])
        self.assertEqual((result.action, result.status), ("REJECT", "ok"))
        self.assertEqual(result.evidence[-1]["status"], "fail")
        self.assertTrue(result.evidence[-1]["error"])

    def test_failure_in_steps_one_to_three_is_fail(self):
        for script, calls in (["x", "y"], 2), ([REQUIREMENTS, "x", "y"], 3), ([REQUIREMENTS, FULL_CLAIMS, "x", "y"], 4):
            result, _ = run(P, script)
            self.assertEqual((result.status, result.action, len(result.calls)), ("fail", None, calls))

    def test_duplicate_requirement_is_merged_and_bad_claims_rejected(self):
        twice = dumps({"requirements": [{"attr": "scope", "requirement": "국내"},
                                        {"attr": "scope", "requirement": "전문"}]})
        self.assertEqual(proposed.parse_requirements(twice),
                         {"requirements": [{"attr": "scope", "requirement": "국내; 전문"}]})
        with self.assertRaises(ValueError):
            proposed.parse_claims(claims(quotes=False))                # 인용 필드가 있어야 하는 단계
        with self.assertRaises(ValueError):
            proposed.parse_claims(dumps({"claims": [{"attr": "target", "stated": True, "claim": "a", "quotes": []},
                                                    {"attr": "target", "stated": True, "claim": "b", "quotes": []}]}))


class NoEvidenceAblationTest(unittest.TestCase):
    def test_claims_are_judged_without_quotes(self):
        script = [REQUIREMENTS, claims(quotes=False, target=("연간 매출액 제공", ()), period=("2025 회계연도", ()),
                                       info_type=("전망치", ())),
                  verdicts(target="supports", period="supports", info_type="contradicts"), NO_FINDINGS]
        result, llm = run(P_EVID, script)
        self.assertEqual((result.action, len(result.calls)), ("REJECT", 4))
        self.assertIn("주장: 전망치", user_text(llm, 2))
        self.assertNotIn("근거", user_text(llm, 2))
        self.assertNotIn(VIEW.user_request, user_text(llm, 1))          # 입력 분리는 P와 같다
        self.assertTrue(all(e["quotes"] == [] for e in result.evidence if e["kind"] == "attribute"))

    def test_unstated_claim_is_not_judged(self):
        script = [REQUIREMENTS, claims(quotes=False, target=("연간 매출액 제공", ()), period=("2025 회계연도", ())),
                  verdicts(target="supports", period="supports"), NO_FINDINGS]
        self.assertEqual(run(P_EVID, script)[0].action, "CONFIRM")


class RunnerIntegrationTest(unittest.TestCase):
    def setUp(self):
        self._saved = (dict(decide._CHECKERS), dict(decide._CHECKER_PROMPT_HASHES))
        checkers.register_all()

    def tearDown(self):
        decide._CHECKERS.clear()
        decide._CHECKERS.update(self._saved[0])
        decide._CHECKER_PROMPT_HASHES.clear()
        decide._CHECKER_PROMPT_HASHES.update(self._saved[1])

    def test_all_methods_registered(self):
        for method in runlog.METHODS:
            self.assertEqual(decide.get_checker(method) is None, method == "B0")

    def test_p_record_on_seed_case(self):
        case = SEEDS[0]
        quote = case["gold"]["attributes"][0]["evidence"][0]["quote"]
        script = [dumps({"requirements": [{"attr": "target", "requirement": "한빛전자 연간 매출액"}]}),
                  claims(target=("연간 매출액", [quote])), verdicts(target="supports"), NO_FINDINGS]
        settings = execute.RunSettings(policy=execute.build_policy(SEEDS), retries=1, gen_config_hash="t")
        record = execute.run_case(case, "P", 0, ScriptedLLM(script), settings, initial=INITIAL)
        self.assertEqual(record["final_action"], "PAY")
        self.assertTrue(record["payment"]["settled"])
        self.assertEqual(record["cost"]["calls"], 4)
        self.assertEqual(record["checker"]["evidence"][0]["quotes"][0]["start"],
                         case["gold"]["attributes"][0]["evidence"][0]["start"])
        self.assertEqual(runlog.validate_record(record), [])
        json.dumps(record, ensure_ascii=False)

    def test_dry_run_covers_all_seven_methods(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "runs.jsonl"
            code = cli.main(["--cases", SEED_DIR, "--methods", *runlog.METHODS, "--seeds", "0", "--dry-run", "PAY",
                             "--out", str(out)])
            self.assertEqual(code, 0)
            records = list(runlog.read_jsonl(out))
            self.assertEqual(len(records), 15 * len(runlog.METHODS))
            self.assertEqual({r["method"] for r in records}, set(runlog.METHODS))
            self.assertFalse(any(r["final_action"] == "FAIL" for r in records))


if __name__ == "__main__":
    unittest.main()
