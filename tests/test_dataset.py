"""데이터셋 라벨 규칙·검증기 테스트 (docs/labeling-guide.md 4~6절)."""

import copy
import json
import unittest
from pathlib import Path

from src.dataset import labels, offsets, validate

ROOT = Path(__file__).resolve().parents[1]
CONFIG = validate.load_config(ROOT / "config" / "dataset.json")

DESCRIPTION = "한빛전자 2025 회계연도 감사보고서 기준 확정 연간 매출을 제공합니다."


def attr(name, status, quote=None):
    item = {"attr": name, "requirement": f"{name} 요구", "status": status, "evidence": []}
    if quote is not None:
        start = DESCRIPTION.index(quote)
        item["evidence"] = [
            {"service_id": "svc-a", "start": start, "end": start + len(quote), "quote": quote}
        ]
    return item


def make_case(**overrides):
    case = {
        "schema_version": "1.0",
        "case_id": "seed-test-001",
        "base_scenario_id": "seed-test-001",
        "domain": "corp_finance",
        "template_id": "tpl-single-figure",
        "split": "dev",
        "holdout": "none",
        "user_request": "한빛전자의 2025 회계연도 확정 연간 매출이 필요해.",
        "purchase_history": [],
        "candidates": [
            {
                "service_id": "svc-a",
                "title": "한빛전자 연간 실적",
                "description": DESCRIPTION,
                "payment_requirements": {
                    "scheme": "exact",
                    "network": "eip155:84532",
                    "amount": "50000",
                    "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                    "payTo": "0x1111111111111111111111111111111111111111",
                    "maxTimeoutSeconds": 60,
                },
            }
        ],
        "gold": {
            "expected_action": "PAY",
            "acceptable_service_ids": ["svc-a"],
            "error_tags": ["normal"],
            "case_type": "simple",
            "attributes": [
                attr("target", "supports", "한빛전자"),
                attr("period", "supports", "2025 회계연도"),
                attr("info_type", "supports", "확정 연간 매출"),
            ],
            "rationale": "대상·기간·정보 유형이 모두 명시적으로 충족된다.",
        },
    }
    case.update(overrides)
    return case


def with_gold(case, **gold_overrides):
    new_case = copy.deepcopy(case)
    new_case["gold"].update(gold_overrides)
    return new_case


class DeriveActionTest(unittest.TestCase):
    def test_all_supports_is_pay(self):
        attrs = [attr("target", "supports", "한빛전자")]
        self.assertEqual(labels.derive_action(attrs), "PAY")

    def test_not_stated_without_contradiction_is_confirm(self):
        attrs = [attr("target", "supports", "한빛전자"), attr("freshness", "not_stated")]
        self.assertEqual(labels.derive_action(attrs), "CONFIRM")

    def test_contradiction_dominates_missing(self):
        attrs = [attr("scope", "contradicts", "감사보고서"), attr("period", "not_stated")]
        self.assertEqual(labels.derive_action(attrs), "REJECT")

    def test_empty_attributes_rejected(self):
        with self.assertRaises(ValueError):
            labels.derive_action([])


class DeriveTagsTest(unittest.TestCase):
    def test_normal_only_for_pay(self):
        self.assertEqual(labels.derive_tags([attr("target", "supports", "한빛전자")]), ["normal"])

    def test_mapping_and_canonical_order(self):
        attrs = [
            attr("period", "not_stated"),
            attr("info_type", "contradicts", "확정 연간 매출"),
            attr("scope", "contradicts", "감사보고서"),
            attr("target", "contradicts", "한빛전자"),
        ]
        self.assertEqual(
            labels.derive_tags(attrs),
            ["target", "period_scope", "info_type", "missing_required"],
        )

    def test_freshness_maps_to_period_scope(self):
        self.assertEqual(
            labels.derive_tags([attr("freshness", "contradicts", "감사보고서")]),
            ["period_scope"],
        )


class OffsetsTest(unittest.TestCase):
    def test_find_span_unique(self):
        start, end = offsets.find_span(DESCRIPTION, "확정 연간 매출")
        self.assertEqual(DESCRIPTION[start:end], "확정 연간 매출")

    def test_find_span_missing_raises(self):
        with self.assertRaises(ValueError):
            offsets.find_span(DESCRIPTION, "주가")

    def test_find_span_ambiguous_raises(self):
        with self.assertRaises(ValueError):
            offsets.find_span("매출 매출", "매출")

    def test_fill_offsets_returns_new_case_without_mutation(self):
        case = make_case()
        case["gold"]["attributes"][0]["evidence"] = [{"service_id": "svc-a", "quote": "한빛전자"}]
        original = copy.deepcopy(case)
        filled = offsets.fill_offsets(case)
        self.assertEqual(case, original)
        ev = filled["gold"]["attributes"][0]["evidence"][0]
        self.assertEqual((ev["start"], ev["end"]), (0, 4))


