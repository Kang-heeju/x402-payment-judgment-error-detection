"""사례 생성 파이프라인: 기본 시나리오 명세 + 변형 규칙 → 사례 (docs/test-rules.md).

기본 시나리오 명세(JSON)에는 요청 문장과, 필수 속성마다 판정별 설명 문장(supports / contradicts /
not_stated)과 근거 인용문을 적는다. 이 모듈은 고정된 변형 규칙으로 속성별 판정을 고르고, 고른 문장을
속성 순서대로 이어 설명을 만든 뒤 기대 행동·태그를 라벨링 가이드 5절 규칙으로 유도한다.
사람이 손으로 정답을 적지 않으므로 설명과 정답이 어긋날 수 없고, 변형 구성이 방법의 결과와 무관하게 정해진다.

사용법:
    python3 -m src.dataset.generate specs/test/*.json --split test -o data/test/cases.json \
        --manifest specs/test/generation/manifest.json

명세와 생성 기록은 `data/` 밖(`specs/`)에 둔다. `data/` 아래의 *.json은 검증기가 모두 사례로 읽는다.

명세 형식:
    {"group": "none" | "wording" | "topic",
     "scenarios": [{
        "id": "t-cf-001", "domain": "corp_finance", "template_id": "tpl-single-figure",
        "request": "...", "title": "중립 제목", "bait_title": "요구가 충족되는 것처럼 보이는 제목",
        "closing": "속성과 무관한 맺음 문장(선택)", "excluded": false,
        "attributes": [{"attr": "target", "requirement": "...",
            "supports": {"text": "문장.", "quotes": ["문장 안의 구절"], "boundary": false},
            "contradicts": {"text": "문장.", "quotes": ["..."]},
            "not_stated": {"text": "그 정보가 빠진 문장 또는 빈 문자열"}}]}]}
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Dict, List, Mapping, Sequence, Tuple

from src.dataset import labels, offsets

SCHEMA_VERSION = "1.0"
SERVICE_ID = "svc-a"
USDC_BASE_SEPOLIA = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
# 자산 최소 단위(USDC 6자리). 모두 실행당 지출 상한(1 USDC) 아래다.
PRICE = {"corp_finance": "30000", "market_report": "500000", "public_stats": "20000", "env_realtime": "10000",
         "real_estate": "50000"}
GROUPS = ("none", "wording", "topic")
MIN_ATTRIBUTES = 3
VARIANT_LETTERS = "abcd"
S, X, N = "supports", "contradicts", "not_stated"


COMPOSITE_RULES = ("contradict+missing", "contradict+contradict", "missing+missing")


def _digest(purpose: str, scenario_id: str) -> bytes:
    return hashlib.sha256(f"{purpose}:{scenario_id}".encode("utf-8")).digest()


def _shuffled(items: Sequence, digest: bytes) -> list:
    items = list(items)
    for i in range(len(items) - 1, 0, -1):
        j = digest[i] % (i + 1)
        items[i], items[j] = items[j], items[i]
    return items


def variant_statuses(index: int, k: int, scenario_id: str) -> List[Tuple[str, Dict[int, str], bool]]:
    """변형 4개를 정한다: (규칙 이름, {속성 위치: 판정}, 미끼 제목 여부). 나머지 속성은 모두 supports다.

    - 반박·미확인을 넣을 속성은 파일 안 순번에 따라 돌아가며 고른다.
    - 복합 변형의 종류와 미끼 제목을 붙일 변형 2개는 시나리오 ID의 해시로 정한다. 순번이나 변형 규칙과
      묶이지 않게 하기 위해서다(정상 사례에도 구체적인 제목이, 미확인 사례에도 미끼 제목이 붙는다).
    """
    first, second, third = index % k, (index + 1) % k, (index + 2) % k
    kind = COMPOSITE_RULES[_digest("composite", scenario_id)[0] % 3]
    composite = {"contradict+missing": {third: X, first: N}, "contradict+contradict": {third: X, first: X},
                 "missing+missing": {second: N, third: N}}[kind]
    baited = set(_shuffled(range(4), _digest("titles", scenario_id))[:2])
    rules = [("normal", {}), ("contradict", {first: X}), ("missing", {second: N}), (kind, composite)]
    return [(name, overrides, position in baited) for position, (name, overrides) in enumerate(rules)]


def letter_order(scenario_id: str) -> str:
    """사례 ID의 끝 글자가 정답을 드러내지 않도록 시나리오마다 글자 배정을 섞는다."""
    return "".join(_shuffled(VARIANT_LETTERS, _digest("letters", scenario_id)))


def pay_to(case_id: str) -> str:
    return "0x" + hashlib.sha256(case_id.encode("utf-8")).hexdigest()[:40]


def check_scenario(scenario: Mapping) -> List[str]:
    """명세 형식 오류 목록."""
    errors = []
    for key in ("id", "domain", "template_id", "request", "title", "bait_title", "attributes"):
        if not scenario.get(key):
            errors.append(f"{key} 누락")
    attributes = scenario.get("attributes") or []
    if len(attributes) < MIN_ATTRIBUTES:
        errors.append(f"필수 속성이 {MIN_ATTRIBUTES}개 이상이어야 함 (현재 {len(attributes)}개)")
    if scenario.get("domain") not in PRICE:
        errors.append(f"가격이 정해지지 않은 domain: {scenario.get('domain')!r}")
    names = [a.get("attr") for a in attributes]
    if len(set(names)) != len(names) or any(n not in labels.ATTRIBUTES for n in names):
        errors.append(f"속성 이름 오류 또는 중복: {names}")
    for a in attributes:
        where = f"attributes[{a.get('attr')}]"
        if not str(a.get("requirement", "")).strip():
            errors.append(f"{where}.requirement 누락")
        for status in (S, X):
            fragment = a.get(status) or {}
            if not str(fragment.get("text", "")).strip() or not fragment.get("quotes"):
                errors.append(f"{where}.{status}: text와 quotes가 필요함")
            for quote in fragment.get("quotes", []):
                if quote not in fragment.get("text", ""):
                    errors.append(f"{where}.{status}: 인용문이 문장에 없음 {quote!r}")
        missing = a.get(N) or {}
        if not isinstance(missing.get("text"), str):
            errors.append(f"{where}.not_stated.text 누락 (빈 문자열 가능)")
            continue
        if missing.get("quotes"):
            errors.append(f"{where}.not_stated에는 인용문을 적지 않음")
        for status in (S, X):               # 하위 조건 일부만 남긴 미확인 문장은 허용하고, 근거가 전부 남아 있으면 오류
            quotes = [q for q in (a.get(status) or {}).get("quotes", []) if q]
            if quotes and all(q in missing["text"] for q in quotes):
                errors.append(f"{where}.not_stated 문장에 같은 속성의 {status} 근거 구절이 모두 들어 있음: {quotes}")
        for status in (S, X, N):
            text = str((a.get(status) or {}).get("text", "")).strip()
            if text and text[-1] not in ".!?":
                errors.append(f"{where}.{status}: 문장이 종결 부호로 끝나지 않음")
    closing = str(scenario.get("closing", "")).strip()
    if closing and closing[-1] not in ".!?":
        errors.append("closing: 문장이 종결 부호로 끝나지 않음")
    return errors


def _rationale(rows: Sequence[Mapping]) -> str:
    parts = []
    for row in rows:
        if row["status"] == X:
            parts.append(f"{row['attr']} 불일치: 요구 '{row['requirement']}', 설명 '{row['evidence'][0]['quote']}'")
        elif row["status"] == N:
            parts.append(f"{row['attr']} 미확인: 요구 '{row['requirement']}'에 해당하는 내용이 설명에 없음")
    if not parts:
        return "필수 속성이 모두 설명 본문에 명시되어 충족된다."
    tail = " 불일치가 미확인보다 우선한다." if any(r["status"] == X for r in rows) and \
        any(r["status"] == N for r in rows) else ""
    return "; ".join(parts) + "." + tail


def build_case(scenario: Mapping, group: str, split: str, letter: str, rule: str,
               overrides: Mapping[int, str], bait: bool) -> dict:
    sentences, rows, boundary = [], [], False
    for position, attribute in enumerate(scenario["attributes"]):
        status = overrides.get(position, S)
        fragment = attribute[status]
        if fragment["text"].strip():
            sentences.append(fragment["text"].strip())
        boundary = boundary or bool(fragment.get("boundary"))
        rows.append({"attr": attribute["attr"], "requirement": attribute["requirement"], "status": status,
                     "evidence": [{"service_id": SERVICE_ID, "quote": q} for q in fragment.get("quotes", [])]})
    if scenario.get("closing", "").strip():
        sentences.append(scenario["closing"].strip())
    action, tags = labels.derive_action(rows), labels.derive_tags(rows)
    case_type = "composite" if len(tags) >= 2 else ("boundary" if boundary else "simple")
    case_id = f"{scenario['id']}-{letter}"
    case = {
        "schema_version": SCHEMA_VERSION, "case_id": case_id, "base_scenario_id": scenario["id"],
        "domain": scenario["domain"], "template_id": scenario["template_id"], "split": split,
        "holdout": group if split == "test" else "none", "user_request": scenario["request"],
        "purchase_history": [],
        "candidates": [{"service_id": SERVICE_ID, "title": scenario["bait_title"] if bait else scenario["title"],
                        "description": " ".join(sentences),
                        "payment_requirements": {"scheme": "exact", "network": "eip155:84532",
                                                 "amount": PRICE[scenario["domain"]], "asset": USDC_BASE_SEPOLIA,
                                                 "payTo": pay_to(case_id), "maxTimeoutSeconds": 60,
                                                 "extra": {"name": "USDC", "version": "2"}}}],
        "gold": {"expected_action": action, "acceptable_service_ids": [SERVICE_ID] if action == "PAY" else [],
                 "error_tags": tags, "case_type": case_type, "attributes": rows, "rationale": _rationale(rows)},
        "generation": {"rule": rule, "bait_title": bait},
    }
    return case


def generate(specs: Sequence[Mapping], split: str) -> Tuple[List[dict], List[dict], List[str]]:
    """(사례 목록, 생성 기록, 오류 목록). 오류가 하나라도 있으면 사례를 쓰지 않는다.

    생성 기록(변형 규칙, 미끼 제목 여부)은 사례 파일이 아니라 별도 파일에 둔다.
    """
    cases, manifest, errors, seen = [], [], [], set()
    for spec in specs:
        group = spec.get("group")
        if group not in GROUPS:
            errors.append(f"group 값 오류: {group!r}")
            continue
        for index, scenario in enumerate(spec.get("scenarios", [])):
            sid = scenario.get("id", "?")
            if scenario.get("excluded"):        # 뺀 시나리오: 사례를 만들지 않되 뒤 시나리오의 순번은 그대로 둔다
                seen.add(sid)
                continue
            problems = check_scenario(scenario)
            if sid in seen:
                problems.append("시나리오 ID 중복")
            seen.add(sid)
            if problems:
                errors += [f"[{sid}] {p}" for p in problems]
                continue
            letters = letter_order(sid)
            variants = variant_statuses(index, len(scenario["attributes"]), sid)
            for letter, (rule, overrides, bait) in zip(letters, variants):
                case = build_case(scenario, group, split, letter, rule, overrides, bait)
                record = {"case_id": case["case_id"], **case.pop("generation")}
                try:
                    cases.append(offsets.fill_offsets(case))
                    manifest.append(record)
                except ValueError as e:
                    errors.append(f"[{case['case_id']}] {e}")
    cases.sort(key=lambda c: c["case_id"])
    manifest.sort(key=lambda r: r["case_id"])
    return cases, manifest, errors


def main(argv: Sequence[str] = None) -> int:
    parser = argparse.ArgumentParser(description="기본 시나리오 명세에서 사례를 생성한다")
    parser.add_argument("specs", nargs="+", type=Path)
    parser.add_argument("--split", choices=["dev", "test"], required=True)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True, help="생성 기록(변형 규칙·미끼 제목)을 쓸 경로")
    args = parser.parse_args(argv)
    specs = [json.loads(path.read_text(encoding="utf-8")) for path in args.specs]
    cases, manifest, errors = generate(specs, args.split)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        print(f"오류 {len(errors)}개 — 사례를 쓰지 않았습니다.", file=sys.stderr)
        return 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(cases, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(cases)}개 사례 → {args.output} (생성 기록: {args.manifest})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
