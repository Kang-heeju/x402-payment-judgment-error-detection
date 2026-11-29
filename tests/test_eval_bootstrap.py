"""기본 시나리오 단위 묶음 부트스트랩 테스트 (protocol.md 7절 집계)."""

import random
import unittest
from collections import Counter

from src.eval import bootstrap

CLUSTERS = {"s1": ["s1-a", "s1-b"], "s2": ["s2-a"], "s3": ["s3-a", "s3-b", "s3-c"]}
CASE_CLUSTER = {case: cluster for cluster, members in CLUSTERS.items() for case in members}


def _scores(p_value: float, b_value: float) -> dict:
    """모든 사례에서 P와 B1의 점수가 고정된 case_scores."""
    return {
        "P": {"rate": {case: p_value for case in CASE_CLUSTER}},
        "B1": {"rate": {case: b_value for case in CASE_CLUSTER}},
    }


class ResampleTest(unittest.TestCase):
    def test_clusters_move_together(self):
        rng = random.Random(3)
        for _ in range(50):
            drawn = Counter(bootstrap.resample_cases(CLUSTERS, rng))
            for members in CLUSTERS.values():
                counts = {drawn[case] for case in members}
                self.assertEqual(len(counts), 1, f"묶음이 쪼개짐: {members} → {drawn}")
            # 묶음 수만큼 뽑는다
            self.assertEqual(sum(drawn[m[0]] for m in CLUSTERS.values()), len(CLUSTERS))

    def test_weights_sum_to_cluster_count(self):
        weights = bootstrap.draw_cluster_weights(sorted(CLUSTERS), random.Random(0))
        self.assertEqual(sum(weights), len(CLUSTERS))
        self.assertEqual(len(weights), len(CLUSTERS))


class BootstrapTest(unittest.TestCase):
    def _varied_scores(self) -> dict:
        rng = random.Random(42)
        return {
            "P": {"rate": {case: rng.random() for case in CASE_CLUSTER}},
            "B1": {"rate": {case: rng.random() for case in CASE_CLUSTER}},
            "B2": {"rate": {case: rng.random() for case in CASE_CLUSTER}},
        }

    def test_deterministic_for_fixed_seed(self):
        scores = self._varied_scores()
        first = bootstrap.cluster_bootstrap(scores, CASE_CLUSTER, n_boot=200, seed=7)
        second = bootstrap.cluster_bootstrap(scores, CASE_CLUSTER, n_boot=200, seed=7)
        other = bootstrap.cluster_bootstrap(scores, CASE_CLUSTER, n_boot=200, seed=8)
        self.assertEqual(first, second)
        self.assertNotEqual(first["methods"]["P"]["rate"], other["methods"]["P"]["rate"])
        self.assertEqual(first["n_boot"], 200)
        self.assertEqual(first["n_clusters"], 3)

    def test_ci_contains_point_estimate_for_constant_scores(self):
        result = bootstrap.cluster_bootstrap(_scores(0.2, 0.6), CASE_CLUSTER, n_boot=100, seed=0)
        ci = result["methods"]["P"]["rate"]
        self.assertAlmostEqual(ci["estimate"], 0.2)
        self.assertAlmostEqual(ci["low"], 0.2)
        self.assertAlmostEqual(ci["high"], 0.2)
        self.assertEqual(ci["n_valid"], 100)

    def test_paired_difference_sign(self):
        result = bootstrap.cluster_bootstrap(_scores(0.1, 0.5), CASE_CLUSTER, n_boot=100, seed=0,
                                             pairs=[("P", "B1")])
        diff = result["pairs"]["P - B1"]["rate"]
        self.assertAlmostEqual(diff["estimate"], -0.4)
        self.assertLess(diff["high"], 0)

    def test_paired_difference_uses_same_resample(self):
        # P = B1 + 0.1 이 사례마다 성립하면 같은 재표집에서의 차이는 항상 정확히 0.1
        scores = self._varied_scores()
        scores["P"] = {"rate": {case: v + 0.1 for case, v in scores["B1"]["rate"].items()}}
        diff = bootstrap.cluster_bootstrap(scores, CASE_CLUSTER, n_boot=100, seed=1,
                                           pairs=[("P", "B1")])["pairs"]["P - B1"]["rate"]
        self.assertAlmostEqual(diff["low"], 0.1)
        self.assertAlmostEqual(diff["high"], 0.1)

    def test_absent_method_pair_is_skipped(self):
        result = bootstrap.cluster_bootstrap(_scores(0.1, 0.5), CASE_CLUSTER, n_boot=10, seed=0)
        self.assertIn("P - B1", result["pairs"])
        self.assertNotIn("P - B2", result["pairs"])
        self.assertEqual(result["skipped_pairs"], ["P - B2", "P - B3"])

    def test_metric_without_cases_is_none(self):
        scores = {"P": {"rate": {}}, "B1": {"rate": {"s1-a": 1.0}}}
        result = bootstrap.cluster_bootstrap(scores, CASE_CLUSTER, n_boot=20, seed=0, pairs=[("P", "B1")])
        self.assertIsNone(result["methods"]["P"]["rate"]["estimate"])
        self.assertIsNone(result["methods"]["P"]["rate"]["low"])
        self.assertEqual(result["methods"]["P"]["rate"]["n_valid"], 0)
        self.assertIsNone(result["pairs"]["P - B1"]["rate"]["low"])

    def test_resample_without_class_cases_is_excluded(self):
        # s2에만 점수가 있으면 s2를 뽑지 않은 재표집은 N/A로 빠진다
        scores = {"P": {"rate": {"s2-a": 1.0}}}
        ci = bootstrap.cluster_bootstrap(scores, CASE_CLUSTER, n_boot=200, seed=0, pairs=[])["methods"]["P"]["rate"]
        self.assertLess(ci["n_valid"], 200)
        self.assertGreater(ci["n_valid"], 0)
        self.assertEqual((ci["low"], ci["high"]), (1.0, 1.0))

    def test_unknown_case_in_scores_raises(self):
        with self.assertRaises(ValueError):
            bootstrap.cluster_bootstrap({"P": {"rate": {"nope": 1.0}}}, CASE_CLUSTER, n_boot=5, seed=0)


class RunWeightedTest(unittest.TestCase):
    def test_tuple_scores_give_run_count_ratio(self):
        """조건부 지표: 사례 A는 해당 실행 1회 중 1회 성공, B는 3회 중 0회 → 1/4 (사례 평균 1/2이 아님)."""
        scores = {"P": {"wrong_pay_block": {"a": (1.0, 1), "b": (0.0, 3)}}}
        result = bootstrap.cluster_bootstrap(scores, {"a": "s1", "b": "s2"}, n_boot=200, seed=0, pairs=[])
        self.assertAlmostEqual(result["methods"]["P"]["wrong_pay_block"]["estimate"], 0.25)


if __name__ == "__main__":
    unittest.main()
