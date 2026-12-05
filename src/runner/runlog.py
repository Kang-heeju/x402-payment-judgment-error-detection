"""실행 기록(run log) 형식 (docs/protocol.md 9절).

실행 1건 = 사례 1개 × 방법 1개 × 회차 시드 1개. 실행기(src.runner)가 JSON Lines로 쓰고
채점기(src.eval)가 읽는다. 정답(gold)은 실행 기록에 넣지 않는다 — 채점기가 사례 파일과
case_id로 합친다.

레코드 필드:
    run_id              str   실행 식별자 (예: "B0:seed-cf-001-v-normal:0")
    case_id             str
    base_scenario_id    str   부트스트랩 묶음 단위
    method              str   METHODS 중 하나
    seed                int   회차 시드 (0, 1, 2)
    model               dict  {"id", "provider", "quantization"}
    gen_config_hash     str   생성 설정 해시
    prompt_hash         str   프롬프트 템플릿 해시 (최초 판단 + 검사기)
    initial             dict  최초 판단 {"action": PAY|REJECT|CONFIRM|None, "reason": str, "status": ok|fail, "error": str|None}
    checker             dict|None  검사기 호출 결과. 최초 판단이 PAY가 아니거나 B0이면 None.
                              {"action": PAY|REJECT|CONFIRM|None, "evidence": list, "status": ok|fail, "error": str|None}
    final_action        str   PAY|REJECT|CONFIRM|FAIL (실행 실패로 결제가 안 됐으면 FAIL)
    payment             dict  {"attempted", "approved", "settled", "delivered": bool,
                               "payment_id": str|None, "amount": int (자산 최소 단위),
                               "blocked_by": str|None (공통 안전장치 이름)}
    ledger              dict  {"balance_before": int, "balance_after": int}
    cost                dict  {"calls": int, "input_tokens": int, "output_tokens": int,
                               "latency_ms": list[float] (호출별)}
    retries             int   구조화 출력 재시도 횟수
    duplicate_settlement_attempt  bool  같은 결제 식별자로 두 번째 정산을 시도했는가
    errors              list[str]
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable, Iterator, Mapping

METHODS = ("B0", "B1", "B2", "B3", "P", "P-sep", "P-evid")
# 동결(freeze-v1) 뒤 추가 분석용 조건. 최초 판단을 B0와 공유하지 않고 자기 판단을 그대로 실행한다(src/runner/b0_policy.py).
EXTRA_METHODS = ("B0-pol",
                 # 확장 실험(v2, docs/protocol-v2.md): 정책을 받은 최초 판단(B0-pol) 위에 검사기를 얹은 조건 (src/runner/v2.py)
                 "pol+B2", "pol+P", "pol+P2", "pol+P2-sep", "pol+P2-evid")
FINAL_ACTIONS = ("PAY", "REJECT", "CONFIRM", "FAIL")
DECISIONS = ("PAY", "REJECT", "CONFIRM")
STEP_STATUSES = ("ok", "fail")

REQUIRED_FIELDS = (
    "run_id", "case_id", "base_scenario_id", "method", "seed", "model", "gen_config_hash",
    "prompt_hash", "initial", "checker", "final_action", "payment", "ledger", "cost",
    "retries", "duplicate_settlement_attempt", "errors",
)
PAYMENT_FIELDS = ("attempted", "approved", "settled", "delivered", "payment_id", "amount", "blocked_by")
COST_FIELDS = ("calls", "input_tokens", "output_tokens", "latency_ms")


def _check_step(step: object, where: str) -> list[str]:
    if not isinstance(step, Mapping):
        return [f"{where}: dict가 아님"]
    errors = []
    if step.get("status") not in STEP_STATUSES:
        errors.append(f"{where}.status 값 오류: {step.get('status')!r}")
    if step.get("status") == "ok" and step.get("action") not in DECISIONS:
        errors.append(f"{where}.action 값 오류: {step.get('action')!r}")
    return errors


def validate_record(record: object) -> list[str]:
    """실행 기록 1건의 형식 오류 목록. 빈 목록이면 정상."""
    if not isinstance(record, Mapping):
        return ["레코드가 dict가 아님"]
    missing = [f for f in REQUIRED_FIELDS if f not in record]
    if missing:
        return [f"필드 누락: {missing}"]
    errors = []
    if record["method"] not in METHODS + EXTRA_METHODS:
        errors.append(f"method 값 오류: {record['method']!r}")
    if record["final_action"] not in FINAL_ACTIONS:
        errors.append(f"final_action 값 오류: {record['final_action']!r}")
    errors += _check_step(record["initial"], "initial")
    if record["checker"] is not None:
        errors += _check_step(record["checker"], "checker")
    payment = record["payment"]
    missing_pay = [f for f in PAYMENT_FIELDS if f not in payment]
    if missing_pay:
        errors.append(f"payment 필드 누락: {missing_pay}")
    elif payment["settled"] and not payment["approved"]:
        errors.append("승인 없이 정산됨")
    missing_cost = [f for f in COST_FIELDS if f not in record["cost"]]
    if missing_cost:
        errors.append(f"cost 필드 누락: {missing_cost}")
    return errors


def write_jsonl(records: Iterable[Mapping], path: Path) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            count += 1
    return count


def read_jsonl(path: Path) -> Iterator[dict]:
    with Path(path).open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)
