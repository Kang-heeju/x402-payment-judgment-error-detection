"""확장 실험(v2) 실행기 (docs/protocol-v2.md 4·6절). 본 실험(freeze-v1)의 실행기·방법은 건드리지 않는다.

본 실험에서 검사기는 정책을 받지 않은 B0의 PAY 판단에 붙었다. 사후 분석에서 정책 문구만 준 B0(`B0-pol`)가
단순 검사기와 같은 수준이었으므로, v2는 **정책을 아는 에이전트(B0-pol) 위에 검사기를 얹었을 때의 추가 효과**를 본다.

조건 (방법 이름):
- `B0`      : 정책 없는 최초 판단을 그대로 실행 (본 실험의 B0와 같은 프롬프트).
- `B0-pol`  : 정책·속성 정의를 받은 최초 판단을 그대로 실행 (`b0_policy.py`와 같은 프롬프트).
- `pol+B2`, `pol+P`, `pol+P2`, `pol+P2-sep`, `pol+P2-evid`:
              B0-pol의 판단이 PAY일 때만 해당 검사기를 호출한다. 최초 판단은 `--initial-from`의 B0-pol 기록을 쓴다.
              `pol+P`는 본 실험의 P와 같은 1~3단계·결정 규칙이며, 행동에 영향이 없는 4단계(구매 사유 진단) 호출만 뺀다.

사용법:
    python3 -m src.runner.v2 --cases data_v2/test --methods B0 B0-pol --seeds 0 1 --model main \
        --max-cost-usd 1.2 --out results/runs/v2_test_base_main.jsonl
    python3 -m src.runner.v2 --cases data_v2/test --methods pol+B2 pol+P2 --seeds 0 1 --model main \
        --initial-from results/runs/v2_test_base_main.jsonl --max-cost-usd 1.5 --out results/runs/v2_test_chk_main.jsonl

기록은 끝나는 대로 `<out>.partial`에 쓰고, `--resume`이면 이미 끝난 (방법, 사례, 회차)를 건너뛴다.
`--price-usdc`를 주면 모든 사례의 결제 금액을 그 값으로 바꿔 실행한다(금액 민감도 실험, 사례 ID에 접미사를 붙인다).
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import logging
import sys
from concurrent.futures import CancelledError, ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from src.agent import checkers, decide, llm as llm_mod, prompts, proposed, proposed_v2
from src.agent.decide import StepResult
from src.agent.llm import LLMClient, LLMResponse
from src.dataset import validate
from src.runner import b0_policy, cli, execute, runlog

log = logging.getLogger("runner")
BASE_METHODS = ("B0", "B0-pol")
BASE_OF_CHECKERS = "B0-pol"


class SkipDiagnosis(LLMClient):
    """P의 4단계(구매 사유 진단) 호출만 가로채 빈 결과를 돌려준다. 1~3단계와 결정 규칙은 그대로다."""

    def __init__(self, inner: LLMClient):
        self._inner = inner
        self.model_record = inner.model_record

    def complete(self, messages, schema, seed) -> LLMResponse:
        if schema is proposed.STEP4_SCHEMA:
            return LLMResponse('{"findings": []}', 0, 0, 0.0, "skipped", "skipped")
        return self._inner.complete(messages, schema, seed)


def _p_without_diagnosis(llm, view, initial, seed, retries):
    return proposed.make_checker(True, True)(SkipDiagnosis(llm), view, initial, seed, retries)


CHECKERS = {
    "pol+B2": (checkers.b2_checker, checkers.B2_PROMPT_HASH),
    "pol+P": (_p_without_diagnosis, prompts.prompt_hash(proposed.variant_prompt_hash(True, True), "no-diagnosis")),
    **{f"pol+{name}": (proposed_v2.make_checker(separate, evidence), proposed_v2.variant_prompt_hash(separate, evidence))
       for name, (separate, evidence) in proposed_v2.VARIANTS.items()},
}
METHODS = BASE_METHODS + tuple(CHECKERS)


def method_prompt_hash(method: str) -> str:
    if method == "B0":
        return decide.method_prompt_hash("B0")
    if method == "B0-pol":
        return b0_policy.PROMPT_HASH
    return prompts.prompt_hash(b0_policy.PROMPT_HASH, CHECKERS[method][1])


def register() -> None:
    for method, (checker, prompt_hash) in CHECKERS.items():
        decide.register_checker(method, checker, prompt_hash)


def repriced(cases: Sequence[Mapping], price_usdc: float) -> List[dict]:
    """모든 사례의 결제 금액을 바꾼 사본. 사례 ID에 금액 접미사를 붙여 원본과 구별한다."""
    amount = int(round(price_usdc * 10 ** prompts.USDC_DECIMALS))
    tag = f"p{amount}"
    out = []
    for case in cases:
        new = copy.deepcopy(dict(case))
        new["case_id"] = f"{case['case_id']}-{tag}"
        new["base_scenario_id"] = case["base_scenario_id"]
        new["candidates"][0]["payment_requirements"]["amount"] = str(amount)
        out.append(new)
    return out


def load_cases(paths: Sequence[str], require_review: bool) -> List[dict]:
    """v1 `data`와 주어진 경로를 함께 검증한다(분할 간 기본 시나리오 겹침 포함)."""
    config = validate.load_config()
    cases = validate.load_cases([Path(p) for p in paths])
    everything = validate.load_cases([cli.ROOT / "data"]) + [c for c in cases if "data_v2" in json.dumps(paths)]
    seen, merged = set(), []
    for case in everything:                      # 같은 사례를 두 번 읽은 경우(경로가 data 아래일 때) 중복 제거
        if case["case_id"] not in seen:
            seen.add(case["case_id"])
            merged.append(case)
    errors = validate.validate_collection(merged, config)
    errors += validate.validate_collection(cases, config) if cases else ["사례가 0개입니다."]
    if errors:
        raise SystemExit("사례 검증 실패 — 실행하지 않습니다:\n" + "\n".join(sorted(set(errors))[:20]))
    if require_review:
        reviewed = cli.reviewed_case_ids([Path(p) for p in paths])
        missing = [c["case_id"] for c in cases if c["case_id"] not in reviewed]
        if missing:
            raise SystemExit(f"검수 기록이 없는 사례 {len(missing)}개 — 실행하지 않습니다 (REVIEW.md 확인, 예: {missing[:5]})")
    return cases


def load_initials(path: Path, gen_config_hash: str) -> Dict[Tuple[str, int], StepResult]:
    initials, mismatched = {}, set()
    for record in runlog.read_jsonl(path):
        if record.get("method") != BASE_OF_CHECKERS:
            continue
        if record.get("gen_config_hash") != gen_config_hash or record.get("prompt_hash") != b0_policy.PROMPT_HASH:
            mismatched.add((record.get("gen_config_hash"), record.get("prompt_hash")))
        key = (record["case_id"], record["seed"])
        if key in initials:
            raise SystemExit(f"--initial-from에 같은 (사례, 회차)의 {BASE_OF_CHECKERS} 기록이 둘 이상입니다: {key}")
        initials[key] = StepResult.from_record(record["initial"])
    if mismatched:
        raise SystemExit(f"--initial-from의 기록이 지금의 모델·생성 설정·프롬프트와 다릅니다: {sorted(mismatched)[:3]}")
    return initials


def run_one(case: Mapping, method: str, seed: int, llm: LLMClient, settings: execute.RunSettings,
            initial: Optional[StepResult]) -> dict:
    if method == "B0":
        return execute.run_case(case, "B0", seed, llm, settings)
    if method == "B0-pol":
        return b0_policy.run_one(case, seed, llm, settings)
    if initial is None:
        raise KeyError(f"최초 판단 없음: {case['case_id']} seed={seed}")
    record = execute.run_case(case, method, seed, llm, settings, initial=initial)
    if method == "pol+P" and record["checker"] is not None and "skipped" in record["cost"]["providers"]:
        cost = dict(record["cost"])              # 가로챈 4단계는 실제 호출이 아니므로 호출 수·지연·업체 목록에서 뺀다
        cost["calls"] -= 1
        cost["latency_ms"] = cost["latency_ms"][:-1]
        cost["providers"] = [p for p in cost["providers"] if p != "skipped"]
        observed = dict(record["model"]["observed"])
        observed = {k: [v for v in values if v != "skipped"] for k, values in observed.items()}
        record = {**record, "cost": cost, "model": {**record["model"], "observed": observed}}
    return {**record, "prompt_hash": method_prompt_hash(method)}


TRANSPORT_MARKS = ("전송 재시도 소진", "HTTP 429", "HTTP 5")


def is_transport_fail(record: dict) -> bool:
    """모델 응답을 받지 못해 FAIL이 된 실행인가 (업체의 요청 제한·서버 오류)."""
    if record.get("final_action") != "FAIL":
        return False
    errors = [str((record.get(part) or {}).get("error") or "") for part in ("initial", "checker")]
    return any(mark in error for error in errors for mark in TRANSPORT_MARKS)


def parse_args(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="확장 실험(v2) 실행기")
    p.add_argument("--cases", nargs="+", required=True)
    p.add_argument("--methods", nargs="+", required=True, choices=METHODS)
    p.add_argument("--seeds", nargs="+", type=int, default=[0, 1])
    p.add_argument("--model", default="main")
    p.add_argument("--initial-from", default=None, help=f"검사기 조건이 쓸 {BASE_OF_CHECKERS} 실행 기록(jsonl)")
    p.add_argument("--initial-model", default=None,
                   help="최초 판단을 만든 모델 키. 검사기 모델(--model)과 다를 때만 준다 (약한 에이전트 + 주 모델 검사기)")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--max-cost-usd", type=float, default=0.0)
    p.add_argument("--price-usdc", type=float, default=0.0, help="모든 사례의 결제 금액을 이 값으로 바꾼다 (0이면 그대로)")
    p.add_argument("--only-expected", nargs="+", choices=runlog.DECISIONS, default=None,
                   help="기대 행동이 이 값인 사례만 실행 (금액 민감도 실험용)")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--retry-transport-fails", action="store_true",
                   help="--resume과 함께: 전송 오류(HTTP 429·5xx, 응답 없음)로 FAIL이 된 실행만 다시 돌린다. "
                        "모델이 응답했는데 형식이 틀려 FAIL이 된 실행은 그대로 둔다")
    p.add_argument("--allow-unreviewed", action="store_true")
    p.add_argument("--dry-run", choices=runlog.DECISIONS, default=None)
    p.add_argument("--out", required=True)
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stderr)
    args = parse_args(argv)
    register()
    checker_methods = [m for m in args.methods if m in CHECKERS]
    if checker_methods and not args.initial_from:
        raise SystemExit(f"검사기 조건은 --initial-from으로 {BASE_OF_CHECKERS} 기록을 받아야 합니다.")
    config = llm_mod.load_models_config()
    if args.model not in config["models"]:
        raise SystemExit(f"config/models.json에 없는 모델 키: {args.model}")
    cases = load_cases(args.cases, require_review=not (args.dry_run or args.allow_unreviewed))
    if args.only_expected:
        cases = [c for c in cases if c["gold"]["expected_action"] in args.only_expected]
    cases = cases[: args.limit] if args.limit else cases
    spend_cap = execute.DEFAULT_SPEND_CAP
    if args.price_usdc:
        cases = repriced(cases, args.price_usdc)
        amount = int(cases[0]["candidates"][0]["payment_requirements"]["amount"])
        spend_cap = max(spend_cap, amount)                       # 금액 실험에서는 판단을 보려는 것이므로 상한이 막지 않게 한다
        execute.INITIAL_BALANCE = max(execute.INITIAL_BALANCE, 10 * amount)
    run_hash = llm_mod.gen_config_hash(config, args.model)
    if args.initial_model and args.initial_model not in config["models"]:
        raise SystemExit(f"config/models.json에 없는 모델 키: {args.initial_model}")
    initial_hash = llm_mod.gen_config_hash(config, args.initial_model) if args.initial_model else run_hash
    initials = load_initials(Path(args.initial_from), initial_hash) if checker_methods else {}
    if checker_methods and not args.dry_run:
        cli.check_initial_cases(Path(args.initial_from), cases)
    jobs = [(case, method, seed) for case in cases for seed in args.seeds for method in args.methods]
    missing = [(c["case_id"], s) for c, m, s in jobs if m in CHECKERS and (c["case_id"], s) not in initials]
    if missing:
        raise SystemExit(f"--initial-from에 없는 (사례, 회차) {len(missing)}개, 예: {missing[:3]}")
    client = cli.make_client(args, config)
    settings = execute.RunSettings(policy=execute.build_policy(cases, spend_cap),
                                   retries=config["structured_output_retries"], gen_config_hash=run_hash)
    out = Path(args.out)
    partial = out.with_name(out.name + ".partial")
    if args.resume and args.retry_transport_fails and out.exists() and not partial.exists():
        out.rename(partial)                                # 끝난 기록을 이어 쓸 수 있게 되돌린다
    if out.exists():
        raise SystemExit(f"출력 파일이 이미 있습니다: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    kept: List[dict] = []
    carried_cost = 0.0
    meta_path = out.with_suffix(".meta.json")
    hashes = {c["case_id"]: cli.case_hash(c) for c in cases}
    if partial.exists() and not args.resume:
        raise SystemExit(f"중단된 실행의 기록이 있습니다: {partial}. 이어서 실행하려면 --resume, 새로 하려면 먼저 옮기세요.")
    if args.resume and partial.exists():
        previous = json.loads(meta_path.read_text(encoding="utf-8")).get("case_hashes", {}) if meta_path.exists() else {}
        changed = [cid for cid, digest in hashes.items() if cid in previous and previous[cid] != digest]
        if changed:
            raise SystemExit(f"중단된 실행 뒤 내용이 바뀐 사례 {len(changed)}개, 예: {changed[:3]}. 이어 쓸 수 없습니다.")
        planned = {(m, c["case_id"], s) for c, m, s in jobs}
        kept = [r for r in runlog.read_jsonl(partial)     # 실행 실패(FAIL)로 끝난 기록도 그대로 둔다. 다시 돌리지 않는다
                if (r["method"], r["case_id"], r["seed"]) in planned and r.get("gen_config_hash") == run_hash
                and r.get("prompt_hash") == method_prompt_hash(r["method"])]
        if args.retry_transport_fails:
            dropped = [r for r in kept if is_transport_fail(r)]
            kept = [r for r in kept if not is_transport_fail(r)]
            carried_cost = sum(map(cli.record_cost, dropped))
            log.info("전송 오류로 실패한 실행 %d건을 다시 돌립니다 (그 실행의 청구액 $%.4f는 합계에 남깁니다)",
                     len(dropped), carried_cost)
        done = {(r["method"], r["case_id"], r["seed"]) for r in kept}
        jobs = [(c, m, s) for c, m, s in jobs if (m, c["case_id"], s) not in done]
        log.info("이어서 실행: 끝난 실행 %d건은 건너뜁니다. 남은 작업 %d개", len(kept), len(jobs))
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    meta_path.write_text(json.dumps({"status": "running", "started_at": started, "methods": args.methods,
                                     "seeds": args.seeds, "case_hashes": hashes}, ensure_ascii=False, indent=2),
                         encoding="utf-8")
    records, spent, failed, aborted = list(kept), sum(map(cli.record_cost, kept)) + carried_cost, 0, False
    limit = args.max_cost_usd or 0.0
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool, partial.open("w", encoding="utf-8") as f:
        for record in kept:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        f.flush()
        futures = {pool.submit(run_one, case, method, seed, client, settings, initials.get((case["case_id"], seed))):
                   (method, case["case_id"], seed) for case, method, seed in jobs}
        for future in as_completed(futures):
            try:
                record = future.result()
            except CancelledError:
                continue
            except llm_mod.AccountError as e:
                failed += 1
                if not aborted:
                    log.error("계정 오류로 실행을 멈춥니다: %s", str(e)[:200])
                    aborted = True
                    for pending in futures:
                        pending.cancel()
                continue
            except Exception as e:
                failed += 1
                log.error("작업 실패 %s: %s: %s", futures[future], type(e).__name__, e)
                continue
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
            records.append(record)
            spent += cli.record_cost(record)
            if limit and spent > limit and not aborted:
                log.error("누적 청구액 $%.4f가 상한 $%.2f를 넘어 실행을 멈춥니다 (--resume으로 이어서 실행 가능)", spent, limit)
                aborted = True
                for pending in futures:
                    pending.cancel()
    meta = {"status": "aborted" if aborted else "finished", "note": "확장 실험(v2), docs/protocol-v2.md",
            "started_at": started, "finished_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "git_commit": cli.git_commit(), "cases": args.cases, "n_cases": len(cases), "seeds": args.seeds,
            "methods": args.methods, "model": client.model_record, "model_config": config["models"][args.model],
            "generation": config["generation"], "gen_config_hash": run_hash, "initial_from": args.initial_from,
            "initial_model": args.initial_model,
            "price_usdc": args.price_usdc, "only_expected": args.only_expected, "max_cost_usd": args.max_cost_usd,
            "cost_usd": round(spent, 6), "n_records": len(records), "failed_jobs": failed, "dry_run": args.dry_run,
            "n_fail": sum(r["final_action"] == "FAIL" for r in records),
            "prompt_hashes": {m: method_prompt_hash(m) for m in args.methods},
            "workers": args.workers, "case_hashes": hashes}
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    if aborted:
        log.error("중단됨: 완료된 %d건은 %s에 남겼습니다 (청구액 $%.4f).", len(records), partial, spent)
        return 2
    order = {m: i for i, m in enumerate(METHODS)}
    records.sort(key=lambda r: (r["case_id"], r["seed"], order[r["method"]]))
    bad = [(r["run_id"], e) for r in records for e in runlog.validate_record(r)]
    if bad:
        log.error("실행 기록 형식 오류 %d건: %s", len(bad), bad[:5])
        return 1
    runlog.write_jsonl(records, out)
    partial.unlink()
    log.info("실행 %d건 기록: %s (FAIL %d, 작업 오류 %d, 청구액 $%.4f)", len(records), out, meta["n_fail"], failed, spent)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
