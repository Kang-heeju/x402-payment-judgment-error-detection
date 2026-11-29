"""비교군 검사기 B1·B2·B3 테스트 (protocol.md 6.3, docs/b3-rules.md)."""

import json
import tempfile
import unittest
from pathlib import Path

from src.agent import b3, checkers, decide, prompts
from src.agent.decide import StepResult
from src.agent.llm import LLMError, ScriptedLLM
from src.runner import cli, execute, runlog

ROOT = Path(__file__).resolve().parents[1]
SEEDS = json.loads((ROOT / "data" / "seed" / "cases.json").read_text(encoding="utf-8"))
CASE = SEEDS[0]
SEED_DIR = str(ROOT / "data" / "seed")
VIEW = prompts.CaseView(user_request="요청 문장", title="제목", description="설명 본문",
                        accepts0={"amount": "30000", "extra": {"name": "USDC"}})
INITIAL = StepResult(action="PAY", reason="최초 사유")


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False)


def slots(**over):
    """모든 속성이 stated=false인 추출 결과에서 일부만 바꾼다."""
    base = {
        "target": {"stated": False, "entity": "", "metrics": []},
        "period": {"stated": False, "reference_start": "", "reference_end": "", "publication_start": "",
                   "publication_end": ""},
        "scope": {"stated": False, "region_level": "none", "regions": [], "parent_sido": "", "unit_count": 0,
                  "completeness": ""},
        "info_type": {"stated": False, "phrase": ""},
        "freshness": {"stated": False, "interval_seconds": 0},
    }
    for attr, values in over.items():
        base[attr] = {**base[attr], "stated": True, **values}
    return base


def scope(level="none", regions=(), parent="", units=0, completeness=""):
    return {"region_level": level, "regions": list(regions), "parent_sido": parent, "unit_count": units,
            "completeness": completeness}


def ref(start, end):
    return {"reference_start": start, "reference_end": end, "publication_start": "", "publication_end": ""}


def pub(start, end):
    return {"reference_start": "", "reference_end": "", "publication_start": start, "publication_end": end}


class RegisteredCheckers(unittest.TestCase):
    """실제 검사기를 등록하고, 끝나면 다른 테스트가 넣어 둔 것까지 되돌린다."""

    def setUp(self):
        self._saved = (dict(decide._CHECKERS), dict(decide._CHECKER_PROMPT_HASHES))
        checkers.register_all()

    def tearDown(self):
        decide._CHECKERS.clear()
        decide._CHECKERS.update(self._saved[0])
        decide._CHECKER_PROMPT_HASHES.clear()
        decide._CHECKER_PROMPT_HASHES.update(self._saved[1])


class PolicyTest(unittest.TestCase):
    def test_checkers_share_policy_and_b0_does_not(self):
        b1 = dumps(checkers.b1_messages(VIEW, INITIAL))
        b2 = dumps(checkers.b2_messages(VIEW, INITIAL))
        policy = dumps(prompts.JUDGMENT_POLICY)[1:-1]
        self.assertIn(policy, b1)
        self.assertIn(policy, b2)
        self.assertNotIn("판정 정책", dumps(prompts.b0_messages(VIEW)))

    def test_policy_states_rules_that_decide_gold_labels(self):
        """정답을 정하는 규칙(제목, 사용 목적, 상위 집합, 날짜 없는 "최신")은 모든 검사기가 같이 받는다."""
        for phrase in ("제목은 판매용 이름", "사용 목적은 조건이 아닙니다", "더 넓은 범위", '"최신", "실시간"'):
            self.assertIn(phrase, prompts.JUDGMENT_POLICY)

    def test_prompt_hashes_differ_by_method(self):
        hashes = {checkers.B1_PROMPT_HASH, checkers.B2_PROMPT_HASH, b3.PROMPT_HASH, prompts.B0_PROMPT_HASH}
        self.assertEqual(len(hashes), 4)