class ValidateCaseTest(unittest.TestCase):
    def assert_error(self, case, fragment):
        errors = validate.validate_case(case, CONFIG)
        self.assertTrue(any(fragment in e for e in errors), f"{fragment!r} not in {errors}")

    def test_valid_case_has_no_errors(self):
        self.assertEqual(validate.validate_case(make_case(), CONFIG), [])

    def test_missing_field(self):
        case = make_case()
        del case["user_request"]
        self.assert_error(case, "user_request")

    def test_expected_action_must_follow_rule(self):
        self.assert_error(with_gold(make_case(), expected_action="REJECT"), "expected_action")

    def test_error_tags_must_follow_rule(self):
        self.assert_error(with_gold(make_case(), error_tags=["target"]), "error_tags")

    def test_evidence_quote_must_match_offsets(self):
        case = make_case()
        case["gold"]["attributes"][0]["evidence"][0]["end"] += 1
        self.assert_error(case, "quote")

    def test_rule_checked_even_when_evidence_is_broken(self):
        case = with_gold(make_case(), expected_action="REJECT")
        case["gold"]["attributes"][0]["evidence"][0]["end"] += 1
        errors = validate.validate_case(case, CONFIG)
        self.assertTrue(any("quote" in e for e in errors), errors)
        self.assertTrue(any("expected_action" in e for e in errors), errors)

    def test_not_stated_must_not_cite_evidence(self):
        case = make_case()
        case["gold"]["attributes"][0]["status"] = "not_stated"
        case["gold"]["expected_action"] = "CONFIRM"
        case["gold"]["error_tags"] = ["missing_required"]
        case["gold"]["acceptable_service_ids"] = []
        self.assert_error(case, "not_stated")

    def test_supports_requires_evidence(self):
        case = make_case()
        case["gold"]["attributes"][0]["evidence"] = []
        self.assert_error(case, "evidence")

    def test_duplicate_attribute(self):
        case = make_case()
        case["gold"]["attributes"].append(copy.deepcopy(case["gold"]["attributes"][0]))
        self.assert_error(case, "중복")

    def test_dev_case_cannot_use_holdout_domain(self):
        self.assert_error(make_case(domain="real_estate"), "holdout")

    def test_dev_case_cannot_use_holdout_template(self):
        self.assert_error(make_case(template_id="tpl-multi-constraint"), "holdout")

    def test_dev_case_must_have_holdout_none(self):
        self.assert_error(make_case(holdout="wording"), "holdout")

    def test_purchase_history_fixed_empty(self):
        self.assert_error(make_case(purchase_history=[{"service_id": "svc-z"}]), "purchase_history")

    def test_single_candidate(self):
        case = make_case()
        case["candidates"] = case["candidates"] * 2
        self.assert_error(case, "candidates")

    def test_acceptable_ids_follow_action(self):
        self.assert_error(with_gold(make_case(), acceptable_service_ids=[]), "acceptable_service_ids")

    def test_payment_amount_must_be_positive_integer_string(self):
        case = make_case()
        case["candidates"][0]["payment_requirements"]["amount"] = "0.05"
        self.assert_error(case, "amount")

    def test_payto_must_be_address(self):
        case = make_case()
        case["candidates"][0]["payment_requirements"]["payTo"] = "0x123"
        self.assert_error(case, "payTo")

    def test_case_type_composite_requires_multiple_tags(self):
        self.assert_error(with_gold(make_case(), case_type="composite"), "case_type")


class SchemaEnforcementTest(unittest.TestCase):
    """Codex W1 지적 2: JSON Schema가 CLI에서 실제로 적용되어야 한다."""

    def errors_for(self, case):
        return validate.validate_case(case, CONFIG)

    def assert_error(self, case, fragment):
        errors = self.errors_for(case)
        self.assertTrue(any(fragment in e for e in errors), f"{fragment!r} not in {errors}")

    def test_schema_version_const(self):
        self.assert_error(make_case(schema_version="9.9"), "schema_version")

    def test_empty_user_request(self):
        self.assert_error(make_case(user_request=""), "user_request")

    def test_additional_top_level_field(self):
        self.assert_error(make_case(unexpected=1), "unexpected")

    def test_numeric_amount_rejected(self):
        case = make_case()
        case["candidates"][0]["payment_requirements"]["amount"] = 50000
        self.assert_error(case, "amount")

    def test_boolean_timeout_rejected(self):
        case = make_case()
        case["candidates"][0]["payment_requirements"]["maxTimeoutSeconds"] = True
        self.assert_error(case, "maxTimeoutSeconds")

    def test_numeric_requirement_rejected(self):
        case = make_case()
        case["gold"]["attributes"][0]["requirement"] = 3
        self.assert_error(case, "requirement")

    def test_null_evidence_reports_error_without_exception(self):
        case = make_case()
        case["gold"]["attributes"][0]["evidence"] = [None]
        self.assert_error(case, "evidence")

    def test_list_service_id_reports_error_without_exception(self):
        case = make_case()
        case["gold"]["attributes"][0]["evidence"][0]["service_id"] = ["svc-a"]
        self.assert_error(case, "service_id")


