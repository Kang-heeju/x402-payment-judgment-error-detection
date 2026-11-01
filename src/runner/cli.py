"""실행기 CLI.

사용법:
    # W3: B0만 (최초 판단을 새로 만든다)
    python3 -m src.runner.cli --cases data/dev --methods B0 --seeds 0 1 2 --model dev --out results/runs/w3_b0_dev.jsonl
    # W4~: 검사기 방법은 같은 B0 기록의 최초 판단을 재사용한다 (protocol.md 6.1)
    python3 -m src.runner.cli --cases data/dev --methods B1 P --initial-from results/runs/w3_b0_dev.jsonl --out ...
    # 모델 호출 없이 경로 점검
    python3 -m src.runner.cli --cases data/seed --dry-run PAY --out /tmp/dry.jsonl

실행 전 조건 (protocol.md 2절): `data` 전체가 검증기를 통과하고, 실행할 사례가 모두 `REVIEW.md`에서
`통과` 또는 `수정`으로 검수되어 있어야 한다(드라이런·`--allow-unreviewed`는 예외).
최초 판단 호출 비용은 B0 기록에만 센다. 실행 기록은 완료되는 대로 `<out>.partial`에 쓰고, 모두 끝나면
정렬해 `<out>`으로 옮긴다. 옆에 `<out>.meta.json`(모델·설정·프롬프트 해시·커밋·시간)을 남긴다.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import re
import subprocess
import sys
from concurrent.futures import CancelledError, ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from src.agent import decide, llm as llm_mod, prompts
from src.agent.decide import StepResult
from src.agent.llm import LLMClient, LLMResponse
from src.dataset import validate
from src.runner import execute, runlog

log = logging.getLogger("runner")
ROOT = Path(__file__).resolve().parents[2]
REVIEW_ROW = re.compile(r"^\|\s*`([^`]+)`\s*\|(.*)$")
PASSED = ("통과", "수정")


class DryRunLLM(LLMClient):
    """모델 없이 파이프라인을 점검할 때 쓴다. 항상 같은 행동을 답한다."""

    def __init__(self, action: str):
        self._text = json.dumps({"action": action, "reason": "드라이런"}, ensure_ascii=False)
        self.model_record = {"id": f"dry-run-{action}", "hf_id": "none", "provider": "none", "quantization": "none"}

    def complete(self, messages, schema, seed) -> LLMResponse:
        return LLMResponse(self._text, 0, 0, 0.0, "none", self.model_record["id"])


def reviewed_case_ids(paths: Sequence[Path]) -> set:
    """REVIEW.md 기록표에서 결과가 `통과`·`수정`인 case_id."""
    ids = set()
    for path in paths:
        files = path.rglob("REVIEW.md") if path.is_dir() else path.parent.glob("REVIEW.md")
        for review in files:
            for line in review.read_text(encoding="utf-8").splitlines():
                m = REVIEW_ROW.match(line)
                cells = [c.strip() for c in m.group(2).split("|")] if m else []
                if m and any(c in PASSED for c in cells):
                    ids.add(m.group(1))
    return ids


def load_valid_cases(paths: Sequence[str], require_review: bool = True, data_root: Path = ROOT / "data") -> List[dict]:
    config = validate.load_config()
    everything = validate.load_cases([data_root])
    errors = validate.validate_collection(everything, config)
    cases = validate.load_cases([Path(p) for p in paths])
    errors += validate.validate_collection(cases, config) if cases else ["사례가 0개입니다."]
    if errors:
        raise SystemExit("사례 검증 실패 — 실행하지 않습니다:\n" + "\n".join(errors[:20]))
    if require_review:
        reviewed = reviewed_case_ids([Path(p) for p in paths])
        missing = [c["case_id"] for c in cases if c["case_id"] not in reviewed]
        if missing:
            raise SystemExit(f"사람 검수가 끝나지 않은 사례 {len(missing)}개 — 실행하지 않습니다 "
                             f"(REVIEW.md 확인, 예: {missing[:5]})")
    return cases


def load_initials(path: Path) -> Dict[Tuple[str, int], StepResult]:
    """B0 실행 기록에서 (case_id, seed)별 최초 판단을 읽는다."""
    initials = {}
    for record in runlog.read_jsonl(path):
        if record.get("method") == "B0":
            initials[(record["case_id"], record["seed"])] = StepResult.from_record(record["initial"])
    return initials


def run_pair(case: Mapping, seed: int, methods: Sequence[str], client: LLMClient,
             settings: execute.RunSettings, initial: Optional[StepResult] = None) -> List[dict]:
    """한 (사례, 회차)의 최초 판단을 한 번 만들고(또는 받은 것을 쓰고) 모든 방법을 실행한다."""
    if initial is None:
        wallet, _ = execute.new_wallet()
        obs = execute.observe(case, wallet, settings.fail_delivery)
        initial = decide.initial_judgment(client, obs.view, seed, settings.retries)
    return [execute.run_case(case, method, seed, client, settings, initial=initial) for method in methods]


def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                              cwd=ROOT, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def make_client(args: argparse.Namespace, config: Mapping) -> LLMClient:
    if args.dry_run:
        return DryRunLLM(args.dry_run)
    api_key = llm_mod.load_api_key()
    check_credits(api_key, args.workers, config["models"][args.model], config["generation"])
    return llm_mod.OpenRouterClient(args.model, api_key, config)


def check_credits(api_key: str, workers: int, model: Mapping, generation: Mapping,
                  remaining: Callable[[str], float] = llm_mod.remaining_credits) -> float:
    """실행 전 크레딧 확인. OpenRouter는 동시 요청마다 max_tokens 기준 비용을 미리 잡아 둔다."""
    left = remaining(api_key)
    reserve = workers * generation["max_tokens"] * model["price_usd_per_mtok"]["output"] / 1e6
    if left <= 0:
        raise SystemExit(f"OpenRouter 크레딧이 없습니다(남은 금액 ${left:.4f}). 충전 후 다시 실행하세요.")
    if left < reserve:
        log.warning("남은 크레딧 $%.2f < 동시 %d건 예약액 $%.2f — 402가 날 수 있으니 --workers를 줄이세요",
                    left, workers, reserve)
    return left


def parse_args(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="x402 구매 판단 실험 실행기")
    p.add_argument("--cases", nargs="+", required=True)
    p.add_argument("--methods", nargs="+", default=["B0"], choices=runlog.METHODS)
    p.add_argument("--seeds", nargs="+", type=int, default=[0, 1, 2])
    p.add_argument("--model", default="dev", choices=["main", "dev"])
    p.add_argument("--out", required=True)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--limit", type=int, default=0, help="앞에서부터 사례 N개만 (0이면 전부)")
    p.add_argument("--initial-from", default=None, help="최초 판단을 재사용할 B0 실행 기록(jsonl)")
    p.add_argument("--allow-unreviewed", action="store_true", help="사람 검수 전 사례로 실행 (개발 점검용)")
    p.add_argument("--dry-run", choices=prompts.ACTIONS, default=None)
    return p.parse_args(argv)


def check_method_plan(methods: Sequence[str], initial_from: Optional[str]) -> None:
    for method in methods:
        decide.get_checker(method)                      # 미구현 방법이면 KeyError로 중단
    if "B0" in methods and initial_from:
        raise SystemExit("B0은 최초 판단을 새로 만든다 — --initial-from과 함께 쓸 수 없습니다.")
    if "B0" not in methods and not initial_from:
        raise SystemExit("검사기 방법은 B0과 같은 최초 판단을 써야 합니다 — B0을 함께 돌리거나 --initial-from을 주세요.")


def execute_jobs(jobs, args, client, settings, initials, partial: Path) -> Tuple[List[dict], int, bool]:
    """완료되는 대로 partial 파일에 쓴다. 한 작업의 예외는 기록하고 나머지는 계속한다.
    계정 오류(크레딧 부족 등)가 나면 남은 작업을 취소한다 — 그 결과를 FAIL로 남기지 않는다."""
    records, failed, aborted = [], 0, False
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool, partial.open("w", encoding="utf-8") as f:
        futures = {pool.submit(run_pair, case, seed, args.methods, client, settings,
                               initials.get((case["case_id"], seed)) if initials is not None else None):
                   (case["case_id"], seed) for case, seed in jobs}
        for future in as_completed(futures):
            try:
                group = future.result()
            except llm_mod.AccountError as e:
                failed += 1
                if not aborted:
                    log.error("계정 오류로 실행을 멈춥니다: %s", str(e)[:200])
                    aborted = True
                    for pending in futures:
                        pending.cancel()
                continue
            except CancelledError:
                continue
            except Exception as e:  # 한 사례의 예상 밖 오류가 전체 실행을 버리지 않게 한다
                failed += 1
                log.error("작업 실패 %s: %s: %s", futures[future], type(e).__name__, e)
                continue
            for record in group:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
            records.extend(group)
    return records, failed, aborted


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stderr)
    args = parse_args(argv)
    check_method_plan(args.methods, args.initial_from)
    config = llm_mod.load_models_config()
    cases = load_valid_cases(args.cases, require_review=not (args.dry_run or args.allow_unreviewed))
    cases = cases[: args.limit] if args.limit else cases
    initials = load_initials(Path(args.initial_from)) if args.initial_from else None
    jobs = [(case, seed) for case in cases for seed in args.seeds]
    if initials is not None:
        missing = [(c["case_id"], s) for c, s in jobs if (c["case_id"], s) not in initials]
        if missing:
            raise SystemExit(f"--initial-from에 없는 (사례, 회차) {len(missing)}개, 예: {missing[:3]}")
    client = make_client(args, config)
    settings = execute.RunSettings(policy=execute.build_policy(cases),
                                   retries=config["structured_output_retries"],
                                   gen_config_hash=llm_mod.gen_config_hash(config, args.model))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = out.with_name(out.name + ".partial")
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    records, failed_jobs, aborted = execute_jobs(jobs, args, client, settings, initials, partial)
    if aborted:
        log.error("중단됨: 완료된 %d건은 %s에 남겼습니다. 계정 문제를 해결한 뒤 다시 실행하세요.", len(records), partial)
        return 2
    records.sort(key=lambda r: (r["case_id"], r["seed"], runlog.METHODS.index(r["method"])))
    bad = [(r["run_id"], e) for r in records for e in runlog.validate_record(r)]
    if bad:
        log.error("실행 기록 형식 오류 %d건: %s", len(bad), bad[:5])
        return 1
    runlog.write_jsonl(records, out)
    partial.unlink()
    meta = {"started_at": started, "finished_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "git_commit": git_commit(), "cases": args.cases, "n_cases": len(cases), "seeds": args.seeds,
            "methods": args.methods, "model": client.model_record, "dry_run": args.dry_run,
            "model_config": config["models"][args.model], "generation": config["generation"],
            "structured_output_retries": config["structured_output_retries"],
            "gen_config_hash": settings.gen_config_hash, "initial_from": args.initial_from,
            "allow_unreviewed": bool(args.dry_run or args.allow_unreviewed),
            "prompt_hashes": {m: decide.method_prompt_hash(m) for m in args.methods},
            "n_records": len(records), "n_fail": sum(r["final_action"] == "FAIL" for r in records),
            "failed_jobs": failed_jobs}
    out.with_suffix(".meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("실행 %d건 기록: %s (FAIL %d, 작업 오류 %d)", len(records), out, meta["n_fail"], failed_jobs)
    return 1 if failed_jobs else 0


if __name__ == "__main__":
    sys.exit(main())