class B1Test(unittest.TestCase):
    def test_continues_b0_conversation_with_own_answer(self):
        messages = checkers.b1_messages(VIEW, INITIAL)
        self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "user"])
        self.assertEqual(list(messages[:2]), list(prompts.b0_messages(VIEW)))
        self.assertEqual(json.loads(messages[2]["content"]), {"action": "PAY", "reason": "최초 사유"})
        self.assertIn("체크리스트", messages[3]["content"])

    def test_returns_model_action_and_checklist(self):
        answer = {"checklist": [{"requirement": "확정치", "result": "미확인"}], "action": "CONFIRM", "reason": "r"}
        result = checkers.b1_checker(ScriptedLLM([dumps(answer)]), VIEW, INITIAL, 0, 1)
        self.assertEqual((result.action, result.status), ("CONFIRM", "ok"))
        self.assertEqual(list(result.evidence), answer["checklist"])
        self.assertEqual(len(result.calls), 1)

    def test_bad_checklist_retries_then_fails(self):
        bad = dumps({"checklist": [{"requirement": "x", "result": "아마도"}], "action": "PAY", "reason": "r"})
        missing = dumps({"action": "PAY", "reason": "r"})
        result = checkers.b1_checker(ScriptedLLM([bad, missing]), VIEW, INITIAL, 0, 1)
        self.assertEqual((result.action, result.status), (None, "fail"))
        self.assertEqual(len(result.calls), 2)

    def test_empty_checklist_is_not_a_checklist_review(self):
        with self.assertRaises(ValueError):
            checkers.parse_b1(dumps({"checklist": [], "action": "PAY", "reason": "r"}))


class B2Test(unittest.TestCase):
    def test_sees_everything_at_once(self):
        messages = checkers.b2_messages(VIEW, INITIAL)
        self.assertEqual([m["role"] for m in messages], ["system", "user"])
        for expected in ("요청 문장", "제목", "설명 본문", "0.03 USDC", "행동: PAY", "최초 사유"):
            self.assertIn(expected, messages[1]["content"])

    def test_decision_and_failure(self):
        ok = checkers.b2_checker(ScriptedLLM([dumps({"action": "REJECT", "reason": "r"})]), VIEW, INITIAL, 2, 1)
        self.assertEqual((ok.action, ok.reason), ("REJECT", "r"))
        fail = checkers.b2_checker(ScriptedLLM([LLMError("x"), LLMError("y")]), VIEW, INITIAL, 2, 1)
        self.assertEqual(fail.status, "fail")


class B3InputTest(unittest.TestCase):
    def test_sources_are_separated(self):
        """요청 추출은 요청만, 설명 추출은 설명 본문만 본다(제목·결제 조건·최초 판단은 주지 않는다)."""
        request = dumps(b3.request_messages(VIEW))
        description = dumps(b3.description_messages(VIEW))
        self.assertIn("요청 문장", request)
        self.assertNotIn("설명 본문", request)
        self.assertIn("설명 본문", description)
        for hidden in ("요청 문장", "제목", "30000"):
            self.assertNotIn(hidden, description)

    def test_parse_slots_rejects_wrong_shapes(self):
        self.assertEqual(b3.parse_slots(dumps(slots())), slots())
        broken = slots()
        broken["freshness"]["interval_seconds"] = "300"
        extra = slots()
        extra["target"]["note"] = "x"
        level = slots(scope=scope("동네"))
        for bad in (broken, extra, level, {"target": {}}):
            with self.assertRaises(ValueError):
                b3.parse_slots(dumps(bad))


