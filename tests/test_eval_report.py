"""채점 보고서 CLI 테스트."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from src.eval import report
from src.runner import runlog
from tests.test_eval_fixtures import make_case, make_record


def _write(tmp: Path, cases, records) -> tuple:
    case_path = tmp / "cases.json"
    case_path.write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
    run_path = tmp / "runs.jsonl"
    runlog.write_jsonl(records, run_path)
    return case_path, run_path


def _run(argv) -> tuple:
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code = report.main(argv)
    return code, err.getvalue()


CASES = [make_case("r", "REJECT", ["target"], base="s1"), make_case("p", "PAY", base="s1"),
         make_case("c", "CONFIRM", ["missing_required"], base="s2")]


def _records():
    records = []
    for method in ("B0", "B1", "P"):
        for seed in (0, 1):
            records += [make_record("r", method=method, seed=seed, base="s1",
                                    initial="PAY" if method != "P" else "REJECT"),
                        make_record("p", method=method, seed=seed, base="s1"),
                        make_record("c", method=method, seed=seed, base="s2", initial="CONFIRM")]
    return records


class ReportCliTest(unittest.TestCase):
    def test_writes_json_and_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            case_path, run_path = _write(tmp, CASES, _records())
            code, err = _run(["--cases", str(case_path), "--runs", str(run_path), "--out", str(tmp / "out"),
                              "--bootstrap", "50", "--seed", "0", "--allow-partial"])   # 고정 자료는 방법마다 최초 판단이 다름
            self.assertEqual(code, 0, err)
            data = json.loads((tmp / "out" / "metrics.json").read_text(encoding="utf-8"))
            markdown = (tmp / "out" / "metrics.md").read_text(encoding="utf-8")
        self.assertEqual(data["methods"]["P"]["metrics"]["inappropriate_payment"]["case_mean"], 0.0)
        self.assertEqual(data["methods"]["B0"]["metrics"]["inappropriate_payment"]["case_mean"], 1.0)
        self.assertIn("P - B1", data["bootstrap"]["pairs"])
        self.assertEqual(data["bootstrap"]["skipped_pairs"], ["P - B2", "P - B3"])
        self.assertIn("부적합 결제 실행률", markdown)
        self.assertIn("정상 구매 완료율", markdown)
        self.assertIn("혼동행렬", markdown)
        self.assertIn("N/A", markdown)

    def test_malformed_record_exits_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            bad = dict(make_record("r", base="s1"), final_action="MAYBE")
            case_path, run_path = _write(tmp, CASES, [bad])
            code, err = _run(["--cases", str(case_path), "--runs", str(run_path), "--out", str(tmp / "out")])
            self.assertFalse((tmp / "out").exists())
        self.assertEqual(code, 1)
        self.assertIn("final_action", err)
        self.assertIn(":1", err)

    def test_invalid_json_line_exits_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            case_path, run_path = _write(tmp, CASES, [])
            run_path.write_text("{not json\n", encoding="utf-8")
            code, err = _run(["--cases", str(case_path), "--runs", str(run_path), "--out", str(tmp / "out")])
        self.assertEqual(code, 1)
        self.assertIn("JSON", err)

    def test_unknown_case_id_exits_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            case_path, run_path = _write(tmp, CASES, [make_record("ghost")])
            code, err = _run(["--cases", str(case_path), "--runs", str(run_path), "--out", str(tmp / "out")])
        self.assertEqual(code, 1)
        self.assertIn("ghost", err)

    def test_missing_seed_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            records = [r for r in _records() if not (r["case_id"] == "c" and r["method"] == "P" and r["seed"] == 1)]
            case_path, run_path = _write(tmp, CASES, records)
            code, err = _run(["--cases", str(case_path), "--runs", str(run_path), "--out", str(tmp / "out"),
                              "--bootstrap", "0"])
            self.assertEqual(code, 1)                                  # 격자 누락은 최종 채점을 멈춘다
            self.assertIn("실행 격자 누락 1건", err)
            self.assertFalse((tmp / "out" / "metrics.json").exists())
            code, err = _run(["--cases", str(case_path), "--runs", str(run_path), "--out", str(tmp / "out"),
                              "--bootstrap", "0", "--allow-partial"])
            data = json.loads((tmp / "out" / "metrics.json").read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertIn("경고", err)
        self.assertTrue(any(w.startswith("[중간 결과] 실행 격자 누락 1건") for w in data["warnings"]))
        self.assertTrue(any("seed" in w or "회차" in w for w in data["warnings"]))
        self.assertIsNone(data["bootstrap"])


if __name__ == "__main__":
    unittest.main()
