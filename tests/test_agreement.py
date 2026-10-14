"""라벨 일치율 계산 테스트 (W1 DoD, W6 이중 판정에서 재사용)."""

import unittest

from src.dataset import agreement

GOLD = [
    {"case_id": "a", "gold": {"expected_action": "PAY", "error_tags": ["normal"],
                              "attributes": [{"attr": "target", "status": "supports"}]}},
    {"case_id": "b", "gold": {"expected_action": "REJECT", "error_tags": ["target"],
                              "attributes": [{"attr": "target", "status": "contradicts"},
                                             {"attr": "period", "status": "supports"}]}},
]


class AgreementTest(unittest.TestCase):
    def test_full_agreement(self):
        labels = [
            {"case_id": "a", "attributes": {"target": "supports"}, "expected_action": "PAY", "error_tags": ["normal"]},
            {"case_id": "b", "attributes": {"target": "contradicts", "period": "supports"},
             "expected_action": "REJECT", "error_tags": ["target"]},
        ]
        report = agreement.compare(GOLD, labels)
        self.assertEqual(report["action"], {"agree": 2, "total": 2})
        self.assertEqual(report["tags"], {"agree": 2, "total": 2})
        self.assertEqual(report["attributes"], {"agree": 3, "total": 3})
        self.assertEqual(report["disagreements"], [])

    def test_disagreement_and_missing_case(self):
        labels = [{"case_id": "a", "attributes": {"target": "not_stated"},
                   "expected_action": "CONFIRM", "error_tags": ["missing_required"]}]
        report = agreement.compare(GOLD, labels)
        self.assertEqual(report["action"], {"agree": 0, "total": 2})
        self.assertEqual(report["attributes"], {"agree": 0, "total": 3})
        self.assertEqual(report["missing_case_ids"], ["b"])
        self.assertEqual(len(report["disagreements"]), 1)

    def test_tag_order_ignored(self):
        gold = [{"case_id": "c", "gold": {"expected_action": "REJECT", "error_tags": ["target", "info_type"],
                                          "attributes": [{"attr": "target", "status": "contradicts"}]}}]
        labels = [{"case_id": "c", "attributes": {"target": "contradicts"},
                   "expected_action": "REJECT", "error_tags": ["info_type", "target"]}]
        self.assertEqual(agreement.compare(gold, labels)["tags"], {"agree": 1, "total": 1})


    def test_duplicate_label_ids_raise(self):
        label = {"case_id": "a", "attributes": {"target": "supports"}, "expected_action": "PAY", "error_tags": ["normal"]}
        with self.assertRaises(ValueError):
            agreement.compare(GOLD, [label, label])

    def test_unknown_ids_and_attribute_set_mismatch_are_counted(self):
        labels = [
            {"case_id": "a", "attributes": {"target": "supports", "scope": "supports"},
             "expected_action": "PAY", "error_tags": ["normal"]},
            {"case_id": "b", "attributes": {"target": "contradicts"}, "expected_action": "REJECT", "error_tags": ["target"]},
            {"case_id": "zzz", "attributes": {}, "expected_action": "PAY", "error_tags": ["normal"]},
        ]
        report = agreement.compare(GOLD, labels)
        self.assertEqual(report["unknown_case_ids"], ["zzz"])
        self.assertEqual(report["attribute_sets"], {"agree": 0, "total": 2})
        self.assertEqual(report["extra_attributes"], 1)
        self.assertEqual(report["missing_attributes"], 1)
        self.assertEqual(report["attributes"], {"agree": 2, "total": 3})

    def test_duplicate_gold_ids_raise(self):
        with self.assertRaises(ValueError):
            agreement.compare(GOLD + GOLD[:1], [])

    def test_missing_case_attributes_counted_and_incomplete(self):
        labels = [{"case_id": "a", "attributes": {"target": "supports"}, "expected_action": "PAY", "error_tags": ["normal"]}]
        report = agreement.compare(GOLD, labels)
        self.assertEqual(report["missing_attributes"], 2)
        self.assertFalse(report["complete"])

if __name__ == "__main__":
    unittest.main()