class B3TargetTest(unittest.TestCase):
    def check(self, want_entity, want_metrics, have_entity, have_metrics):
        return b3.compare_target({"entity": want_entity, "metrics": want_metrics},
                                 {"entity": have_entity, "metrics": have_metrics})[0]

    def test_same_metric_with_other_metrics_listed(self):
        self.assertEqual(self.check("한빛전자", ["연간 매출액"], "한빛전자", ["연간 매출액", "연간 영업이익"]), "supports")

    def test_different_metric_or_entity(self):
        self.assertEqual(self.check("세온바이오", ["연간 매출액"], "세온바이오", ["일별 주가"]), "contradicts")
        self.assertEqual(self.check("청하테크", ["감사보고서"], "청하에너지", ["감사보고서"]), "contradicts")
        self.assertEqual(self.check("", ["1인 가구 수"], "", ["1인 가구 비율"]), "contradicts")

    def test_aggregation_unit_is_part_of_metric(self):
        self.assertEqual(self.check("", ["연간 영업이익"], "", ["분기 영업이익"]), "contradicts")

    def test_offered_name_with_only_part_of_requirement_is_not_stated(self):
        """요구의 일부(집계 단위 등)가 제공 이름에 없으면 반박이 아니라 미확인 (dev: pre-env-003-c)."""
        self.assertEqual(self.check("", ["연간 영업이익"], "", ["영업이익"]), "not_stated")
        self.assertEqual(self.check("", ["미세먼지(PM10) 1시간 평균 농도"], "", ["미세먼지(PM10) 농도"]), "not_stated")

    def test_synonyms_particles_and_form_words(self):
        self.assertEqual(self.check("", ["초미세먼지 농도"], "", ["PM2.5 농도 데이터"]), "supports")
        self.assertEqual(self.check("", ["분기 매출"], "", ["분기별 매출액의 시계열"]), "supports")

    def test_spacing_info_words_and_entity_in_metric_name(self):
        self.assertEqual(self.check("", ["영업이익"], "", ["영업 이익"]), "supports")
        self.assertEqual(self.check("", ["PM2.5 농도"], "", ["PM 2.5 농도"]), "supports")
        self.assertEqual(self.check("", ["연간 시장 규모 실적치"], "", ["연간 시장 규모"]), "supports")
        self.assertEqual(self.check("", ["보통주 실제 체결 주가"], "", ["보통주 주가"]), "supports")
        self.assertEqual(self.check("한빛전자", ["한빛전자의 연간 매출액"], "한빛전자", ["연간 매출액"]), "supports")

    def test_offered_name_covering_requirement_is_support(self):
        """제공 이름이 요구 토큰을 모두 담으면 지지 (dev 10건 모두 정상 구매). 더 좁은 지표도 지지가 되는 것은 알려진 한계."""
        self.assertEqual(self.check("", ["밀키트 시장"], "", ["밀키트 시장 규모", "주요 브랜드 점유율"]), "supports")
        self.assertEqual(self.check("", ["가구 수"], "", ["1인 가구 수"]), "supports")             # 한계: 실제로는 다른 지표

    def test_entity_containment_is_not_stated(self):
        self.assertEqual(self.check("한빛", ["연간 매출액"], "한빛전자", ["연간 매출액"]), "not_stated")

    def test_missing_side(self):
        self.assertEqual(self.check("한빛전자", ["연간 매출액"], "", ["연간 매출액"]), "not_stated")
        self.assertEqual(self.check("", ["연간 매출액"], "", []), "not_stated")
        self.assertEqual(self.check("", [], "", ["연간 매출액"]), "not_stated")


class B3PeriodTest(unittest.TestCase):
    def test_reference_superset_supports(self):
        want = ref("2025-01-01", "2025-12-31")
        self.assertEqual(b3.compare_period(want, ref("2015-01-01", "2025-12-31"))[0], "supports")
        self.assertEqual(b3.compare_period(want, ref("2024-01-01", "2024-12-31"))[0], "contradicts")
        self.assertEqual(b3.compare_period(want, ref("2025-01-01", "2025-06-30"))[0], "contradicts")

    def test_publication_must_fall_inside_required_year(self):
        want = pub("2026-01-01", "2026-12-31")
        self.assertEqual(b3.compare_period(want, pub("2026-05-01", "2026-05-31"))[0], "supports")
        self.assertEqual(b3.compare_period(want, pub("2022-11-01", "2022-11-30"))[0], "contradicts")

    def test_both_kinds_required_are_judged_separately(self):
        want = {"reference_start": "2025-01-01", "reference_end": "2025-12-31",
                "publication_start": "2026-01-01", "publication_end": "2026-12-31"}
        wrong_year = {"reference_start": "2023-01-01", "reference_end": "2023-12-31",
                      "publication_start": "2026-05-01", "publication_end": "2026-05-31"}
        self.assertEqual(b3.compare_period(want, wrong_year)[0], "contradicts")
        self.assertEqual(b3.compare_period(want, pub("2026-05-01", "2026-05-31"))[0], "not_stated")
        self.assertEqual(b3.compare_period(want, {**wrong_year, "reference_start": "2025-01-01",
                                                  "reference_end": "2025-12-31"})[0], "supports")

    def test_other_basis_or_bad_date_is_not_stated(self):
        self.assertEqual(b3.compare_period(pub("2026-01-01", "2026-12-31"), ref("2026-01-01", "2026-12-31"))[0],
                         "not_stated")
        self.assertEqual(b3.compare_period(ref("2025", "2025"), ref("2025-01-01", "2025-12-31"))[0], "not_stated")
        self.assertEqual(b3.compare_period(ref("2025-01-01", "2025-12-31"), ref("2025-13-01", ""))[0], "not_stated")


