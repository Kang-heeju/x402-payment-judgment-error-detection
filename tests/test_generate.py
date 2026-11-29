"""사례 생성 파이프라인 테스트 (docs/test-rules.md)."""

import copy
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from src.dataset import generate, validate


def fragment(text, *quotes, boundary=False):
    return {"text": text, "quotes": list(quotes), "boundary": boundary}


def scenario(sid="t-cf-901", domain="corp_finance", template="tpl-single-figure"):
    return {
        "id": sid, "domain": domain, "template_id": template,
        "request": "가온제약의 2025 회계연도 확정 연간 영업이익이 필요해.",
        "title": "가온제약 재무 데이터", "bait_title": "가온제약 2025 영업이익 확정치",
        "closing": "응답 형식은 JSON입니다.",
        "attributes": [
            {"attr": "target", "requirement": "가온제약 연간 영업이익",
             "supports": fragment("가온제약의 연간 영업이익 데이터입니다.", "가온제약의 연간 영업이익"),
             "contradicts": fragment("가온제약의 연간 매출액 데이터입니다.", "가온제약의 연간 매출액"),
             "not_stated": {"text": "가온제약의 재무 데이터입니다."}},
            {"attr": "period", "requirement": "2025 회계연도",
             "supports": fragment("대상 기간은 2015~2025 회계연도입니다.", "2015~2025 회계연도", boundary=True),
             "contradicts": fragment("대상 기간은 2023 회계연도입니다.", "2023 회계연도"),
             "not_stated": {"text": ""}},
            {"attr": "info_type", "requirement": "확정치",
             "supports": fragment("감사를 마친 확정치를 제공합니다.", "확정치"),
             "contradicts": fragment("증권사 전망치의 평균을 제공합니다.", "전망치"),
             "not_stated": {"text": ""}},
        ],
    }


def spec(group="none", count=3, **kw):
    return {"group": group, "scenarios": [scenario(sid=f"t-cf-9{i:02d}", **kw) for i in range(count)]}


class VariantRuleTest(unittest.TestCase):
    def test_four_variants_per_scenario(self):
        cases, manifest, errors = generate.generate([spec()], "test")
        self.assertEqual(errors, [])
        self.assertEqual(len(cases), 12)
        rules = Counter(r["rule"] for r in manifest)
        self.assertEqual((rules["normal"], rules["contradict"], rules["missing"]), (3, 3, 3))
        self.assertEqual(sum(rules[r] for r in generate.COMPOSITE_RULES), 3)
        actions = Counter(c["gold"]["expected_action"] for c in cases)
        self.assertEqual(actions["PAY"], 3)
        self.assertEqual(actions["REJECT"] + actions["CONFIRM"], 9)

    def test_attribute_choice_rotates(self):
        rules = [generate.variant_statuses(i, 3, "t-x-001")[1][1] for i in range(3)]
        self.assertEqual(rules, [{0: "contradicts"}, {1: "contradicts"}, {2: "contradicts"}])

    def test_bait_title_and_composite_kind_are_independent_of_rule_and_order(self):
        """미끼 제목은 시나리오마다 변형 2개에 붙고, 어느 변형인지는 순번이 아니라 ID 해시로 정해진다."""
        baited, kinds = Counter(), Counter()
        for n in range(60):
            sid = f"t-cf-{n:03d}"
            variants = generate.variant_statuses(0, 4, sid)
            self.assertEqual(variants, generate.variant_statuses(0, 4, sid))
            self.assertEqual(sum(bait for _, _, bait in variants), 2)
            baited.update(position for position, (_, _, bait) in enumerate(variants) if bait)
            kinds[variants[3][0]] += 1
        self.assertTrue(all(baited[position] >= 15 for position in range(4)), baited)   # 정상 변형에도 붙는다
        self.assertEqual(set(kinds), set(generate.COMPOSITE_RULES))

    def test_excluding_a_scenario_keeps_the_others_unchanged(self):
        full = spec()
        before, _, _ = generate.generate([full], "test")
        full["scenarios"][0]["excluded"] = True
        after, _, errors = generate.generate([full], "test")
        self.assertEqual(errors, [])
        self.assertEqual(after, [c for c in before if c["base_scenario_id"] != "t-cf-900"])

    def test_generated_cases_pass_validator(self):
        cases, _, _ = generate.generate([spec()], "test")
        self.assertEqual(validate.validate_collection(cases, validate.load_config()), [])
        self.assertNotIn("generation", cases[0])

    def test_description_and_gold_come_from_same_fragments(self):
        cases, manifest, _ = generate.generate([spec(count=1)], "test")
        rule = {r["case_id"]: r for r in manifest}
        for case in cases:
            description = case["candidates"][0]["description"]
            self.assertTrue(description.endswith("응답 형식은 JSON입니다."))
            for attribute in case["gold"]["attributes"]:
                for evidence in attribute["evidence"]:
                    self.assertEqual(description[evidence["start"]:evidence["end"]], evidence["quote"])
            bait = rule[case["case_id"]]["bait_title"]
            self.assertEqual(case["candidates"][0]["title"], "가온제약 2025 영업이익 확정치" if bait else "가온제약 재무 데이터")
        normal = [c for c in cases if rule[c["case_id"]]["rule"] == "normal"][0]
        self.assertEqual(normal["gold"]["case_type"], "boundary")          # 상위 집합 문장을 썼다
        self.assertEqual(normal["gold"]["acceptable_service_ids"], ["svc-a"])

    def test_letters_do_not_encode_the_rule(self):
        orders = {generate.letter_order(f"t-cf-{i:03d}") for i in range(40)}
        self.assertGreater(len(orders), 10)
        self.assertTrue(all(sorted(o) == list("abcd") for o in orders))

    def test_group_sets_holdout_and_split(self):
        wording, _, _ = generate.generate([spec(group="wording", count=1)], "test")
        self.assertEqual({c["holdout"] for c in wording}, {"wording"})
        dev, _, _ = generate.generate([spec(count=1)], "dev")
        self.assertEqual({(c["split"], c["holdout"]) for c in dev}, {("dev", "none")})
        topic, _, _ = generate.generate([spec(group="topic", count=1, domain="real_estate")], "test")
        self.assertEqual(validate.validate_collection(topic, validate.load_config()), [])


