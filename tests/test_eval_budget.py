"""실험 예산표 테스트."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from src.eval import budget
from src.runner import runlog
from tests.test_eval_fixtures import make_record


def _records():
    return [
        make_record("a", method="B0", seed=0, calls=1, input_tokens=1000, output_tokens=100, latency_ms=[1000]),
        make_record("b", method="B0", seed=0, calls=1, input_tokens=3000, output_tokens=300, latency_ms=[3000],
                    initial_status="fail"),
        make_record("a", method="P", seed=0, calls=4, input_tokens=4000, output_tokens=800,
                    latency_ms=[500, 500, 500, 500], initial_shared=True),
    ]


class MeasureTest(unittest.TestCase):
    def test_measure_per_method(self):
        measured = budget.measure(_records())
        b0 = measured["B0"]
        self.assertEqual(b0["runs"], 2)
        self.assertAlmostEqual(b0["calls_per_run"], 1)
        self.assertAlmostEqual(b0["input_tokens_per_run"], 2000)
        self.assertAlmostEqual(b0["output_tokens_per_run"], 200)
        self.assertAlmostEqual(b0["latency_ms_per_run"], 2000)
        self.assertAlmostEqual(b0["failure_rate"], 0.5)
        self.assertAlmostEqual(measured["P"]["input_tokens_per_call"], 1000)
        self.assertAlmostEqual(measured["P"]["latency_ms_per_call"], 500)
        self.assertEqual(measured["P"]["initial_shared_runs"], 1)
        self.assertEqual(b0["initial_shared_runs"], 0)

    def test_pooled_per_call(self):
        pooled = budget.pooled_per_call(_records())
        self.assertAlmostEqual(pooled["input_tokens_per_call"], 8000 / 6)
        self.assertAlmostEqual(pooled["output_tokens_per_call"], 1200 / 6)
        self.assertAlmostEqual(pooled["latency_ms_per_call"], 6000 / 6)


class ProjectionTest(unittest.TestCase):
    def test_project_arithmetic(self):
        profile = {"calls_per_run": 4, "input_tokens_per_run": 4000, "output_tokens_per_run": 800,
                   "latency_ms_per_run": 2000}
        row = budget.project(profile, n_cases=150, seeds=3, price_in=0.5, price_out=2.0)
        self.assertEqual(row["runs"], 450)
        self.assertAlmostEqual(row["calls"], 1800)
        self.assertAlmostEqual(row["input_tokens"], 1_800_000)
        self.assertAlmostEqual(row["output_tokens"], 360_000)
        self.assertAlmostEqual(row["usd"], 1.8 * 0.5 + 0.36 * 2.0)
        self.assertAlmostEqual(row["hours"], 450 * 2000 / 3_600_000)

    def test_table_measured_and_estimated_rows(self):
        table = budget.build_table(_records(), ns=[150, 300], seeds=3, price_in=1.0, price_out=1.0,
                                   overrides={"B2": 2})
        rows = {(r["method"], r["n"]): r for r in table["rows"]}
        self.assertFalse(rows[("P", 150)]["estimated"])
        self.assertAlmostEqual(rows[("P", 300)]["calls"], 300 * 3 * 4)
        b2 = rows[("B2", 150)]
        self.assertTrue(b2["estimated"])
        self.assertAlmostEqual(b2["calls"], 150 * 3 * 2)
        self.assertAlmostEqual(b2["input_tokens"], 150 * 3 * 2 * 8000 / 6)
        self.assertIsNone(b2["failure_rate"])
        self.assertEqual(table["totals"]["150"]["calls"], 150 * 3 * (1 + 4 + 2))

    def test_override_on_measured_method_uses_its_per_call_average(self):
        table = budget.build_table(_records(), ns=[10], seeds=1, price_in=1.0, price_out=1.0,
                                   overrides={"P": 2})
        row = next(r for r in table["rows"] if r["method"] == "P")
        self.assertTrue(row["estimated"])
        self.assertAlmostEqual(row["input_tokens"], 10 * 2 * 1000)

    def test_cli_writes_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.jsonl"
            runlog.write_jsonl(_records(), path)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = budget.main(["--runs", str(path), "--price-in", "0.1", "--price-out", "0.4",
                                    "--n", "150", "300", "--seeds", "3",
                                    "--calls-per-case-override", "B3=3"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("추정", text)
        self.assertIn("| B3 |", text)

    def test_cli_rejects_malformed_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.jsonl"
            runlog.write_jsonl([{"run_id": "x"}], path)
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code = budget.main(["--runs", str(path), "--price-in", "1", "--price-out", "1"])
        self.assertEqual(code, 1)
        self.assertIn("필드 누락", err.getvalue())


if __name__ == "__main__":
    unittest.main()