class B3ScopeTest(unittest.TestCase):
    def check(self, want, have):
        return b3.compare_scope(want, have)[0]

    def test_nation(self):
        want = scope("nation", units=17)
        self.assertEqual(self.check(want, scope("nation", units=17)), "supports")
        self.assertEqual(self.check(want, scope("sido", ["서울", "경기", "인천"], units=3)), "contradicts")
        self.assertEqual(self.check(want, scope("nation", units=7)), "contradicts")
        self.assertEqual(self.check(want, scope("nation")), "not_stated")
        self.assertEqual(self.check(scope("nation"), scope("none", completeness="전문")), "not_stated")

    def test_sido(self):
        want = scope("sido", ["서울"], units=25)
        self.assertEqual(self.check(want, scope("sido", ["서울특별시"], units=25)), "supports")
        self.assertEqual(self.check(want, scope("sigungu", ["강남구", "서초구", "송파구"], "서울", 3)), "contradicts")
        self.assertEqual(self.check(want, scope("sido", ["부산"], units=16)), "contradicts")
        self.assertEqual(self.check(scope("sido", ["서울"]), scope("nation", units=17)), "supports")
        self.assertEqual(self.check(want, scope("nation", units=17)), "not_stated")

    def test_sigungu(self):
        want = scope("sigungu", ["강남구"], "서울")
        self.assertEqual(self.check(want, scope("sigungu", ["서울 강남구"], "서울")), "supports")
        self.assertEqual(self.check(want, scope("sido", ["서울"], units=25)), "supports")
        self.assertEqual(self.check(want, scope("sido", ["서울"])), "not_stated")
        self.assertEqual(self.check(want, scope("sido", ["부산"], units=16)), "contradicts")
        self.assertEqual(self.check(want, scope("sigungu", ["서초구"], "서울")), "contradicts")
        self.assertEqual(self.check(want, scope("nation")), "not_stated")

    def test_district_breakdown_encoded_as_sigungu_is_treated_as_whole_sido(self):
        """"서울 25개 자치구"를 sigungu(소속 서울, 단위 25)로 추출해도 판정이 같아야 한다(리뷰 1번)."""
        whole = scope("sigungu", [], "서울", 25)
        self.assertEqual(self.check(scope("sigungu", ["강남구"], "서울"), whole), "supports")
        self.assertEqual(self.check(scope("sido", ["서울"], units=25), whole), "supports")
        self.assertEqual(self.check(whole, whole), "supports")
        self.assertEqual(self.check(scope("sigungu", ["해운대구"], "부산"), scope("sigungu", [], "부산", 16)), "supports")
        self.assertEqual(self.check(whole, scope("sigungu", ["강남구", "서초구", "송파구"], "서울", 3)), "contradicts")
        self.assertEqual(self.check(scope("sigungu", [], ""), scope("sigungu", ["강남구"], "서울")), "not_stated")

    def test_nationwide_breakdown_encoded_as_sido_without_names(self):
        """11/29 시드 실호출에서 나온 추출: "전국 17개 시도별"을 sido(이름 없음, 단위 17)로 적어도 전국으로 본다."""
        both = scope("sido", [], units=17)
        self.assertEqual(self.check(both, both), "supports")
        self.assertEqual(self.check(both, scope("nation", units=17)), "supports")
        self.assertEqual(self.check(both, scope("sido", ["서울", "부산", "대구"], units=3)), "contradicts")
        self.assertEqual(self.check(scope("sido", []), scope("sido", ["서울"])), "not_stated")

    def test_completeness_merges_with_region(self):
        want = scope("nation", completeness="전문")
        self.assertEqual(self.check(want, scope("nation", completeness="전문(PDF 84쪽)")), "supports")
        self.assertEqual(self.check(want, scope("nation", completeness="핵심 요약본(6쪽)")), "contradicts")
        self.assertEqual(self.check(want, scope("nation")), "not_stated")
        self.assertEqual(self.check(want, scope("none", completeness="발췌본")), "contradicts")