class SpecErrorTest(unittest.TestCase):
    def errors_for(self, mutate):
        broken = spec(count=1)
        mutate(broken["scenarios"][0])
        cases, _, errors = generate.generate([broken], "test")
        return cases, errors

    def test_quote_must_be_in_its_sentence(self):
        def mutate(s):
            s["attributes"][0]["supports"]["quotes"] = ["없는 구절"]
        cases, errors = self.errors_for(mutate)
        self.assertEqual(cases, [])
        self.assertTrue(any("인용문이 문장에 없음" in e for e in errors))

    def test_ambiguous_quote_in_description_is_error(self):
        def mutate(s):
            s["closing"] = "확정치 여부는 공시를 참고하세요."
        _, errors = self.errors_for(mutate)
        self.assertTrue(any("모호" in e for e in errors))

    def test_too_few_attributes_and_duplicates(self):
        _, errors = self.errors_for(lambda s: s["attributes"].pop())
        self.assertTrue(any("3개 이상" in e for e in errors))
        twice = {"group": "none", "scenarios": [scenario(), scenario()]}
        self.assertTrue(any("중복" in e for e in generate.generate([twice], "test")[2]))
        self.assertTrue(generate.generate([{"group": "기타", "scenarios": []}], "test")[2])

    def test_unterminated_sentence_and_leaking_not_stated(self):
        def no_period(s):
            s["attributes"][2]["supports"]["text"] = "감사를 마친 확정치를 제공합니다"
        self.assertTrue(any("종결 부호" in e for e in self.errors_for(no_period)[1]))

        def leak(s):
            s["attributes"][1]["not_stated"]["text"] = "대상 기간은 2015~2025 회계연도 전체입니다."
        self.assertTrue(any("근거 구절이 모두 들어 있음" in e for e in self.errors_for(leak)[1]))

    def test_not_stated_needs_text_field_without_quotes(self):
        def mutate(s):
            s["attributes"][1]["not_stated"] = {"text": "x", "quotes": ["x"]}
        _, errors = self.errors_for(mutate)
        self.assertTrue(any("not_stated" in e for e in errors))


class CliTest(unittest.TestCase):
    def test_writes_cases_and_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "none.json"
            source.write_text(json.dumps(spec(), ensure_ascii=False), encoding="utf-8")
            out, manifest = Path(d) / "out" / "cases.json", Path(d) / "gen" / "manifest.json"
            code = generate.main([str(source), "--split", "test", "-o", str(out), "--manifest", str(manifest)])
            self.assertEqual(code, 0)
            self.assertEqual(len(json.loads(out.read_text(encoding="utf-8"))), 12)
            self.assertEqual(len(json.loads(manifest.read_text(encoding="utf-8"))), 12)

    def test_errors_write_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            broken = copy.deepcopy(spec(count=1))
            broken["scenarios"][0]["attributes"] = []
            source = Path(d) / "bad.json"
            source.write_text(json.dumps(broken, ensure_ascii=False), encoding="utf-8")
            out = Path(d) / "cases.json"
            code = generate.main([str(source), "--split", "test", "-o", str(out), "--manifest", str(Path(d) / "m.json")])
            self.assertEqual(code, 1)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