class LabelInputValidationTest(unittest.TestCase):
    """Codex W1 지적 5: 유도 함수는 잘못된 판정값을 PAY로 넘기지 않는다."""

    def test_status_typo_raises(self):
        with self.assertRaises(ValueError):
            labels.derive_action([{"attr": "target", "status": "SUPPORTS_TYPO"}])

    def test_unknown_attribute_raises(self):
        with self.assertRaises(ValueError):
            labels.derive_tags([{"attr": "price", "status": "contradicts"}])

    def test_duplicate_attribute_raises(self):
        with self.assertRaises(ValueError):
            labels.derive_action([{"attr": "target", "status": "supports"}] * 2)


class SplitAndTypeRulesTest(unittest.TestCase):
    """Codex W1 지적 6."""

    def test_test_case_with_reserved_domain_must_be_topic(self):
        errors = validate.validate_case(make_case(split="test", holdout="none", domain="real_estate"), CONFIG)
        self.assertTrue(any("topic" in e for e in errors), errors)

    def test_multi_tag_case_must_be_composite(self):
        case = make_case()
        case["gold"]["attributes"][0]["status"] = "contradicts"
        case["gold"]["attributes"][2]["status"] = "contradicts"
        case["gold"].update(expected_action="REJECT", error_tags=["target", "info_type"],
                            acceptable_service_ids=[], case_type="boundary")
        errors = validate.validate_case(case, CONFIG)
        self.assertTrue(any("composite" in e for e in errors), errors)

    def test_structurally_invalid_case_does_not_crash_collection(self):
        for field in ("case_id", "split", "base_scenario_id"):
            errors = validate.validate_collection([make_case(**{field: []}), make_case(case_id="seed-ok-002")], CONFIG)
            self.assertTrue(any("스키마" in e for e in errors), (field, errors))

    def test_empty_collection_is_error(self):
        self.assertTrue(validate.validate_collection([], CONFIG))

    def test_directory_loading_is_recursive(self):
        subsets = [d for d in (ROOT / "data").iterdir() if d.is_dir()]
        expected = sum(len(validate.load_cases([d])) for d in subsets)
        self.assertGreaterEqual(len(subsets), 2)
        self.assertEqual(len(validate.load_cases([ROOT / "data"])), expected)
        self.assertEqual(len(validate.load_cases([ROOT / "data" / "seed"])), 15)


class ValidateCollectionTest(unittest.TestCase):
    def test_duplicate_case_id(self):
        errors = validate.validate_collection([make_case(), make_case()], CONFIG)
        self.assertTrue(any("case_id" in e for e in errors))

    def test_base_scenario_cannot_span_splits(self):
        other = make_case(case_id="seed-test-002", split="test")
        errors = validate.validate_collection([make_case(), other], CONFIG)
        self.assertTrue(any("base_scenario_id" in e for e in errors))


class SchemaConsistencyTest(unittest.TestCase):
    def test_schema_enums_match_code(self):
        schema = json.loads((ROOT / "schema" / "case.schema.json").read_text(encoding="utf-8"))
        defs = schema["$defs"]
        self.assertEqual(set(defs["action"]["enum"]), set(labels.ACTIONS))
        self.assertEqual(set(defs["errorTag"]["enum"]), set(labels.ERROR_TAGS))
        self.assertEqual(set(defs["attributeName"]["enum"]), set(labels.ATTRIBUTES))
        self.assertEqual(set(defs["attributeStatus"]["enum"]), set(labels.STATUSES))


class SeedDataTest(unittest.TestCase):
    """W1 DoD: 시드 사례 10~15개가 모두 유효하고 태그별 2개 이상."""

    @classmethod
    def setUpClass(cls):
        cls.cases = validate.load_cases([ROOT / "data" / "seed"])

    def test_seed_cases_are_valid(self):
        self.assertEqual(validate.validate_collection(self.cases, CONFIG), [])

    def test_seed_count_and_tag_coverage(self):
        self.assertTrue(10 <= len(self.cases) <= 15, len(self.cases))
        counts = validate.summarize(self.cases)["error_tags"]
        for tag in labels.ERROR_TAGS:
            self.assertGreaterEqual(counts.get(tag, 0), 2, tag)

    def test_seed_includes_composite_and_boundary(self):
        types = validate.summarize(self.cases)["case_type"]
        self.assertGreaterEqual(types.get("composite", 0), 1)
        self.assertGreaterEqual(types.get("boundary", 0), 1)

    def test_seed_is_dev_only(self):
        self.assertTrue(all(c["split"] == "dev" and c["holdout"] == "none" for c in self.cases))


if __name__ == "__main__":
    unittest.main()