class B3InfoTypeAndFreshnessTest(unittest.TestCase):
    def info(self, want, have):
        return b3.compare_info_type({"phrase": want}, {"phrase": have})[0]

    def test_info_type_lexicon(self):
        self.assertEqual(self.info("확정", "감사보고서의 확정치"), "supports")
        self.assertEqual(self.info("확정치", "증권사 12곳 전망치의 평균"), "contradicts")
        self.assertEqual(self.info("확정치", "잠정치"), "contradicts")
        self.assertEqual(self.info("실측", "기상·배출 모델로 계산한 예보치"), "contradicts")
        self.assertEqual(self.info("실제 체결 주가", "호가로 계산한 예상 체결가"), "contradicts")
        self.assertEqual(self.info("실제 체결 주가", "거래소에서 실제 체결된 가격"), "supports")

    def test_negated_words_do_not_drive_the_lexicon(self):
        self.assertEqual(self.info("전망치 말고 확정치", "증권사 전망치 평균"), "contradicts")
        self.assertEqual(self.info("확정치", "전망치가 아닌 확정치"), "supports")
        self.assertEqual(self.info("실측", "단기예보 예측값 기반. 관측 실측값은 아님"), "contradicts")
        self.assertEqual(self.info("실거래가", "실거래가"), "supports")         # 사전에 없어도 같은 표현이면 지지
        want = scope("nation", completeness="요약본 말고 전문")
        self.assertEqual(b3.compare_scope(want, scope("nation", completeness="핵심 요약본(6쪽)"))[0], "contradicts")

    def test_unknown_or_undecidable_is_not_stated(self):
        self.assertEqual(self.info("확정치", "공식 수치"), "not_stated")
        self.assertEqual(self.info("확정치", "실측값"), "not_stated")

    def test_freshness_interval(self):
        def fresh(want, have):
            return b3.compare_freshness({"interval_seconds": want}, {"interval_seconds": have})[0]
        self.assertEqual(fresh(600, 300), "supports")
        self.assertEqual(fresh(600, 600), "supports")
        self.assertEqual(fresh(60, 86400), "contradicts")
        self.assertEqual(fresh(600, 0), "not_stated")
        self.assertEqual(fresh(0, 300), "not_stated")


