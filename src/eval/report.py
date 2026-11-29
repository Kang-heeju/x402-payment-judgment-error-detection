"""채점 보고서 CLI: 실행 기록 + 사례 정답 → metrics.json, metrics.md.

사용법:
    python3 -m src.eval.report --cases data --runs results/w5/runs.jsonl [--runs ...] --out results/w5/eval \
        [--bootstrap 2000 --seed 0] [--pair P B1 --pair P B2 ...]

- 모든 실행 기록을 runlog.validate_record(+채점용 필드)로 검사하고, 형식 오류가 하나라도 있거나
  사례 파일에 없는 case_id·중복 실행·base_scenario_id 불일치가 있으면 종료 코드 1로 멈춘다.
- 실행이 있는 (방법, 사례)에서 회차 시드가 빠지면 경고만 하고 계속한다 (metrics.json의 warnings).
- --bootstrap 0이면 부트스트랩을 건너뛴다. --pair를 주지 않으면 P−B1, P−B2, P−B3.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

from src.dataset.validate import load_cases
from src.eval import bootstrap, markdown, metrics
from src.eval.loading import load_records


def _fail(errors: Sequence[str]) -> int:
    for error in errors:
        print(f"오류: {error}", file=sys.stderr)
    print(f"채점 중단: 오류 {len(errors)}건", file=sys.stderr)
    return 1


def _parse_args(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="x402 구매 판단 실험 채점 (protocol.md 7절)")
    parser.add_argument("--cases", nargs="+", action="extend", type=Path, required=True,
                        help="사례 파일 또는 폴더 (하위 *.json 재귀)")
    parser.add_argument("--runs", nargs="+", action="extend", type=Path, required=True,
                        help="실행 기록 JSON Lines (여러 번 지정 가능)")
    parser.add_argument("--out", type=Path, required=True, help="metrics.json·metrics.md를 쓸 폴더")
    parser.add_argument("--bootstrap", type=int, default=bootstrap.DEFAULT_N_BOOT, help="재표집 횟수 B (0이면 생략)")
    parser.add_argument("--seed", type=int, default=0, help="부트스트랩 RNG 시드")
    parser.add_argument("--pair", nargs=2, action="append", metavar=("A", "B"),
                        help="짝 차이 A−B (여러 번 지정 가능)")
    parser.add_argument("--allow-partial", action="store_true",
                        help="실행 격자 누락·최초 판단 불일치·설정 혼합이 있어도 채점한다 (중간 결과용, 결과에 표시됨)")
    args = parser.parse_args(argv)
    if args.bootstrap < 0:
        parser.error("--bootstrap은 0 이상")
    return args


def _load(args: argparse.Namespace) -> tuple:
    """(결합 실행 목록, 사례 수, 실행 수, 오류 목록)."""
    records, errors = load_records(args.runs)
    if errors:
        return [], 0, 0, errors
    if not records:
        return [], 0, 0, ["실행 기록이 0건"]
    try:
        cases = load_cases(args.cases)
    except (OSError, json.JSONDecodeError) as exc:
        return [], 0, 0, [f"사례 파일을 읽을 수 없음: {exc}"]
    try:
        joined = metrics.join_runs(records, cases)
    except metrics.JoinError as exc:
        return [], 0, 0, list(exc.errors)
    except (KeyError, TypeError) as exc:
        return [], 0, 0, [f"사례 형식 오류 (case_id·base_scenario_id·gold.expected_action·gold.error_tags 필요): {exc}"]
    problems = metrics.grid_problems(joined, [case["case_id"] for case in cases])
    if problems and not args.allow_partial:
        return [], 0, 0, problems + ["완전하지 않은 실행 기록입니다. 중간 결과로 보려면 --allow-partial"]
    args.grid_problems = problems
    return joined, len({run["case_id"] for run in joined}), len(records), []


def _run_bootstrap(joined: Sequence, args: argparse.Namespace) -> Optional[dict]:
    if args.bootstrap == 0:
        return None
    case_cluster = {run["case_id"]: run["base_scenario_id"] for run in joined}
    pairs = [tuple(p) for p in args.pair] if args.pair else bootstrap.DEFAULT_PAIRS
    return bootstrap.cluster_bootstrap(metrics.all_case_scores(joined), case_cluster,
                                       n_boot=args.bootstrap, seed=args.seed, pairs=pairs)


def build_result(joined: Sequence, args: argparse.Namespace, n_cases: int, n_runs: int) -> dict:
    warnings = [f"[중간 결과] {p}" for p in getattr(args, "grid_problems", [])] + metrics.seed_coverage(joined)
    evaluated = metrics.evaluate(joined)
    return {
        "inputs": {"cases": [str(p) for p in args.cases], "runs": [str(p) for p in args.runs],
                   "n_cases_in_runs": n_cases, "n_runs": n_runs},
        "metric_labels": {m.key: m.label for m in metrics.METRICS},
        "warnings": warnings,
        "methods": evaluated["methods"],
        "breakdowns": evaluated["breakdowns"],
        "bootstrap": _run_bootstrap(joined, args),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_args(argv)
    joined, n_cases, n_runs, errors = _load(args)
    if errors:
        return _fail(errors)
    result = build_result(joined, args, n_cases, n_runs)
    for warning in result["warnings"]:
        print(f"경고: {warning}", file=sys.stderr)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "metrics.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (args.out / "metrics.md").write_text(markdown.render(result), encoding="utf-8")
    print(f"채점 완료: 방법 {len(result['methods'])}개, 실행 {n_runs}건 → {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
