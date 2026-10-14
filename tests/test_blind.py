"""블라인드 재라벨링 입력 생성 테스트 (Codex W1 지적 1: 사례 ID가 정답을 암시)."""

import unittest
from pathlib import Path

from src.dataset import blind
from src.dataset.validate import load_cases

ROOT = Path(__file__).resolve().parents[1]
CASES = load_cases([ROOT / "data" / "seed"])


class BlindTest(unittest.TestCase):
    def test_items_hide_case_ids_and_gold(self):
        items, key = blind.make_blind(CASES, seed=7)
        text = repr(items)
        for case in CASES:
            self.assertNotIn(case["case_id"], text)
        self.assertNotIn("gold", text)
        self.assertNotIn("domain", text)
        self.assertEqual(set(key.values()), {c["case_id"] for c in CASES})

    def test_order_is_shuffled_and_deterministic(self):
        items1, key1 = blind.make_blind(CASES, seed=7)
        items2, key2 = blind.make_blind(CASES, seed=7)
        self.assertEqual(key1, key2)
        self.assertNotEqual([key1[i["item_id"]] for i in items1], [c["case_id"] for c in CASES])

    def test_unblind_roundtrip(self):
        items, key = blind.make_blind(CASES, seed=7)
        labels = [{"item_id": i["item_id"], "expected_action": "PAY"} for i in items]
        restored = blind.unblind(labels, key)
        self.assertEqual({r["case_id"] for r in restored}, {c["case_id"] for c in CASES})
        self.assertTrue(all("item_id" not in r for r in restored))

    def test_unblind_unknown_item_raises(self):
        _, key = blind.make_blind(CASES, seed=7)
        with self.assertRaises(ValueError):
            blind.unblind([{"item_id": "item-999"}], key)


if __name__ == "__main__":
    unittest.main()
