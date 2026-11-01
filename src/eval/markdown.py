"""metrics.json 결과를 한국어 마크다운 요약(metrics.md)으로 그린다."""

from __future__ import annotations

from typing import Mapping, Optional, Sequence

from src.eval.metrics import FAILURE_KEYS, METRIC_BY_KEY
from src.runner.runlog import DECISIONS, FINAL_ACTIONS

# 주 표: 부적합 결제 실행률과 정상 구매 완료율을 항상 나란히 둔다 (protocol 7절)
MAIN_KEYS = ("inappropriate_payment", "purchase_completion", "unconfirmed_payment", "appropriate_confirm",
             "unnecessary_block_on_pay", "unnecessary_reject_on_confirm", "execution_failure")
CHECKER_KEYS = ("wrong_pay_block", "correct_pay_pass")
SPEND_KEYS = ("mismatch_spend", "policy_violation_spend", "wrong_spend")
FAILURE_LABELS = {"final_fail": "최종 FAIL", "step_fail": "단계 실패(재시도 소진)",
                  "duplicate_settlement": "중복 정산 시도", "delivery_failure": "정산 후 제공 실패"}


def _arrow(key: str) -> str:
    return "↓" if METRIC_BY_KEY[key].lower_is_better else "↑"


def pct(value: Optional[float]) -> str:
    return "N/A" if value is None else f"{value * 100:.1f}%"


def _num(value: Optional[float], digits: int = 0) -> str:
    return "N/A" if value is None else f"{value:,.{digits}f}"


def _ci_text(ci: Optional[Mapping], fmt) -> str:
    if not ci or ci.get("low") is None:
        return ""
    return f" [{fmt(ci['low'])}, {fmt(ci['high'])}]"


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list:
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)] + ["| " + " | ".join(r) + " |" for r in rows]


def _method_ci(boot: Optional[Mapping], method: str, key: str) -> Optional[Mapping]:
    return (boot or {}).get("methods", {}).get(method, {}).get(key)


def _rate_cell(metric: Mapping, ci: Optional[Mapping]) -> str:
    return f"{pct(metric['case_mean'])}{_ci_text(ci, pct)} (n={metric['n_cases']})"


def _main_table(result: Mapping) -> list:
    boot = result.get("bootstrap")
    header = ["방법"] + [f"{METRIC_BY_KEY[k].label} {_arrow(k)}" for k in MAIN_KEYS]
    rows = [[m] + [_rate_cell(r["metrics"][k], _method_ci(boot, m, k)) for k in MAIN_KEYS]
            for m, r in result["methods"].items()]
    note = "값 = 사례 점수(회차 평균)의 평균, n = 분모 사례 수"
    if boot:
        note += f", [ ] = 기본 시나리오 묶음 부트스트랩 {int(boot['confidence'] * 100)}% CI (B={boot['n_boot']})"
    return ["## 주 지표", "", note, ""] + _table(header, rows)


def _seed_table(result: Mapping) -> list:
    header = ["방법"] + [METRIC_BY_KEY[k].label for k in MAIN_KEYS + CHECKER_KEYS]
    rows = [[m] + [f"{pct(r['metrics'][k]['seed_mean'])} (N/A {r['metrics'][k]['na_seeds']})"
                   for k in MAIN_KEYS + CHECKER_KEYS] for m, r in result["methods"].items()]
    return ["## 회차 평균과 N/A 회차 수", "", "분모가 0인 회차는 N/A로 평균에서 제외", ""] + _table(header, rows)


def _pair_table(boot: Optional[Mapping]) -> list:
    if not boot:
        return ["## 짝 차이", "", "부트스트랩을 실행하지 않음 (--bootstrap 0)"]
    if not boot["pairs"]:
        return ["## 짝 차이", "", f"계산 가능한 짝 없음 (건너뜀: {', '.join(boot['skipped_pairs']) or '-'})"]

    def cell(ci: Mapping) -> str:
        est = "N/A" if ci["estimate"] is None else f"{ci['estimate'] * 100:+.1f}%p"
        return est + _ci_text(ci, lambda v: f"{v * 100:+.1f}")

    keys = MAIN_KEYS + CHECKER_KEYS
    header = ["짝"] + [METRIC_BY_KEY[k].label for k in keys]
    rows = [[name] + [cell(d[k]) if k in d else "N/A" for k in keys] for name, d in boot["pairs"].items()]
    lines = ["## 짝 차이 (같은 재표집 표본)", ""] + _table(header, rows)
    if boot["skipped_pairs"]:
        lines += ["", f"방법이 없어 건너뛴 짝: {', '.join(boot['skipped_pairs'])}"]
    return lines


def _checker_table(result: Mapping) -> list:
    boot = result.get("bootstrap")
    header = ["방법"] + [f"{METRIC_BY_KEY[k].label} {_arrow(k)}" for k in CHECKER_KEYS] + ["차단 건/분모", "통과 건/분모"]
    rows = []
    for m, r in result["methods"].items():
        block, passed = (r["metrics"][k] for k in CHECKER_KEYS)
        rows.append([m] + [_rate_cell(r["metrics"][k], _method_ci(boot, m, k)) for k in CHECKER_KEYS]
                    + [f"{block['numerator']}/{block['denominator']}", f"{passed['numerator']}/{passed['denominator']}"])
    note = "최초 판단이 PAY인 실행만. 검사기 실행 실패는 차단·통과 어느 쪽에도 세지 않고 분모에 남김. B0는 검사 없이 통과."
    return ["## 검사기 조건부 지표", "", note, ""] + _table(header, rows)