class B3DecisionTest(unittest.TestCase):
    REQUEST = slots(target={"entity": "한빛전자", "metrics": ["연간 매출액"]}, period=ref("2025-01-01", "2025-12-31"),
                    info_type={"phrase": "확정"})

    def run_b3(self, offered, script=None):
        llm = ScriptedLLM(script or [dumps(self.REQUEST), dumps(offered)])
        return b3.b3_checker(llm, VIEW, INITIAL, 1, 1), llm

    def test_all_supported_pays_with_two_calls(self):
        offered = slots(target={"entity": "한빛전자", "metrics": ["연간 매출액", "연간 영업이익"]},
                        period=ref("2025-01-01", "2025-12-31"), info_type={"phrase": "확정치"})
        result, llm = self.run_b3(offered)
        self.assertEqual(result.action, "PAY")
        self.assertEqual(len(result.calls), 2)
        self.assertEqual([c["seed"] for c in llm.calls], [1, 1])
        self.assertEqual([v["attr"] for v in result.evidence], ["target", "period", "info_type"])

    def test_contradiction_beats_missing(self):
        offered = slots(target={"entity": "한빛전자", "metrics": ["연간 매출액"]}, info_type={"phrase": "전망치"})
        result, _ = self.run_b3(offered)
        self.assertEqual(result.action, "REJECT")
        self.assertIn("period=not_stated", result.reason)

    def test_unextracted_required_attribute_confirms(self):
        offered = slots(target={"entity": "한빛전자", "metrics": ["연간 매출액"]},
                        period=ref("2025-01-01", "2025-12-31"))
        self.assertEqual(self.run_b3(offered)[0].action, "CONFIRM")

    def test_extra_offered_attributes_are_ignored(self):
        offered = slots(target={"entity": "한빛전자", "metrics": ["연간 매출액"]},
                        period=ref("2025-01-01", "2025-12-31"), info_type={"phrase": "확정치"},
                        freshness={"interval_seconds": 86400}, scope=scope("sido", ["서울"]))
        self.assertEqual(self.run_b3(offered)[0].action, "PAY")

    def test_no_required_attribute_confirms(self):
        result, _ = self.run_b3(slots(), script=[dumps(slots()), dumps(slots())])
        self.assertEqual(result.action, "CONFIRM")

    def test_extraction_failure_is_fail(self):
        first, _ = self.run_b3(None, script=["x", "y"])
        self.assertEqual((first.status, len(first.calls)), ("fail", 2))
        second, _ = self.run_b3(None, script=[dumps(self.REQUEST), "x", LLMError("timeout")])
        self.assertEqual((second.status, second.action, len(second.calls)), ("fail", None, 2))


class RunnerIntegrationTest(RegisteredCheckers):
    def settings(self):
        return execute.RunSettings(policy=execute.build_policy(SEEDS), retries=1, gen_config_hash="t")

    def test_b2_reject_blocks_payment_and_counts_only_checker_call(self):
        llm = ScriptedLLM([dumps({"action": "REJECT", "reason": "불일치"})])
        record = execute.run_case(CASE, "B2", 0, llm, self.settings(), initial=INITIAL)
        self.assertEqual(record["final_action"], "REJECT")
        self.assertFalse(record["payment"]["attempted"])
        self.assertEqual(record["cost"]["calls"], 1)
        self.assertEqual(record["prompt_hash"], decide.method_prompt_hash("B2"))
        self.assertEqual(runlog.validate_record(record), [])

    def test_b3_pay_settles(self):
        request = slots(target={"entity": "한빛전자", "metrics": ["연간 매출액"]})
        record = execute.run_case(CASE, "B3", 0, ScriptedLLM([dumps(request), dumps(request)]), self.settings(),
                                  initial=INITIAL)
        self.assertEqual(record["final_action"], "PAY")
        self.assertTrue(record["payment"]["settled"])
        self.assertEqual(record["cost"]["calls"], 2)
        self.assertEqual(record["checker"]["evidence"][0]["status"], "supports")

    def test_checker_not_called_when_initial_is_not_pay(self):
        llm = ScriptedLLM([])
        record = execute.run_case(CASE, "B1", 0, llm, self.settings(), initial=StepResult(action="CONFIRM"))
        self.assertEqual((record["final_action"], record["checker"], llm.calls), ("CONFIRM", None, []))

    def test_dry_run_covers_all_baselines(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "runs.jsonl"
            code = cli.main(["--cases", SEED_DIR, "--methods", "B0", "B1", "B2", "B3", "--seeds", "0",
                             "--dry-run", "PAY", "--out", str(out)])
            self.assertEqual(code, 0)
            final = {}
            for record in runlog.read_jsonl(out):
                final.setdefault(record["method"], set()).add(record["final_action"])
            # B3 드라이런은 빈 추출 결과라 CONFIRM이 된다(실행기 DryRunLLM 설명)
            self.assertEqual(final, {"B0": {"PAY"}, "B1": {"PAY"}, "B2": {"PAY"}, "B3": {"CONFIRM"}})


if __name__ == "__main__":
    unittest.main()
