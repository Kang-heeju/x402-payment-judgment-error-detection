"""사례 검증기.

1단계: schema/case.schema.json 구조 검사 (src/dataset/schema_check.py)
2단계: 구조가 맞는 사례에만 의미 규칙 검사 — 근거 구간, 기록된 속성 판정과 기대 행동·태그의
       논리 일관성(labeling-guide.md 5절), 사례 유형, holdout·분할 규칙, 주 실험 설정.
속성 판정 자체가 옳은지(사람의 해석)는 검사하지 않는다 — 독립 재라벨링으로 점검한다.

사용법:
    python3 -m src.dataset.validate data            # 폴더는 하위 *.json을 재귀로 읽음 (dev·test 함께)
    python3 -m src.dataset.validate data/seed --config config/dataset.json
오류가 있거나 사례가 0개이면 종료 코드 1.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from src.dataset import labels, schema_check

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "config" / "dataset.json"
SCHEMA_PATH = ROOT / "schema" / "case.schema.json"


@lru_cache(maxsize=1)
def load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def load_config(path: Path = DEFAULT_CONFIG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _check_meta(case: Mapping, config: Mapping) -> list[str]:
    errors = []
    if case["domain"] not in config["domains"]:
        errors.append(f"등록되지 않은 domain: {case['domain']!r}")
    if case["template_id"] not in config["templates"]:
        errors.append(f"등록되지 않은 template_id: {case['template_id']!r}")
    reserved = config["holdout"]
    uses_reserved = case["domain"] in reserved["topic_domains"] or case["template_id"] in reserved["templates"]
    if case["split"] == "dev":
        if case["holdout"] != "none":
            errors.append("dev 사례의 holdout은 'none'이어야 함")
        if uses_reserved:
            errors.append("dev 사례가 예약된 holdout 도메인·템플릿을 사용함")
    elif uses_reserved and case["holdout"] != "topic":
        errors.append("예약된 도메인·템플릿을 쓰는 test 사례의 holdout은 'topic'이어야 함")
    elif case["holdout"] == "topic" and not uses_reserved:
        errors.append("holdout=topic 사례는 예약된 도메인·템플릿을 사용해야 함")
    if config["experiment"]["purchase_history"] == "empty" and case["purchase_history"]:
        errors.append("purchase_history는 주 실험에서 빈 배열로 고정 (protocol.md 4절)")
    expected = config["experiment"]["candidates_per_case"]
    if len(case["candidates"]) != expected:
        errors.append(f"candidates는 주 실험에서 {expected}개 (현재 {len(case['candidates'])}개)")
    return errors


def _check_evidence(attribute: Mapping, descriptions: Mapping[str, str], where: str) -> list[str]:
    evidence, status = attribute["evidence"], attribute["status"]
    if status == "not_stated":
        return [f"{where}: not_stated 속성에는 근거를 기록하지 않음"] if evidence else []
    if not evidence:
        return [f"{where}: {status} 속성은 evidence가 1개 이상 필요"]
    errors = []
    for j, ev in enumerate(evidence):
        loc = f"{where}.evidence[{j}]"
        text = descriptions.get(ev["service_id"])
        if text is None:
            errors.append(f"{loc}: 후보에 없는 service_id {ev['service_id']!r}")
        elif not (ev["start"] < ev["end"] <= len(text)):
            errors.append(f"{loc}: start/end 범위 오류 ({ev['start']}, {ev['end']})")
        elif text[ev["start"]:ev["end"]] != ev["quote"]:
            errors.append(f"{loc}: quote가 원문 구간과 다름 ({text[ev['start']:ev['end']]!r} != {ev['quote']!r})")
    return errors


def _check_gold(case: Mapping) -> list[str]:
    gold = case["gold"]
    descriptions = {c["service_id"]: c["description"] for c in case["candidates"]}
    errors = []
    counts = Counter(a["attr"] for a in gold["attributes"])
    errors += [f"gold.attributes: 속성 '{name}' 중복" for name, n in counts.items() if n > 1]
    for i, attribute in enumerate(gold["attributes"]):
        errors += _check_evidence(attribute, descriptions, f"gold.attributes[{i}]")
    if errors and any("중복" in e for e in errors):
        return errors
    # 근거 구간 오류가 있어도 속성·판정 값이 스키마를 통과했으므로 결정 규칙은 계속 검사한다
    action = labels.derive_action(gold["attributes"])
    tags = labels.derive_tags(gold["attributes"])
    if gold["expected_action"] != action:
        errors.append(f"gold.expected_action={gold['expected_action']} 이지만 규칙상 {action}")
    if list(gold["error_tags"]) != tags:
        errors.append(f"gold.error_tags={gold['error_tags']} 이지만 규칙상 {tags} (순서 포함)")
    expected_ids = list(descriptions) if action == "PAY" else []
    if gold["acceptable_service_ids"] != expected_ids:
        errors.append(f"gold.acceptable_service_ids는 {expected_ids}이어야 함")
    if len(tags) >= 2 and gold["case_type"] != "composite":
        errors.append("gold.case_type: 태그가 2개 이상이면 composite이어야 함")
    if len(tags) == 1 and gold["case_type"] == "composite":
        errors.append("gold.case_type: composite는 태그가 2개 이상이어야 함")
    if not gold["rationale"].strip():
        errors.append("gold.rationale 누락")
    return errors


def validate_case(case: object, config: Mapping) -> list[str]:
    """사례 하나의 오류 목록(없으면 빈 목록). 구조 오류가 있으면 의미 규칙은 검사하지 않는다."""
    structural = schema_check.check(case, load_schema())
    if structural:
        return [f"스키마 {e}" for e in structural]
    return _check_meta(case, config) + _check_gold(case)


def validate_collection(cases: Sequence[object], config: Mapping) -> list[str]:
    """사례별 오류 + 사례 간 규칙(0개 금지, case_id 유일, 기본 시나리오의 분할 일치)."""
    if not cases:
        return ["사례가 0개임 (경로·파일 형식을 확인)"]
    errors = []
    for case in cases:
        cid = case.get("case_id", "?") if isinstance(case, dict) else "?"
        cid = cid if isinstance(cid, str) else "?"
        errors += [f"[{cid}] {e}" for e in validate_case(case, config)]
    # 사례 간 규칙은 구조 검사를 통과한 사례에만 적용한다 (구조 오류는 위에서 이미 보고됨)
    valid = [c for c in cases if not schema_check.check(c, load_schema())]
    ids = Counter(c["case_id"] for c in valid)
    errors += [f"case_id 중복: {cid}" for cid, n in ids.items() if n > 1]
    splits: dict[str, set] = {}
    for case in valid:
        splits.setdefault(case["base_scenario_id"], set()).add(case["split"])
    errors += [f"base_scenario_id {bid}의 파생 사례가 여러 분할에 걸침: {sorted(s)}"
               for bid, s in splits.items() if len(s) > 1]
    return errors


def load_cases(paths: Iterable[Path]) -> list:
    """파일(객체 또는 배열) 또는 폴더(하위 *.json 재귀)에서 사례를 읽는다."""
    cases: list = []
    for path in map(Path, paths):
        files = sorted(path.rglob("*.json")) if path.is_dir() else [path]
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
        "split": dict(Counter(c["split"] for c in cases)),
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
