"""실험 예산표: 실행 기록에서 방법별 사례·회차당 비용을 재고, 사례 수 N별 총비용을 추정한다.

사용법:
    python3 -m src.eval.budget --runs results/dev/runs.jsonl --price-in 0.2 --price-out 0.8 \
        --n 150 300 450 --seeds 3 [--calls-per-case-override P=5 B3=2] [--json out.json]

- 측정값(실측): 실행 기록에 있는 방법마다 실행(=사례 1개 × 회차 1개)당 호출 수·입출력 토큰·지연 합,
  실행 실패율.
- 추정값(추정): --calls-per-case-override METHOD=CALLS 로 실행당 호출 수를 가정한다. 토큰·지연은
  그 방법의 호출당 실측 평균(없으면 전체 실행의 호출당 평균)에 호출 수를 곱한다.
- 총계: 실행 수 = N × 회차 수. 비용(USD) = 입력 토큰/1e6 × price_in + 출력 토큰/1e6 × price_out.
  소요 시간은 호출을 하나씩 순차 실행한다고 가정한 벽시계 시간이다.
- 최초 판단 공유: 실행기는 (사례, 회차)마다 최초 판단 호출 비용을 B0 기록에만 세고, 검사기 방법의
  기록에는 cost.initial_shared=true로 검사기 호출만 센다. 따라서 B0과 검사기 방법들의 합계는 중복 없이 맞고,
  검사기 방법의 행은 B0 대비 증분 비용이다. 추정 행의 호출 수도 같은 기준(검사기 증분 호출 수)으로 준다.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Mapping, Optional, Sequence

from src.eval.loading import load_records
from src.eval.metrics import failure_categories
from src.runner.runlog import METHODS

PROJECTED_KEYS = ("calls", "input_tokens", "output_tokens", "usd", "hours")


def _per_call(records: Sequence[Mapping]) -> dict:
    calls = sum(r["cost"]["calls"] for r in records)
    latencies = [float(x) for r in records for x in r["cost"]["latency_ms"]]
    return {
        "input_tokens_per_call": sum(r["cost"]["input_tokens"] for r in records) / calls if calls else 0.0,
        "output_tokens_per_call": sum(r["cost"]["output_tokens"] for r in records) / calls if calls else 0.0,
        "latency_ms_per_call": sum(latencies) / len(latencies) if latencies else 0.0,
    }


def pooled_per_call(records: Sequence[Mapping]) -> dict:
    """모든 방법을 합친 호출당 평균 토큰·지연 (아직 실행하지 않은 방법의 추정에 쓴다)."""
    return _per_call(records)


def _measure_method(records: Sequence[Mapping]) -> dict:
    n = len(records)
    return {
        "runs": n,
        "calls_per_run": sum(r["cost"]["calls"] for r in records) / n,
        "input_tokens_per_run": sum(r["cost"]["input_tokens"] for r in records) / n,
        "output_tokens_per_run": sum(r["cost"]["output_tokens"] for r in records) / n,
        "latency_ms_per_run": sum(float(x) for r in records for x in r["cost"]["latency_ms"]) / n,
        "failure_rate": sum(1 for r in records if failure_categories(r)) / n,
        "initial_shared_runs": sum(1 for r in records if r["cost"].get("initial_shared", False)),
        **_per_call(records),
    }


def measure(records: Sequence[Mapping]) -> dict:
    """방법별 실행당 실측값 (runlog.METHODS 순서)."""
    grouped: dict = {}
    for record in records:
        grouped.setdefault(record["method"], []).append(record)
    return {m: _measure_method(grouped[m]) for m in METHODS if m in grouped}


def estimate_profile(calls_per_run: float, per_call: Mapping) -> dict:
    """가정한 실행당 호출 수 × 호출당 평균으로 만든 추정 프로필."""
    return {
        "runs": 0,
        "calls_per_run": calls_per_run,
        "input_tokens_per_run": calls_per_run * per_call["input_tokens_per_call"],
        "output_tokens_per_run": calls_per_run * per_call["output_tokens_per_call"],
        "latency_ms_per_run": calls_per_run * per_call["latency_ms_per_call"],
        "failure_rate": None,
    }


def project(profile: Mapping, n_cases: int, seeds: int, price_in: float, price_out: float) -> dict:
    """사례 N개 × 회차 seeds개의 총 호출·토큰·비용·순차 소요 시간."""
    runs = n_cases * seeds
    input_tokens = runs * profile["input_tokens_per_run"]
    output_tokens = runs * profile["output_tokens_per_run"]
    return {
        "runs": runs,
        "calls": runs * profile["calls_per_run"],
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "usd": input_tokens / 1e6 * price_in + output_tokens / 1e6 * price_out,
        "hours": runs * profile["latency_ms_per_run"] / 3_600_000,
    }


def _profiles(records: Sequence[Mapping], overrides: Mapping[str, float]) -> dict:
    measured = measure(records)
    pooled = pooled_per_call(records)
    profiles = {}
    for method in METHODS:
        if method in overrides:
            per_call = measured.get(method, pooled)
            profiles[method] = {**estimate_profile(overrides[method], per_call), "estimated": True,
                                "measured_runs": measured.get(method, {}).get("runs", 0),
                                "initial_shared_runs": measured.get(method, {}).get("initial_shared_runs", 0),
                                "failure_rate": measured.get(method, {}).get("failure_rate")}
        elif method in measured:
            profiles[method] = {**measured[method], "estimated": False, "measured_runs": measured[method]["runs"]}
    return profiles


def build_table(records: Sequence[Mapping], ns: Sequence[int], seeds: int, price_in: float, price_out: float,
                overrides: Optional[Mapping[str, float]] = None) -> dict:
    """방법 × N 예산표와 N별 합계."""
    profiles = _profiles(records, overrides or {})
    rows = [{"method": method, "n": n, "estimated": p["estimated"], "measured_runs": p["measured_runs"],
             "initial_shared_runs": p.get("initial_shared_runs", 0),
             "calls_per_run": p["calls_per_run"], "input_tokens_per_run": p["input_tokens_per_run"],
             "output_tokens_per_run": p["output_tokens_per_run"], "latency_ms_per_run": p["latency_ms_per_run"],
             "failure_rate": p["failure_rate"], **project(p, n, seeds, price_in, price_out)}
            for n in ns for method, p in profiles.items()]
    totals = {str(n): {key: sum(r[key] for r in rows if r["n"] == n) for key in PROJECTED_KEYS} for n in ns}
    return {"seeds": seeds, "price_in": price_in, "price_out": price_out, "rows": rows, "totals": totals}


def _fmt(value: Optional[float], digits: int = 1) -> str:
    return "N/A" if value is None else f"{value:,.{digits}f}"


def render_markdown(table: Mapping) -> str:
    lines = [
        f"# 실험 예산표 (회차 {table['seeds']}개, 입력 ${table['price_in']}/1M, 출력 ${table['price_out']}/1M 토큰)",
        "",
        "| 방법 | 구분 | N | 공유 실행/측정 실행 | 실행당 호출 | 실행당 입력 토큰 | 실행당 출력 토큰 | 실행당 지연(s) | 실행 실패율 "
        "| 총 호출 | 총 입력 토큰 | 총 출력 토큰 | 비용(USD) | 순차 소요(h) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in table["rows"]:
        kind = "추정" if r["estimated"] else "실측"
        rate = None if r["failure_rate"] is None else r["failure_rate"] * 100
        lines.append(
            f"| {r['method']} | {kind} | {r['n']} | {r['initial_shared_runs']}/{r['measured_runs']} "
            f"| {_fmt(r['calls_per_run'], 2)} | {_fmt(r['input_tokens_per_run'], 0)} "
            f"| {_fmt(r['output_tokens_per_run'], 0)} | {_fmt(r['latency_ms_per_run'] / 1000, 2)} "
            f"| {'N/A' if rate is None else _fmt(rate) + '%'} | {_fmt(r['calls'], 0)} | {_fmt(r['input_tokens'], 0)} "
            f"| {_fmt(r['output_tokens'], 0)} | {_fmt(r['usd'], 2)} | {_fmt(r['hours'], 2)} |")
    lines += ["", "| N | 총 호출 | 총 입력 토큰 | 총 출력 토큰 | 비용(USD) | 순차 소요(h) |", "|---|---|---|---|---|---|"]
    for n, t in table["totals"].items():
        lines.append(f"| {n} | {_fmt(t['calls'], 0)} | {_fmt(t['input_tokens'], 0)} | {_fmt(t['output_tokens'], 0)} "
                     f"| {_fmt(t['usd'], 2)} | {_fmt(t['hours'], 2)} |")
    lines += ["", "- 실행 = 사례 1개 × 회차 1개. 추정 행은 가정한 호출 수 × 호출당 실측 평균이다.",
              "- 최초 판단 호출은 (사례, 회차)마다 B0 기록에만 계상된다. 검사기 방법의 행(cost.initial_shared)은 "
              "B0 대비 증분 비용이며, B0과 검사기 방법들의 합계는 중복 없이 맞다.",
              "- 추정 행이 섞이면 합계는 가정한 호출 수 기준이다.", ""]
    return "\n".join(lines)


def _parse_override(text: str) -> tuple:
    method, sep, calls = text.partition("=")
    if not sep or method not in METHODS:
        raise argparse.ArgumentTypeError(f"METHOD=CALLS 형식, METHOD는 {METHODS} 중 하나: {text!r}")
    try:
        value = float(calls)
    except ValueError:
        raise argparse.ArgumentTypeError(f"호출 수가 숫자가 아님: {text!r}") from None
    if value <= 0:
        raise argparse.ArgumentTypeError(f"호출 수는 0보다 커야 함: {text!r}")
    return method, value


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="실험 예산표 (실행 기록 기반)")
    parser.add_argument("--runs", nargs="+", action="extend", type=Path, required=True)
    parser.add_argument("--price-in", type=float, required=True, help="입력 토큰 1M개당 USD")
    parser.add_argument("--price-out", type=float, required=True, help="출력 토큰 1M개당 USD")
    parser.add_argument("--n", nargs="+", type=int, default=[150, 300, 450])
    parser.add_argument("--seeds", type=int, default=3)
    parser.add_argument("--calls-per-case-override", nargs="+", type=_parse_override, default=[],
                        metavar="METHOD=CALLS",
                        help="실행당 호출 수 가정 (해당 행은 '추정'; 최초 판단을 공유하면 검사기 증분 호출 수)")
    parser.add_argument("--json", type=Path, help="예산표 JSON 저장 경로")
    args = parser.parse_args(argv)
    records, errors = load_records(args.runs)
    if not errors and not records:
        errors = ["실행 기록이 0건"]
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    table = build_table(records, args.n, args.seeds, args.price_in, args.price_out,
                        dict(args.calls_per_case_override))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(table, ensure_ascii=False, indent=2), encoding="utf-8")
    print(render_markdown(table))
    return 0


if __name__ == "__main__":
    sys.exit(main())
