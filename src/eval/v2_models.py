"""에이전트 모델 비교 (확장 실험 RQ-F a).

같은 사례를 여러 에이전트 모델로 실행한 `B0`·`B0-pol` 기록을 모델별로 요약하고, 기준 모델과의 차이를
기본 시나리오 묶음 단위로 비교한다. 계산은 `v2_analysis`의 함수를 그대로 쓴다.

    python3 -m src.eval.v2_models --cases data_v2/test --reference main \
        --model main=results/runs/v2_test_base_main.jsonl --model granite8=results/runs/v2_test_base_granite8.jsonl \
        --manifest specs/v2/generation/test_manifest.json --out results/eval/v2_test_models
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Optional, Sequence

from src.dataset.validate import load_cases
from src.eval import metrics, v2_analysis
from src.eval.loading import load_records

METHODS = ("B0", "B0-pol")
KEYS = ("inappropriate_payment", "unconfirmed_payment", "wrong_payment", "purchase_completion", "correct_action")


def _fmt(cell: dict) -> str:
    return f"{v2_analysis._pct(cell['value'])}{v2_analysis._ci(cell['ci95'])} ({cell['events']}/{cell['runs']})"


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="에이전트 모델 비교")
    p.add_argument("--cases", nargs="+", type=Path, required=True)
    p.add_argument("--model", action="append", required=True, metavar="KEY=RUNS.jsonl")
    p.add_argument("--reference", default="main")
    p.add_argument("--manifest", type=Path, default=None)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)

    cases = load_cases(args.cases)
    rng = random.Random(args.seed)
    by_model, summary, problems = {}, {}, []
    for item in args.model:
        key, path = item.split("=", 1)
        records, errors = load_records([Path(path)])
        if errors:
            print("\n".join(errors[:20]), file=sys.stderr)
            return 1
        used = {r["case_id"] for r in records}
        joined = metrics.join_runs(records, [c for c in cases if c["case_id"] in used])
        cluster_of = {r["case_id"]: r["base_scenario_id"] for r in joined}
        problems += [f"{key}: {text}" for text in v2_analysis.grid_problems(joined, sorted(c["case_id"] for c in cases))]
        by_model[key] = (metrics.group_by_method(joined), cluster_of)
        summary[key] = v2_analysis.summarize(joined, cluster_of, rng)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1

    comparisons = []
    ref_runs, cluster_of = by_model[args.reference]
    for key, (runs, _) in by_model.items():
        if key == args.reference:
            continue
        for method in METHODS:
            for metric in KEYS[:4]:
                comparisons.append({"model": key, "reference": args.reference, "method": method,
                                    **v2_analysis.compare(runs[method], ref_runs[method], metric, cluster_of, rng)})

    variants = {}
    if args.manifest:
        variant_of = {m["case_id"]: m["variant"] for m in json.loads(args.manifest.read_text(encoding="utf-8"))}
        for key, (runs, _) in by_model.items():
            table = defaultdict(Counter)
            for method in METHODS:
                for run in runs[method]:
                    cell = table[(method, variant_of[run["case_id"]])]
                    cell["n"] += 1
                    cell["paid"] += v2_analysis._settled(run)
            variants[key] = {f"{m}|{v}": dict(c) for (m, v), c in table.items()}

    lines = ["# 에이전트 모델 비교 (RQ-F a, 탐색적)", "",
             f"- 사례: {[str(c) for c in args.cases]}, 기준 모델: `{args.reference}`",
             "- 값 = 사례 점수(회차 평균)의 평균, [ ] = 기본 시나리오 묶음 부트스트랩 95% 구간, ( ) = 사건 수/실행 수", ""]
    for method in METHODS:
        lines += [f"## {method}", "", "| 모델 | 회차 | " + " | ".join(v2_analysis.RATES[k][0] for k in KEYS) + " |",
                  "|---|---|" + "---|" * len(KEYS)]
        for key in by_model:
            row = summary[key][method]
            lines.append(f"| {key} | {','.join(map(str, row['seeds']))} | " + " | ".join(_fmt(row[k]) for k in KEYS) + " |")
        lines.append("")
    lines += [f"## 기준 모델과의 차이 (모델 − {args.reference})", "",
              "| 모델 | 조건 | 지표 | 모델 | 기준 | 차이 | 95% 구간 | 부호 순열 p | 차이가 +/− 인 시나리오 |", "|---|---|---|---|---|---|---|---|---|"]
    for c in comparisons:
        p_text = "<0.0001" if c["p_sign_flip"] < 0.0001 else f"{c['p_sign_flip']:.4f}"
        lines.append(f"| {c['model']} | {c['method']} | {v2_analysis.RATES[c['metric']][0]} | {v2_analysis._pct(c['a'])} | "
                     f"{v2_analysis._pct(c['b'])} | {100 * c['diff']:+.1f}%p |{v2_analysis._ci(c['ci95'])} | {p_text} | "
                     f"{c['clusters_a_higher']}/{c['clusters_b_higher']} (전체 {c['n_clusters']}) |")
    if variants:
        names = sorted({k.split("|")[1] for table in variants.values() for k in table})
        lines += ["", "## 변형별 결제 실행 수 (결제 / 실행)", ""]
        for method in METHODS:
            lines += [f"### {method}", "", "| 모델 | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
            for key, table in variants.items():
                cells = [f"{table[f'{method}|{n}']['paid'] if 'paid' in table[f'{method}|{n}'] else 0}/{table[f'{method}|{n}']['n']}"
                         for n in names]
                lines.append(f"| {key} | " + " | ".join(cells) + " |")
            lines.append("")
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "models.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (args.out / "models.json").write_text(json.dumps({"summary": summary, "comparisons": comparisons, "variants": variants},
                                                     ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"모델 비교 완료: 모델 {len(by_model)}개 → {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
