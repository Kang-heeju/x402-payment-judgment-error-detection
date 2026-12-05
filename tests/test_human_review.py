"""사람 검수 화면의 기록 규칙 테스트 (src/dataset/human_review.py)."""

import json
import tempfile
import unittest
from pathlib import Path

from src.dataset import human_review


class HumanReviewStoreTest(unittest.TestCase):
    def setUp(self):
        self.queue = human_review.build_queue()
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "records.json"
        self.store = human_review.Store(self.queue, self.path)
        self.key = self.queue["items"][0]["key"]
        self.case_id = self.queue["items"][0]["case_id"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_queue_covers_every_case_once_and_balances_stage_one(self):
        ids = [item["case_id"] for item in self.queue["items"]]
        self.assertEqual(len(ids), 420)
        self.assertEqual(len(set(ids)), 420)
        gold = {cid: item["case"]["gold"]["expected_action"]
                for name in human_review.SETS for cid, item in self.store.sets[name].items()}
        stage_one = [gold[item["case_id"]] for item in self.queue["items"] if item["stage"] == 1]
        self.assertGreaterEqual(stage_one.count("REJECT"), human_review.REJECT_FILLER_TARGET)
        self.assertTrue(all(item["set"] == "test-A" for item in self.queue["items"] if item["stage"] < 3))

    def test_state_hides_gold_and_case_id_until_locked(self):
        text = json.dumps(self.store.state(), ensure_ascii=False)
        self.assertNotIn("expected_action", text)
        self.assertNotIn(self.case_id, text)
        self.store.lock(self.key, "PAY")
        row = self.store.state()["items"][0]
        self.assertEqual(row["revealed"]["case_id"], self.case_id)

    def test_first_blind_action_is_kept(self):
        self.store.lock(self.key, "CONFIRM")
        again = self.store.lock(self.key, "PAY")
        self.assertEqual(again["record"]["blind_action"], "CONFIRM")
        self.assertEqual(again["record"]["blind_match"], again["expected_action"] == "CONFIRM")

    def test_review_needs_lock_and_memo_unless_passed(self):
        with self.assertRaises(ValueError):
            self.store.review(self.key, "통과", "", False)
        self.store.lock(self.key, "REJECT")
        with self.assertRaises(ValueError):
            self.store.review(self.key, "라벨 수정", "  ", False)
        with self.assertRaises(ValueError):
            self.store.review(self.key, "모름", "메모", False)
        self.store.review(self.key, "해석 여지", "REJECT로도 읽힌다", True)
        saved = json.loads(self.path.read_text(encoding="utf-8"))["records"][self.case_id]
        self.assertEqual(saved["review"]["result"], "해석 여지")
        self.assertTrue(saved["review"]["attr_issue"])
        reloaded = human_review.Store(self.queue, self.path)
        self.assertEqual(reloaded.records[self.case_id]["blind_action"], "REJECT")

    def test_summary_counts_by_stage(self):
        self.store.lock(self.key, "PAY")
        self.store.review(self.key, "통과", "", False)
        summary = human_review.summarize(self.queue, self.store.records)
        first = summary[self.queue["stages"][0]["name"]]
        self.assertEqual((first["locked"], first["reviewed"], first["results"]), (1, 1, {"통과": 1}))


if __name__ == "__main__":
    unittest.main()