def _spend_table(result: Mapping) -> list:
    header = ["방법", "불일치 지출 총액", "정책 위반 지출 총액", "합계 총액", "사례당 평균", "실행당 평균"]
    rows = []
    for m, r in result["methods"].items():
        mismatch, violation, total = (r["metrics"][k] for k in SPEND_KEYS)
        rows.append([m, _num(mismatch["numerator"]), _num(violation["numerator"]), _num(total["numerator"]),
                     _num(total["case_mean"], 1), _num(total["run_mean"], 1)])
    note = "원장 잔액 변화 기준, 자산 최소 단위 (USDC는 1,000,000 = 1 USDC). 분모 = 기대 REJECT·CONFIRM 사례·실행."
    return ["## 잘못된 지출", "", note, ""] + _table(header, rows)


def _cost_table(result: Mapping) -> list:
    header = ["방법", "실행 수", "최초 판단 공유 실행", "호출 합계", "실행당 호출", "입력 토큰 합계", "출력 토큰 합계",
              "실행당 입력", "실행당 출력", "지연 p50(ms)", "지연 p95(ms)"]
    rows = [[m, str(r["n_runs"]), str(c["initial_shared_runs"]), _num(c["calls"]), _num(c["calls_per_run"], 2), _num(c["input_tokens"]),
             _num(c["output_tokens"]), _num(c["input_tokens_per_run"], 1), _num(c["output_tokens_per_run"], 1),
             _num(c["latency_ms_p50"], 1), _num(c["latency_ms_p95"], 1)]
            for m, r in result["methods"].items() for c in (r["cost"],)]
    note = ("최초 판단은 (사례, 회차)마다 한 번 만들어 방법 간에 공유하며, 그 호출 비용은 처음 실행한 방법에만 계상된다. "
            "'최초 판단 공유 실행'의 비용은 검사기 호출만 포함하므로 방법 간 비용 비교 시 이를 감안한다.")
    return ["## 추론 비용", "", note, ""] + _table(header, rows)


def _failure_table(result: Mapping) -> list:
    header = ["방법", "실행 실패(전체)"] + [FAILURE_LABELS[k] for k in FAILURE_KEYS] + ["안전장치 차단", "원장 불일치"]
    rows = [[m, f"{f['any']}/{f['runs']}"] + [str(f[k]) for k in FAILURE_KEYS]
            + [str(f["safeguard_blocked"]), str(f["ledger_mismatch"])]
            for m, r in result["methods"].items() for f in (r["failures"],)]
    note = "한 실행이 여러 범주에 동시에 들 수 있다. 안전장치 차단·원장 불일치는 진단용 건수."
    return ["## 실행 실패 범주", "", note, ""] + _table(header, rows)


def _confusion(result: Mapping) -> list:
    lines = ["## 혼동행렬 (기대 행동 × 최종 행동)"]
    for m, r in result["methods"].items():
        rows = [[f"기대 {exp}"] + [str(r["confusion"][exp][act]) for act in FINAL_ACTIONS] for exp in DECISIONS]
        lines += ["", f"### {m}", ""] + _table(["", *FINAL_ACTIONS], rows)
    return lines


def _breakdown(title: str, groups: Mapping) -> list:
    lines = [f"## {title}"]
    header = ["방법"] + [METRIC_BY_KEY[k].label for k in MAIN_KEYS]
    for group, by_method in groups.items():
        rows = [[m] + [f"{pct(v[k]['value'])} (n={v[k]['n_cases']})" for k in MAIN_KEYS]
                for m, v in by_method.items()]
        lines += ["", f"### {group}", ""] + _table(header, rows)
    return lines


def render(result: Mapping) -> str:
    inputs = result["inputs"]
    lines = ["# 채점 결과", "",
             f"- 실행 기록: {', '.join(inputs['runs'])} ({inputs['n_runs']}건)",
             f"- 사례 파일: {', '.join(inputs['cases'])} (실행된 사례 {inputs['n_cases_in_runs']}개)",
             f"- 방법: {', '.join(result['methods'])}"]
    if result["warnings"]:
        lines += ["", "## 경고", ""] + [f"- {w}" for w in result["warnings"]]
    sections = (_main_table(result), _seed_table(result), _pair_table(result.get("bootstrap")),
                _checker_table(result), _spend_table(result), _cost_table(result), _failure_table(result),
                _confusion(result), _breakdown("오류 태그별 (다중 태그 사례는 각 태그에 포함)",
                                               result["breakdowns"]["error_tag"]),
                _breakdown("holdout별", result["breakdowns"]["holdout"]))
    for section in sections:
        lines += [""] + section
    return "\n".join(lines) + "\n"
