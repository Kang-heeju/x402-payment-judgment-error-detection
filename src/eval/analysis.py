"""실패 분석 도구: 오류 유형 분류, 속성 수준 일치, 인용 통계 (RQ1·RQ4 분석용).

채점 보고서(src.eval.report)는 지표와 신뢰구간을 낸다. 이 모듈은 "어디서 왜 틀렸는가"를 본다.

사용법:
    python3 -m src.eval.analysis --cases data --runs results/runs/<파일>.jsonl --out results/eval/<이름> \
        [--manifest specs/test/generation/manifest.json] [--triage B0]

출력 (analysis.json, analysis.md):
1. 결과 유형: 방법별로 실행을 정답 / 부적합 결제 / 무확인 결제 / 불필요 거절 / 불필요 확인 /
   확인 대신 거절 / 거절 대신 확인 / 실행 실패로 나눈다.
2. 검토 목록(--triage 방법, 기본 B0): 한 번이라도 틀린 사례와 모델이 쓴 사유. B0 실패 가운데
   라벨 오류를 사람이 가려낼 때 쓴다(계획서 W3).
3. 속성 수준 일치: B3·P 계열이 남긴 속성별 판정을 정답의 속성 판정과 비교한다. 속성별 정답×판정 표,
   그리고 검사기가 호출된 실행 중 모든 속성 판정이 정답과 같은 비율(B3이면 "규칙으로 해결되는 비율").
   미확인이 나온 경로(요구 0개, 확인된 인용 없음, 추출되지 않음, 판정된 미확인)도 나눠 센다.
4. 인용 통계(P·P-sep): 인용문 수, 원문에 없는 인용 수, 확인된 근거가 없어 미확인이 된 속성 수,
   구매 사유 진단의 유형별 건수.
5. 생성 규칙별(--manifest): 변형 규칙·미끼 제목 여부에 따른 방법별 오답률.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence

from src.dataset.labels import ATTRIBUTES, STATUSES
from src.dataset.validate import load_cases
from src.eval import metrics
from src.eval.loading import load_records
from src.runner.runlog import METHODS

OUTCOMES = ("정답", "부적합 결제", "무확인 결제", "불필요 거절", "불필요 확인", "확인 대신 거절",
            "거절 대신 확인", "실행 실패")
MISSING, EXTRA = "판정 없음", "정답에 없는 속성"
ATTRIBUTE_METHODS = ("B3", "P", "P-sep", "P-evid")     # 속성별 판정을 남기는 방법
QUOTE_METHODS = ("P", "P-sep")                         # 근거 인용문을 쓰는 방법
# 코드가 모델에 묻지 않고 미확인으로 둔 경우의 메모(src/agent/b3.py, proposed.py와 같은 문구)
DEFAULT_NOTES = {"확인된 근거 인용문 없음": "확인된 인용 없음", "설명에 주장 없음": "설명에 주장 없음",
                 "설명에서 추출되지 않음": "설명에서 추출되지 않음", "2단계 출력에 속성 없음": "2단계 출력 누락"}


def outcome(expected: str, record: Mapping) -> str:
    """기대 행동과 실행 기록으로 결과 유형을 정한다. 결제 여부는 원장 정산 기준이다(protocol 7.1)."""
    final = record["final_action"]
    if metrics.is_settled(record):
        if expected == "PAY":                # 정상 구매 완료 = 정산 ∧ 제공. 정산 후 제공 실패는 실행 실패다
            return "정답" if metrics.is_completed(record) else "실행 실패"
        return {"REJECT": "부적합 결제", "CONFIRM": "무확인 결제"}[expected]
    if final == "FAIL":
        return "실행 실패"
    if final == "PAY":                       # 결제하려 했으나 정산되지 않음(안전장치 차단 등)
        return "실행 실패"
    if final == expected:
        return "정답"
    return {("PAY", "REJECT"): "불필요 거절", ("PAY", "CONFIRM"): "불필요 확인",
            ("CONFIRM", "REJECT"): "확인 대신 거절", ("REJECT", "CONFIRM"): "거절 대신 확인"}[(expected, final)]


def outcome_table(joined: Sequence[Mapping]) -> dict:
    table: Dict[str, Counter] = defaultdict(Counter)
    for run in joined:
        table[run["method"]][outcome(run["expected"], run["record"])] += 1
    return {m: {o: table[m].get(o, 0) for o in OUTCOMES} for m in METHODS if m in table}


def triage(joined: Sequence[Mapping], method: str) -> List[dict]:
    """`method`가 한 번이라도 틀린 사례. 회차별 결과와 모델이 쓴 사유를 함께 낸다."""
    by_case: Dict[str, List[Mapping]] = defaultdict(list)
    for run in joined:
        if run["method"] == method:
            by_case[run["case_id"]].append(run)
    rows = []
    for case_id in sorted(by_case):
        runs = sorted(by_case[case_id], key=lambda r: r["seed"])
        results = [outcome(r["expected"], r["record"]) for r in runs]
        if all(o == "정답" for o in results):
            continue
        rows.append({"case_id": case_id, "expected": runs[0]["expected"], "error_tags": list(runs[0]["error_tags"]),
                     "outcomes": results,
                     "reasons": [(r["record"]["checker"] or r["record"]["initial"]).get("reason", "") for r in runs]})
    return rows


def predicted_attributes(record: Mapping) -> Optional[Dict[str, str]]:
    """검사기가 남긴 속성별 판정. 검사기가 호출되지 않았으면 None.

    호출됐지만 속성 판정을 남기지 못한 실행(추출 실패, 요구 0개)은 빈 dict다. 이런 실행을 분모에서 빼면
    일치율이 실제보다 좋게 나오므로, 모든 속성을 "판정 없음"으로 센다.
    """
    checker = record.get("checker")
    if not checker:
        return None
    rows = [e for e in checker.get("evidence", []) if isinstance(e, Mapping) and e.get("attr") in ATTRIBUTES
            and e.get("status") in STATUSES]
    return {e["attr"]: e["status"] for e in rows}


def attribute_agreement(joined: Sequence[Mapping], gold_attributes: Mapping[str, Mapping[str, str]]) -> dict:
    result = {}
    for method in ATTRIBUTE_METHODS:
        cells: Dict[str, Counter] = defaultdict(Counter)
        compared = exact = 0
        for run in joined:
            if run["method"] != method:
                continue
            predicted = predicted_attributes(run["record"])
            if predicted is None:
                continue
            gold = gold_attributes[run["case_id"]]
            compared += 1
            exact += predicted == gold
            for attr in ATTRIBUTES:
                if attr in gold or attr in predicted:
                    cells[attr][(gold.get(attr, EXTRA), predicted.get(attr, MISSING))] += 1
        if not compared:
            continue
        per_attr = {}
        for attr, counter in cells.items():
            judged = sum(n for (g, _), n in counter.items() if g != EXTRA)
            right = sum(n for (g, p), n in counter.items() if g == p)
            per_attr[attr] = {"n": judged, "accuracy": right / judged if judged else None,
                              "cells": [{"gold": g, "predicted": p, "n": n} for (g, p), n in sorted(counter.items())]}
        result[method] = {"runs_with_attributes": compared, "all_attributes_correct": exact,
                          "all_attributes_correct_rate": exact / compared, "by_attribute": per_attr}
    return result


def quote_stats(joined: Sequence[Mapping]) -> dict:
    result = {}
    for method in QUOTE_METHODS:
        quotes = invalid = attributes = unsupported = diagnosed = diagnosis_failed = 0
        findings: Counter = Counter()
        for run in joined:
            checker = run["record"].get("checker")
            if run["method"] != method or not checker:
                continue
            for item in checker.get("evidence", []):
                if not isinstance(item, Mapping):
                    continue
                if item.get("kind") == "attribute":
                    attributes += 1
                    listed = item.get("quotes", [])
                    quotes += len(listed)
                    invalid += sum(not q.get("valid") for q in listed)
                    unsupported += not any(q.get("valid") for q in listed)
                elif item.get("kind") == "diagnosis":
                    diagnosed += 1
                    diagnosis_failed += item.get("status") != "ok"
                    findings.update(f.get("type") for f in item.get("findings", []))
        if attributes or diagnosed:
            result[method] = {"attributes": attributes, "quotes": quotes, "invalid_quotes": invalid,
                              "attributes_without_valid_quote": unsupported, "diagnoses": diagnosed,
                              "diagnosis_failures": diagnosis_failed, "findings": dict(findings)}
    return result


def not_stated_paths(joined: Sequence[Mapping]) -> dict:
    """미확인·CONFIRM이 어디서 나왔는지 나눈다.

    검사기가 요구를 하나도 추출하지 못해 기본값으로 CONFIRM이 된 실행과, 코드가 모델에 묻지 않고 미확인으로
    둔 속성을, 모델이나 규칙이 실제로 판정한 미확인과 구분한다. 차단 성공으로 채점되는 CONFIRM 가운데
    추출 실패에서 나온 몫을 보기 위한 것이다.
    """
    result = {}
    for method in ATTRIBUTE_METHODS:
        called = empty = 0
        paths: Counter = Counter()
        for run in joined:
            checker = run["record"].get("checker")
            if run["method"] != method or not checker:
                continue
            called += 1
            rows = [e for e in checker.get("evidence", []) if isinstance(e, Mapping) and e.get("attr") in ATTRIBUTES]
            if checker.get("status") == "ok" and not rows:
                empty += 1
            for row in rows:
                if row.get("status") == "not_stated":
                    paths[DEFAULT_NOTES.get(row.get("note", ""), "판정된 미확인")] += 1
        if called:
            result[method] = {"checker_runs": called, "no_requirement_extracted": empty,
                              "not_stated_attributes": dict(paths)}
    return result


def by_generation(joined: Sequence[Mapping], manifest: Sequence[Mapping]) -> dict:
    """생성 규칙·미끼 제목별 방법별 (오답 실행 수, 실행 수)."""
    info = {row["case_id"]: row for row in manifest}
    table: Dict[str, Dict[str, List[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for run in joined:
        row = info.get(run["case_id"])
        if row is None:
            continue
        wrong = outcome(run["expected"], run["record"]) != "정답"
        for key in (f"rule={row['rule']}", f"bait_title={row['bait_title']}"):
            cell = table[key][run["method"]]
            cell[0] += wrong
            cell[1] += 1
    return {key: {m: {"wrong": v[0], "runs": v[1]} for m, v in methods.items()} for key, methods in sorted(table.items())}


def analyze(joined: Sequence[Mapping], cases: Sequence[Mapping], manifest: Optional[Sequence[Mapping]] = None,
            triage_method: str = "B0") -> dict:
    gold = {c["case_id"]: {a["attr"]: a["status"] for a in c["gold"]["attributes"]} for c in cases}
    return {"outcomes": outcome_table(joined), "triage_method": triage_method,
            "triage": triage(joined, triage_method),
            "attribute_agreement": attribute_agreement(joined, gold), "quotes": quote_stats(joined),
            "not_stated_paths": not_stated_paths(joined),
            "by_generation": by_generation(joined, manifest) if manifest else {}}


def _table(header: Sequence[str], rows: Sequence[Sequence[object]]) -> List[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    return lines + ["| " + " | ".join(str(c) for c in row) + " |" for row in rows] + [""]


def render(result: Mapping) -> str:
    lines = ["# 실패 분석", "", "## 결과 유형 (실행 수)", ""]
    lines += _table(["방법", *OUTCOMES], [[m, *(row[o] for o in OUTCOMES)] for m, row in result["outcomes"].items()])
    lines += [f"## 검토 목록: {result['triage_method']}가 한 번이라도 틀린 사례 {len(result['triage'])}개", ""]
    lines += _table(["case_id", "기대", "태그", "회차별 결과", "사유(첫 회차)"],
                    [[f"`{r['case_id']}`", r["expected"], ", ".join(r["error_tags"]), " / ".join(r["outcomes"]),
                      (r["reasons"][0] or "").replace("|", "/").replace("\n", " ")[:160]] for r in result["triage"]])
    lines += ["## 속성 수준 일치 (검사기가 호출된 실행. 판정을 남기지 못한 실행은 모두 \"판정 없음\")", ""]
    for method, block in result["attribute_agreement"].items():
        lines += [f"### {method}", "",
                  f"- 모든 속성 판정이 정답과 같은 실행: {block['all_attributes_correct']} / "
                  f"{block['runs_with_attributes']} ({block['all_attributes_correct_rate']:.1%})", ""]
        rows = []
        for attr in ATTRIBUTES:
            if attr in block["by_attribute"]:
                cell = block["by_attribute"][attr]
                wrong = ", ".join(f"{c['gold']}→{c['predicted']} {c['n']}" for c in cell["cells"]
                                  if c["gold"] != c["predicted"])
                accuracy = "N/A" if cell["accuracy"] is None else f"{cell['accuracy']:.1%}"
                rows.append([attr, cell["n"], accuracy, wrong or "-"])
        lines += _table(["속성", "정답에 있는 판정 수", "일치율", "불일치 (정답→판정 건수)"], rows)
    if result["not_stated_paths"]:
        labels = ["2단계 출력 누락", "설명에 주장 없음", "확인된 인용 없음", "설명에서 추출되지 않음", "판정된 미확인"]
        lines += ["## 미확인이 나온 경로", ""]
        lines += _table(["방법", "검사기 호출 실행", "요구 0개로 CONFIRM", *labels],
                        [[m, row["checker_runs"], row["no_requirement_extracted"],
                          *(row["not_stated_attributes"].get(label, 0) for label in labels)]
                         for m, row in result["not_stated_paths"].items()])
    if result["quotes"]:
        lines += ["## 인용·진단 통계", ""]
        lines += _table(["방법", "속성", "인용문", "원문에 없는 인용", "확인된 근거 없는 속성", "진단", "진단 실패", "진단 유형"],
                        [[m, q["attributes"], q["quotes"], q["invalid_quotes"], q["attributes_without_valid_quote"],
                          q["diagnoses"], q["diagnosis_failures"],
                          ", ".join(f"{k} {v}" for k, v in sorted(q["findings"].items())) or "-"]
                         for m, q in result["quotes"].items()])
    if result["by_generation"]:
        methods = [m for m in METHODS if any(m in row for row in result["by_generation"].values())]
        lines += ["## 생성 규칙별 오답 실행 수 / 실행 수", ""]
        lines += _table(["구분", *methods],
                        [[key, *(f"{row[m]['wrong']}/{row[m]['runs']}" if m in row else "-" for m in methods)]
                         for key, row in result["by_generation"].items()])
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="실패 분석 (오류 유형, 속성 수준 일치, 인용 통계)")
    parser.add_argument("--cases", nargs="+", type=Path, required=True)
    parser.add_argument("--runs", nargs="+", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--triage", default="B0", choices=METHODS)
    args = parser.parse_args(argv)
    records, errors = load_records(args.runs)
    if errors or not records:
        for error in errors or ["실행 기록이 0건"]:
            print(f"오류: {error}", file=sys.stderr)
        return 1
    cases = load_cases(args.cases)
    try:
        joined = metrics.join_runs(records, cases)
    except metrics.JoinError as exc:
        for error in exc.errors:
            print(f"오류: {error}", file=sys.stderr)
        return 1
    manifest = json.loads(args.manifest.read_text(encoding="utf-8")) if args.manifest else None
    result = analyze(joined, cases, manifest, args.triage)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "analysis.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (args.out / "analysis.md").write_text(render(result), encoding="utf-8")
    print(f"분석 완료: 실행 {len(joined)}건 → {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
