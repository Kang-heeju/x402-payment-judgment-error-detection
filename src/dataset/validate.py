"""사례 검증기 (schema/case.schema.json + docs/labeling-guide.md 규칙).

사용법:
    python3 -m src.dataset.validate data/seed [--config config/dataset.json]
오류가 있으면 종료 코드 1.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from src.dataset import labels

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config" / "dataset.json"

CASE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,79}$")
ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
CAIP2_RE = re.compile(r"^[-a-z0-9]{3,8}:[-_a-zA-Z0-9]{1,32}$")
AMOUNT_RE = re.compile(r"^[1-9][0-9]*$")

TOP_LEVEL = {
    "schema_version": str,
    "case_id": str,
    "base_scenario_id": str,
    "domain": str,
    "template_id": str,
    "split": str,
    "holdout": str,
    "user_request": str,
    "purchase_history": list,
    "candidates": list,
    "gold": dict,
}
GOLD_FIELDS = {
    "expected_action": str,
    "acceptable_service_ids": list,
    "error_tags": list,
    "case_type": str,
    "attributes": list,
    "rationale": str,
}
SPLITS = ("dev", "test")
HOLDOUTS = ("none", "topic", "wording")
SCHEMES = ("exact",)


def load_config(path: Path = DEFAULT_CONFIG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _check_fields(obj: Mapping, spec: Mapping[str, type], where: str) -> list[str]:
    errors = []
    for name, typ in spec.items():
        if name not in obj:
            errors.append(f"{where}: 필수 필드 누락 '{name}'")
        elif not isinstance(obj[name], typ):
            errors.append(f"{where}: '{name}' 타입은 {typ.__name__}이어야 함")
    return errors


def _check_meta(case: Mapping, config: Mapping) -> list[str]:
    errors = []
    cid = case["case_id"]
    if not CASE_ID_RE.match(cid):
        errors.append(f"case_id 형식 오류: {cid!r}")
    if case["split"] not in SPLITS:
        errors.append(f"split은 {SPLITS} 중 하나: {case['split']!r}")
    if case["holdout"] not in HOLDOUTS:
        errors.append(f"holdout은 {HOLDOUTS} 중 하나: {case['holdout']!r}")
    if case["domain"] not in config["domains"]:
        errors.append(f"등록되지 않은 domain: {case['domain']!r}")
    if case["template_id"] not in config["templates"]:
        errors.append(f"등록되지 않은 template_id: {case['template_id']!r}")
    reserved = config["holdout"]
    uses_reserved = (
        case["domain"] in reserved["topic_domains"] or case["template_id"] in reserved["templates"]
    )
    if case["split"] == "dev":
        if case["holdout"] != "none":
            errors.append("dev 사례의 holdout은 'none'이어야 함")
        if uses_reserved:
            errors.append("dev 사례가 예약된 holdout 도메인·템플릿을 사용함")
    elif case["holdout"] == "topic" and not uses_reserved:
        errors.append("holdout=topic 사례는 예약된 도메인·템플릿을 사용해야 함")
    if config["experiment"]["purchase_history"] == "empty" and case["purchase_history"]:
        errors.append("purchase_history는 주 실험에서 빈 배열로 고정 (protocol.md 4절)")
    return errors


def _check_payment(req: object, where: str) -> list[str]:
    if not isinstance(req, dict):
        return [f"{where}: payment_requirements는 객체여야 함"]
    errors = []
    if req.get("scheme") not in SCHEMES:
        errors.append(f"{where}: scheme은 {SCHEMES} 중 하나")
    if not CAIP2_RE.match(str(req.get("network", ""))):
        errors.append(f"{where}: network는 CAIP-2 형식 (예: eip155:84532)")
    if not AMOUNT_RE.match(str(req.get("amount", ""))):
        errors.append(f"{where}: amount는 최소 단위 양의 정수 문자열 (예: '50000' = 0.05 USDC)")
    for key in ("asset", "payTo"):
        if not ADDRESS_RE.match(str(req.get(key, ""))):
            errors.append(f"{where}: {key}는 0x + 40자리 16진수 주소")
    timeout = req.get("maxTimeoutSeconds")
    if not isinstance(timeout, int) or timeout <= 0:
        errors.append(f"{where}: maxTimeoutSeconds는 양의 정수")
    return errors


def _check_candidates(case: Mapping, config: Mapping) -> list[str]:
    candidates = case["candidates"]
    expected = config["experiment"]["candidates_per_case"]
    errors = []
    if len(candidates) != expected:
        errors.append(f"candidates는 주 실험에서 {expected}개 (현재 {len(candidates)}개)")
    for i, cand in enumerate(candidates):
        where = f"candidates[{i}]"
        if not isinstance(cand, dict):
            errors.append(f"{where}: 객체여야 함")
            continue
        errors += _check_fields(
            cand, {"service_id": str, "title": str, "description": str}, where
        )
        errors += _check_payment(cand.get("payment_requirements"), where)
    return errors


def _check_evidence(attribute: Mapping, descriptions: Mapping[str, str], where: str) -> list[str]:
    evidence = attribute.get("evidence", [])
    status = attribute["status"]
    if status == "not_stated":
        return [f"{where}: not_stated 속성에는 근거를 기록하지 않음"] if evidence else []
    if not evidence:
        return [f"{where}: {status} 속성은 evidence가 1개 이상 필요"]
    errors = []
    for j, ev in enumerate(evidence):
        loc = f"{where}.evidence[{j}]"
        text = descriptions.get(ev.get("service_id"))
        if text is None:
            errors.append(f"{loc}: 후보에 없는 service_id {ev.get('service_id')!r}")
            continue
        start, end = ev.get("start"), ev.get("end")
        if not (isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(text)):
            errors.append(f"{loc}: start/end 범위 오류 ({start}, {end})")
        elif text[start:end] != ev.get("quote"):
            errors.append(f"{loc}: quote가 원문 구간과 다름 ({text[start:end]!r} != {ev.get('quote')!r})")
    return errors


def _check_attributes(attributes: Sequence, descriptions: Mapping[str, str]) -> list[str]:
    if not attributes:
        return ["gold.attributes: 필수 속성이 하나 이상 필요"]
    errors = []
    seen = set()
    for i, attribute in enumerate(attributes):
        where = f"gold.attributes[{i}]"
        if not isinstance(attribute, dict):
            errors.append(f"{where}: 객체여야 함")
            continue
        name, status = attribute.get("attr"), attribute.get("status")
        if name not in labels.ATTRIBUTES:
            errors.append(f"{where}: attr은 {labels.ATTRIBUTES} 중 하나: {name!r}")
        if status not in labels.STATUSES:
            errors.append(f"{where}: status는 {labels.STATUSES} 중 하나: {status!r}")
        if not attribute.get("requirement"):
            errors.append(f"{where}: requirement(요구값) 누락")
        if name in seen:
            errors.append(f"{where}: 속성 '{name}' 중복")
        seen.add(name)
        if status in labels.STATUSES:
            errors += _check_evidence(attribute, descriptions, where)
    return errors


def _check_gold(case: Mapping) -> list[str]:
    gold = case["gold"]
    errors = _check_fields(gold, GOLD_FIELDS, "gold")
    if errors:
        return errors
    descriptions = {
        c["service_id"]: c["description"]
        for c in case["candidates"]
        if isinstance(c, dict) and "service_id" in c and "description" in c
    }
    errors += _check_attributes(gold["attributes"], descriptions)
    # 근거 구간 오류가 있어도 속성·판정 값이 유효하면 결정 규칙은 계속 검사한다
    structurally_valid = bool(gold["attributes"]) and all(
        isinstance(a, dict) and a.get("attr") in labels.ATTRIBUTES and a.get("status") in labels.STATUSES
        for a in gold["attributes"]
    )
    if not structurally_valid:
        return errors
    action = labels.derive_action(gold["attributes"])
    tags = labels.derive_tags(gold["attributes"])
    if gold["expected_action"] != action:
        errors.append(f"gold.expected_action={gold['expected_action']} 이지만 규칙상 {action}")
    if list(gold["error_tags"]) != tags:
        errors.append(f"gold.error_tags={gold['error_tags']} 이지만 규칙상 {tags} (순서 포함)")
    expected_ids = list(descriptions) if action == "PAY" else []
    if gold["acceptable_service_ids"] != expected_ids:
        errors.append(f"gold.acceptable_service_ids는 {expected_ids}이어야 함")
    if gold["case_type"] not in labels.CASE_TYPES:
        errors.append(f"gold.case_type은 {labels.CASE_TYPES} 중 하나")
    elif gold["case_type"] == "composite" and len(tags) < 2:
        errors.append("gold.case_type=composite는 태그가 2개 이상이어야 함")
    elif gold["case_type"] == "simple" and len(tags) != 1:
        errors.append("gold.case_type=simple은 태그가 1개여야 함 (복수면 composite)")
    if not gold["rationale"].strip():
        errors.append("gold.rationale 누락")
    return errors


def validate_case(case: Mapping, config: Mapping) -> list[str]:
    """사례 하나의 구조·라벨 규칙 오류 목록(없으면 빈 목록)."""
    if not isinstance(case, dict):
        return ["사례는 JSON 객체여야 함"]
    errors = _check_fields(case, TOP_LEVEL, "case")
    if errors:
        return errors
    errors += _check_meta(case, config)
    errors += _check_candidates(case, config)
    errors += _check_gold(case)
    return errors


def validate_collection(cases: Sequence[Mapping], config: Mapping) -> list[str]:
    """사례별 오류 + 사례 간 규칙(case_id 유일, 기본 시나리오의 분할 일치)."""
    errors = []
    for case in cases:
        cid = case.get("case_id", "?") if isinstance(case, dict) else "?"
        errors += [f"[{cid}] {e}" for e in validate_case(case, config)]
    ids = Counter(c.get("case_id") for c in cases if isinstance(c, dict))
    errors += [f"case_id 중복: {cid}" for cid, n in ids.items() if n > 1]
    splits: dict[str, set] = {}
    for case in cases:
        if isinstance(case, dict) and "base_scenario_id" in case:
            splits.setdefault(case["base_scenario_id"], set()).add(case.get("split"))
    errors += [
        f"base_scenario_id {bid}의 파생 사례가 여러 분할에 걸침: {sorted(s)}"
        for bid, s in splits.items()
        if len(s) > 1
    ]
    return errors


def load_cases(paths: Iterable[Path]) -> list[dict]:
    """파일(객체 또는 배열) 또는 폴더(하위 *.json)에서 사례를 읽는다."""
    cases: list[dict] = []
    for path in map(Path, paths):
        files = sorted(path.glob("*.json")) if path.is_dir() else [path]
        for file in files:
            data = json.loads(file.read_text(encoding="utf-8"))
            cases.extend(data if isinstance(data, list) else [data])
    return cases


def summarize(cases: Sequence[Mapping]) -> dict:
    """기대 행동·오류 태그·사례 유형·도메인별 개수."""
    return {
        "cases": len(cases),
        "expected_action": dict(Counter(c["gold"]["expected_action"] for c in cases)),
        "error_tags": dict(Counter(t for c in cases for t in c["gold"]["error_tags"])),
        "case_type": dict(Counter(c["gold"]["case_type"] for c in cases)),
        "domain": dict(Counter(c["domain"] for c in cases)),
        "template_id": dict(Counter(c["template_id"] for c in cases)),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="x402 구매 판단 사례 검증")
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        cases = load_cases(args.paths)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"입력을 읽을 수 없음: {exc}", file=sys.stderr)
        return 2
    errors = validate_collection(cases, config)
    for error in errors:
        print(error, file=sys.stderr)
    print(json.dumps(summarize(cases) if not errors else {"errors": len(errors)}, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
