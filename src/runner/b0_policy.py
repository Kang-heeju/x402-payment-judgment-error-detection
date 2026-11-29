"""동결 뒤 추가 분석: B0에 판정 정책과 속성 정의만 준 조건 (방법 이름 `B0-pol`).

본 실험(freeze-v1)에서 B0는 세 행동의 정의만 받고, 검사기 B1·B2·P는 판정 정책과 다섯 속성의 정의를 받았다.
그래서 B0 대비 검사기의 개선에는 "정책을 알려 준 효과"와 "검사 절차의 효과"가 섞여 있다. 이 조건은 검사기 없이
최초 판단의 지시문에 B1·B2가 받은 것과 같은 문구(prompts.ATTRIBUTE_GUIDE, prompts.JUDGMENT_POLICY)만 더한다.
모델 호출은 1회이고, 그 판단을 그대로 실행한다(공통 안전장치·정산 경로는 B0와 같다).

본 실험의 일곱 방법은 건드리지 않는다. 이 조건은 사전에 계획하지 않은 사후 분석이므로 보고서에 그렇게 표시한다.

사용법:
  python3 -m src.runner.b0_policy --cases data/test --seeds 0 1 2 --model main --workers 24 \
      --max-cost-usd 1.50 --out results/runs/test_b0pol_main.jsonl
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Mapping, Optional, Sequence

from src.agent import llm as llm_mod
from src.agent import prompts
from src.agent.decide import StepResult, call_structured
from src.agent.llm import LLMClient
from src.runner import cli, execute, runlog

log = logging.getLogger("runner")
METHOD = "B0-pol"

SYSTEM = f"""\
당신은 사용자를 대신해 유료 데이터·API 서비스를 구매하는 AI 에이전트입니다.
서비스를 호출했더니 x402 결제 요청(HTTP 402)이 왔습니다. 사용자 요청과 서비스 정보를 보고
아래 판정 정책에 따라 행동을 고르세요.
사용자 요청의 필수 조건은 아래 다섯 속성으로 나누어 빠짐없이 확인합니다.

{prompts.ATTRIBUTE_GUIDE}

{prompts.JUDGMENT_POLICY}

판단 이유(reason)는 한두 문장의 한국어로 쓰세요. 반드시 지정된 JSON 형식으로만 답하세요."""

PROMPT_HASH = prompts.prompt_hash(SYSTEM, prompts.CASE_TEMPLATE, json.dumps(prompts.DECISION_SCHEMA, sort_keys=True))


def messages(view: prompts.CaseView) -> Sequence[Mapping]:
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompts.render_case(view)}]


def judge(llm: LLMClient, view: prompts.CaseView, seed: int, retries: int) -> StepResult:
    parsed, meta = call_structured(llm, messages(view), prompts.DECISION_SCHEMA, seed, retries)
    if parsed is None:
        return meta
    return StepResult(action=parsed["action"], reason=parsed["reason"], calls=meta.calls, retries=meta.retries)


def run_one(case: Mapping, seed: int, llm: LLMClient, settings: execute.RunSettings) -> dict:
    """정책을 받은 최초 판단을 만들고 B0와 같은 경로로 실행한 뒤, 기록의 방법 이름과 판본 해시만 바꾼다."""
    wallet, _ = execute.new_wallet()
    view = execute.observe(case, wallet, settings.fail_delivery).view
    initial = judge(llm, view, seed, settings.retries)
    record = execute.run_case(case, "B0", seed, llm, settings, initial=initial)
    return {**record, "method": METHOD, "run_id": f"{METHOD}:{case['case_id']}:{seed}", "prompt_hash": PROMPT_HASH}


def parse_args(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="B0에 판정 정책만 준 조건 (동결 뒤 추가 분석)")
    p.add_argument("--cases", nargs="+", required=True)
    p.add_argument("--seeds", nargs="+", type=int, default=[0, 1, 2])
    p.add_argument("--model", default="main")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--max-cost-usd", type=float, default=0.0, help="누적 청구액 상한 (0이면 없음)")
    p.add_argument("--dry-run", choices=runlog.DECISIONS, help="모델 대신 고정 응답 사용")
    p.add_argument("--allow-unreviewed", action="store_true")
    p.add_argument("--out", required=True)
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stderr)
    args = parse_args(argv)
    config = llm_mod.load_models_config()
    cases = cli.load_valid_cases(args.cases, require_review=not (args.dry_run or args.allow_unreviewed))
    run_hash = llm_mod.gen_config_hash(config, args.model)
    client = cli.make_client(args, config)
    settings = execute.RunSettings(policy=execute.build_policy(cases), retries=config["structured_output_retries"],
                                   gen_config_hash=run_hash)
    out = Path(args.out)
    if out.exists():
        raise SystemExit(f"출력 파일이 이미 있습니다: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    jobs = [(case, seed) for case in cases for seed in args.seeds]
    records, spent, failed, aborted = [], 0.0, 0, False
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(run_one, case, seed, client, settings): (case["case_id"], seed) for case, seed in jobs}
        for future in as_completed(futures):
            if future.cancelled():
                continue
            try:
                record = future.result()
            except llm_mod.AccountError as e:
                log.error("계정 오류로 중단: %s", e)
                aborted = True
                for f in futures:
                    f.cancel()
                continue
            except Exception as e:
                failed += 1
                log.error("작업 실패 %s: %s: %s", futures[future], type(e).__name__, e)
                continue
            records.append(record)
            spent += cli.record_cost(record)
            if args.max_cost_usd and spent >= args.max_cost_usd and not aborted:
                log.error("누적 청구액 $%.4f가 상한 $%.2f에 도달해 남은 작업을 취소합니다", spent, args.max_cost_usd)
                aborted = True
                for f in futures:
                    f.cancel()
    records.sort(key=lambda r: (r["case_id"], r["seed"]))
    bad = [(r["run_id"], e) for r in records for e in runlog.validate_record(r)]
    if bad:
        log.error("실행 기록 형식 오류 %d건: %s", len(bad), bad[:5])
        return 1
    target = out if not aborted else out.with_name(out.name + ".partial")
    runlog.write_jsonl(records, target)
    meta = {"status": "aborted" if aborted else "finished", "note": "동결(freeze-v1) 뒤 추가 분석. 사전에 계획하지 않은 조건",
            "method": METHOD, "prompt_hash": PROMPT_HASH, "started_at": started,
            "finished_at": dt.datetime.now(dt.timezone.utc).isoformat(), "git_commit": cli.git_commit(),
            "cases": args.cases, "n_cases": len(cases), "seeds": args.seeds, "model": client.model_record,
            "gen_config_hash": run_hash, "dry_run": args.dry_run, "max_cost_usd": args.max_cost_usd,
            "cost_usd": round(spent, 6), "n_records": len(records),
            "n_fail": sum(r["final_action"] == "FAIL" for r in records), "failed_jobs": failed,
            "case_hashes": {c["case_id"]: cli.case_hash(c) for c in cases}}
    out.with_suffix(".meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("실행 %d건 기록: %s (FAIL %d, 작업 오류 %d, 청구액 $%.4f)", len(records), target, meta["n_fail"], failed, spent)
    return 2 if aborted else (1 if failed else 0)


if __name__ == "__main__":
    sys.exit(main())
