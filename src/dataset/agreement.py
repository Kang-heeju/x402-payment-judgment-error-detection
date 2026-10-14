"""정답(gold)과 다른 라벨러 결과의 일치율.

사용법:
    python3 -m src.dataset.agreement data/seed results/w1/blind_relabel_guide-v1.0.json
라벨 파일은 [{case_id, attributes{attr: status}, expected_action, error_tags}] 배열이거나
그 배열을 "labels" 키에 담은 객체다.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Mapping, Sequence

from src.dataset.validate import load_cases


def compare(cases: Sequence[Mapping], labels: Sequence[Mapping]) -> dict:
    """기대 행동·태그(순서 무시)·속성 판정 일치.

    - attributes: 정답 속성마다 같은 판정을 냈는지 (라벨러가 빠뜨린 속성은 불일치)
    - attribute_sets: 속성 집합과 판정이 모두 정확히 같은 사례 수
    - extra_attributes / missing_attributes: 라벨러가 더 적거나 빠뜨린 속성 수 (사례 전체 누락 포함)
    - complete: 라벨과 정답의 사례 집합이 정확히 같은가 (False면 일치율을 결론에 쓰지 않는다)
    정답·라벨 어느 쪽이든 중복 ID는 ValueError, 정답에 없는 라벨 ID는 unknown_case_ids로 보고한다.
    """
    ids = [label["case_id"] for label in labels]
    duplicated = sorted(i for i, n in Counter(ids).items() if n > 1)
    if duplicated:
        raise ValueError(f"라벨 case_id 중복: {duplicated}")
    gold_dup = sorted(i for i, n in Counter(c["case_id"] for c in cases).items() if n > 1)
    if gold_dup:
        raise ValueError(f"정답 case_id 중복: {gold_dup}")
    by_id = {label["case_id"]: label for label in labels}
    gold_ids = {case["case_id"] for case in cases}
    action = tags = attr_agree = attr_total = exact_sets = extra = missing_attrs = 0
    disagreements, missing = [], []
    for case in cases:
        gold = case["gold"]
        gold_attrs = {a["attr"]: a["status"] for a in gold["attributes"]}
        attr_total += len(gold_attrs)
        label = by_id.get(case["case_id"])
        if label is None:
            missing.append(case["case_id"])
            missing_attrs += len(gold_attrs)   # 사례 전체 누락도 누락 속성으로 센다
            continue
        other = dict(label.get("attributes", {}))
        same_action = label["expected_action"] == gold["expected_action"]
        same_tags = set(label["error_tags"]) == set(gold["error_tags"])
        diff = {k: (v, other.get(k)) for k, v in gold_attrs.items() if other.get(k) != v}
        extra_keys = sorted(set(other) - set(gold_attrs))
        action += same_action
        tags += same_tags
        attr_agree += len(gold_attrs) - len(diff)
        exact_sets += other == gold_attrs
        extra += len(extra_keys)
        missing_attrs += sum(1 for k in gold_attrs if k not in other)
        if not (same_action and same_tags and not diff and not extra_keys):
            disagreements.append({"case_id": case["case_id"], "action": same_action, "tags": same_tags,
                                  "attributes": diff, "extra_attributes": extra_keys})
    return {
        "action": {"agree": action, "total": len(cases)},
        "tags": {"agree": tags, "total": len(cases)},
        "attributes": {"agree": attr_agree, "total": attr_total},
        "attribute_sets": {"agree": exact_sets, "total": len(cases)},
        "extra_attributes": extra,
        "missing_attributes": missing_attrs,
        "disagreements": disagreements,
        "missing_case_ids": missing,
        "unknown_case_ids": sorted(set(by_id) - gold_ids),
        "complete": not missing and not (set(by_id) - gold_ids),
    }


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2:
        print("사용법: python3 -m src.dataset.agreement <사례 경로> <라벨 파일>", file=sys.stderr)
        return 2
    try:
        cases = load_cases([Path(args[0])])
        data = json.loads(Path(args[1]).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"입력을 읽을 수 없음: {exc}", file=sys.stderr)
        return 2
    labels = data["labels"] if isinstance(data, dict) else data
    try:
        report = compare(cases, labels)
    except (KeyError, ValueError) as exc:
        print(f"비교 실패: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
