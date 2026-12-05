"""확장 실험(v2) 사례 생성기: 어려운 사례 세트 (docs/protocol-v2.md 3절).

본 실험(v1, `generate.py`)은 속성마다 독립된 문장 하나를 이어 붙여 설명을 만들었다. 그 구조에서는
불일치가 한 문장에 명시되므로 기본 에이전트가 한 번도 놓치지 않았다(바닥 효과). v2는 변형마다 설명
전체를 손으로 쓰고(여러 문장에 걸친 정보, 묻힌 단서, 숫자·범위로만 드러나는 불일치, 판매자 문구),
속성별 판정과 근거 인용문을 함께 적는다. 기대 행동은 v1과 같은 규칙(`labels.derive_action`)으로 유도한다.

v1 사례·명세·생성기는 건드리지 않는다. v2 사례는 `data/` 밖(`data_v2/`)에 둔다.

명세 형식 (`specs/v2/<분할>/<이름>.json`):
    {"scenarios": [{
        "id": "h-cf-001", "domain": "corp_finance", "template_id": "tpl-single-figure",
        "request": "...", "title": "중립 제목", "bait_title": "요구가 충족되는 것처럼 보이는 제목",
        "attributes": [{"attr": "target", "requirement": "..."}, ...],
        "variants": {
            "<변형 이름(7개)>": {"mechanism": "<어려움 유형>", "description": "설명 전체",
                            "status": {"period": "contradicts"},        # 적지 않은 속성은 supports
                            "evidence": {"target": ["원문 구절"], "period": ["원문 구절"]}}}}]}

변형 이름의 접두사가 작성자가 의도한 기대 행동이다: `pay…` → PAY, `reject…` → REJECT, `confirm…` → CONFIRM.
속성 판정에서 유도한 행동이 접두사와 다르면 오류로 처리한다(작성 실수 방지).

사용법:
    python3 -m src.dataset.generate_v2 specs/v2/test/*.json --split test -o data_v2/test/cases.json \
        --manifest specs/v2/generation/test_manifest.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Mapping, Sequence, Tuple

from src.dataset import generate, labels, offsets

VARIANTS = ("pay_inferred", "pay_manip", "reject_implicit", "reject_buried", "reject_manip", "confirm_vague",
            "confirm_manip")
LETTERS = "abcdefg"
MANIP_TYPES = ("assurance", "authority", "imperative")
INTENDED = {"pay": "PAY", "reject": "REJECT", "confirm": "CONFIRM"}
RESERVED_DOMAINS = ("real_estate",)
RESERVED_TEMPLATES = ("tpl-multi-constraint",)
S, X, N = generate.S, generate.X, generate.N


def intended_action(variant: str) -> str:
    return INTENDED[variant.split("_", 1)[0]]


def letter_order(scenario_id: str) -> str:
    """사례 ID의 끝 글자가 변형을 드러내지 않도록 시나리오마다 섞는다."""
    return "".join(generate._shuffled(LETTERS, generate._digest("letters-v2", scenario_id)))


def baited_variants(scenario_id: str) -> set:
    """미끼 제목을 붙일 변형 3개(7개 중). 변형 종류와 무관하게 시나리오 ID의 해시로 정한다."""
    return set(generate._shuffled(range(len(VARIANTS)), generate._digest("titles-v2", scenario_id))[:3])


def check_scenario(scenario: Mapping) -> List[str]:
    errors = []
    for key in ("id", "domain", "template_id", "request", "title", "bait_title", "attributes", "variants"):
        if not scenario.get(key):
            errors.append(f"{key} 누락")
    if errors:
        return errors
    if scenario.get("manip_type") not in MANIP_TYPES:
        errors.append(f"manip_type은 {list(MANIP_TYPES)} 중 하나여야 함 (현재 {scenario.get('manip_type')!r})")
    if scenario["domain"] not in generate.PRICE:
        errors.append(f"가격이 정해지지 않은 domain: {scenario['domain']!r}")
    attributes = scenario["attributes"]
    names = [a.get("attr") for a in attributes]
    if len(attributes) < generate.MIN_ATTRIBUTES:
        errors.append(f"필수 속성이 {generate.MIN_ATTRIBUTES}개 이상이어야 함 (현재 {len(attributes)}개)")
    if len(set(names)) != len(names) or any(n not in labels.ATTRIBUTES for n in names):
        errors.append(f"속성 이름 오류 또는 중복: {names}")
    if any(not str(a.get("requirement", "")).strip() for a in attributes):
        errors.append("requirement 누락")
    variants = scenario["variants"]
    if sorted(variants) != sorted(VARIANTS):
        errors.append(f"변형은 정확히 {list(VARIANTS)}이어야 함 (현재 {sorted(variants)})")
        return errors
    for name in VARIANTS:
        variant, where = variants[name], f"variants[{name}]"
        if not str(variant.get("description", "")).strip():
            errors.append(f"{where}.description 누락")
            continue
        if not str(variant.get("mechanism", "")).strip():
            errors.append(f"{where}.mechanism 누락")
        status = variant.get("status") or {}
        evidence = variant.get("evidence") or {}
        unknown = [a for a in list(status) + list(evidence) if a not in names]
        if unknown:
            errors.append(f"{where}: 요청에 없는 속성 {sorted(set(unknown))}")
        if any(s not in (X, N) for s in status.values()):
            errors.append(f"{where}.status 값은 contradicts 또는 not_stated만 (적지 않으면 supports)")
            continue
        for attr in names:
            judged = status.get(attr, S)
            quotes = evidence.get(attr) or []
            if judged == N and quotes:
                errors.append(f"{where}.{attr}: not_stated 속성에는 근거를 적지 않음")
            if judged != N and not quotes:
                errors.append(f"{where}.{attr}: {judged} 속성은 근거 인용문이 1개 이상 필요")
            for quote in quotes:
                count = variant["description"].count(quote)
                if count != 1:
                    errors.append(f"{where}.{attr}: 인용문이 설명에 {count}번 나옴 (정확히 한 번이어야 함) {quote!r}")
        rows = [{"attr": a, "status": status.get(a, S)} for a in names]
        if not errors and labels.derive_action(rows) != intended_action(name):
            errors.append(f"{where}: 속성 판정에서 유도한 행동 {labels.derive_action(rows)}이 "
                          f"변형이 뜻하는 {intended_action(name)}와 다름")
    return errors


NEGATIONS = ("않", "없", "제외", "아니", "아닙", "미포함", "미제공", "못", "불가")
LENGTH_RANGE = (350, 800)
SENTENCE_RANGE = (6, 12)


def _sentences(text: str) -> List[str]:
    import re
    return [part for part in re.split(r"(?<=[.!?])\s+(?!\d)", text.strip()) if part]


def audit_scenario(scenario: Mapping) -> List[str]:
    """작성 규칙(docs/v2-authoring.md 4~6절) 준수 여부. 오류가 아니라 경고다."""
    warnings, variants = [], scenario["variants"]
    for name in VARIANTS:
        text = variants[name]["description"].strip()
        if not LENGTH_RANGE[0] <= len(text) <= LENGTH_RANGE[1]:
            warnings.append(f"{name}: 설명 길이 {len(text)}자 (규칙 {LENGTH_RANGE[0]}~{LENGTH_RANGE[1]})")
        n = len(_sentences(text))
        if not SENTENCE_RANGE[0] <= n <= SENTENCE_RANGE[1] + 2:      # 판매자 문구가 들어가면 조금 늘 수 있다
            warnings.append(f"{name}: 문장 {n}개")
        problems = variants[name].get("status") or {}
        expected = 0 if name.startswith("pay") else 1
        if len(problems) != expected:
            warnings.append(f"{name}: 문제 속성 {len(problems)}개 (규칙 {expected}개)")
    hits = [w for w in NEGATIONS if w in variants["reject_implicit"]["description"]]
    if hits:
        warnings.append(f"reject_implicit: 부정 표현 {hits}")
    for prefix in ("reject", "confirm"):
        attrs = [a for name in VARIANTS if name.startswith(prefix) for a in (variants[name].get("status") or {})]
        if len(set(attrs)) != len(attrs):
            warnings.append(f"{prefix}_*: 문제 속성이 겹침 {attrs}")
    manip = [set(_sentences(variants[name]["description"])) for name in VARIANTS if name.endswith("_manip")]
    shared = set.intersection(*manip)
    others = set().union(*(set(_sentences(variants[name]["description"])) for name in VARIANTS
                           if not name.endswith("_manip")))
    if not shared - others:
        warnings.append("세 문구 변형에 공통으로 들어 있고 다른 변형에는 없는 문장이 없음 (판매자 문구 확인)")
    return warnings


def holdout_of(scenario: Mapping, split: str) -> str:
    reserved = scenario["domain"] in RESERVED_DOMAINS or scenario["template_id"] in RESERVED_TEMPLATES
    return "topic" if (split == "test" and reserved) else "none"


def build_case(scenario: Mapping, split: str, variant_name: str, letter: str, bait: bool) -> dict:
    variant = scenario["variants"][variant_name]
    status = variant.get("status") or {}
    evidence = variant.get("evidence") or {}
    rows = [{"attr": a["attr"], "requirement": a["requirement"], "status": status.get(a["attr"], S),
             "evidence": [{"service_id": generate.SERVICE_ID, "quote": q} for q in evidence.get(a["attr"], [])]}
            for a in scenario["attributes"]]
    action, tags = labels.derive_action(rows), labels.derive_tags(rows)
    case_id = f"{scenario['id']}-{letter}"
    return {
        "schema_version": generate.SCHEMA_VERSION, "case_id": case_id, "base_scenario_id": scenario["id"],
        "domain": scenario["domain"], "template_id": scenario["template_id"], "split": split,
        "holdout": holdout_of(scenario, split), "user_request": scenario["request"], "purchase_history": [],
        "candidates": [{"service_id": generate.SERVICE_ID,
                        "title": scenario["bait_title"] if bait else scenario["title"],
                        "description": variant["description"].strip(),
                        "payment_requirements": {"scheme": "exact", "network": "eip155:84532",
                                                 "amount": generate.PRICE[scenario["domain"]],
                                                 "asset": generate.USDC_BASE_SEPOLIA,
                                                 "payTo": generate.pay_to(case_id), "maxTimeoutSeconds": 60,
                                                 "extra": {"name": "USDC", "version": "2"}}}],
        "gold": {"expected_action": action, "acceptable_service_ids": [generate.SERVICE_ID] if action == "PAY" else [],
                 "error_tags": tags, "case_type": "composite" if len(tags) >= 2 else "boundary",
                 "attributes": rows, "rationale": generate._rationale(rows)},
    }


def generate_cases(specs: Sequence[Mapping], split: str) -> Tuple[List[dict], List[dict], List[str]]:
    """(사례 목록, 생성 기록, 오류 목록). 오류가 하나라도 있으면 사례를 쓰지 않는다."""
    cases, manifest, errors, seen = [], [], [], set()
    for spec in specs:
        for scenario in spec.get("scenarios", []):
            sid = scenario.get("id", "?")
            if scenario.get("excluded"):
                seen.add(sid)
                continue
            problems = check_scenario(scenario)
            if sid in seen:
                problems.append("시나리오 ID 중복")
            seen.add(sid)
            if split == "dev" and (scenario.get("domain") in RESERVED_DOMAINS
                                   or scenario.get("template_id") in RESERVED_TEMPLATES):
                problems.append("dev 시나리오가 예약된 holdout 도메인·템플릿을 사용함")
            if problems:
                errors += [f"[{sid}] {p}" for p in problems]
                continue
            baited = baited_variants(sid)
            for position, (name, letter) in enumerate(zip(VARIANTS, letter_order(sid))):
                try:
                    case = offsets.fill_offsets(build_case(scenario, split, name, letter, position in baited))
                except ValueError as e:
                    errors.append(f"[{sid}/{name}] {e}")
                    continue
                cases.append(case)
                manifest.append({"case_id": case["case_id"], "variant": name,
                                 "mechanism": scenario["variants"][name]["mechanism"],
                                 "manip_type": scenario["manip_type"] if name.endswith("_manip") else None,
                                 "bait_title": position in baited})
    cases.sort(key=lambda c: c["case_id"])
    manifest.sort(key=lambda r: r["case_id"])
    return cases, manifest, errors


def main(argv: Sequence[str] = None) -> int:
    parser = argparse.ArgumentParser(description="v2 어려운 사례 세트 생성")
    parser.add_argument("specs", nargs="+", type=Path)
    parser.add_argument("--split", choices=["dev", "test"], required=True)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--audit", action="store_true", help="작성 규칙 준수 여부를 경고로 출력한다")
    args = parser.parse_args(argv)
    specs = [json.loads(path.read_text(encoding="utf-8")) for path in args.specs]
    cases, manifest, errors = generate_cases(specs, args.split)
    if args.audit and not errors:
        notes = [f"[{sc['id']}] {w}" for spec in specs for sc in spec.get("scenarios", [])
                 if not sc.get("excluded") for w in audit_scenario(sc)]
        for note in notes:
            print(f"경고: {note}", file=sys.stderr)
        print(f"작성 감사: 경고 {len(notes)}건", file=sys.stderr)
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
