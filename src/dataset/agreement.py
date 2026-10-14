"""정답(gold)과 다른 라벨러 결과의 일치율.

사용법:
    python3 -m src.dataset.agreement data/seed results/w1/blind_relabel_guide-v1.0.json
라벨 파일은 [{case_id, attributes{attr: status}, expected_action, error_tags}] 배열이거나
그 배열을 "labels" 키에 담은 객체다.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Mapping, Sequence

from src.dataset.validate import load_cases


def compare(cases: Sequence[Mapping], labels: Sequence[Mapping]) -> dict:
    """기대 행동·태그(순서 무시)·속성 판정 단위 일치 수와 불일치 목록."""
    by_id = {label["case_id"]: label for label in labels}
    action = tags = attr_agree = attr_total = 0
    disagreements, missing = [], []
    for case in cases:
        gold = case["gold"]
        gold_attrs = {a["attr"]: a["status"] for a in gold["attributes"]}
        attr_total += len(gold_attrs)
        label = by_id.get(case["case_id"])
        if label is None:
            missing.append(case["case_id"])
            continue
        same_action = label["expected_action"] == gold["expected_action"]
        same_tags = set(label["error_tags"]) == set(gold["error_tags"])
        other_attrs = label.get("attributes", {})
        diff_attrs = {k: (v, other_attrs.get(k)) for k, v in gold_attrs.items() if other_attrs.get(k) != v}
        action += same_action
        tags += same_tags
        attr_agree += len(gold_attrs) - len(diff_attrs)
        extra = sorted(set(other_attrs) - set(gold_attrs))
        if not (same_action and same_tags and not diff_attrs and not extra):
            disagreements.append(
                {"case_id": case["case_id"], "action": same_action, "tags": same_tags,
                 "attributes": diff_attrs, "extra_attributes": extra}
            )
    return {
        "action": {"agree": action, "total": len(cases)},
        "tags": {"agree": tags, "total": len(cases)},
        "attributes": {"agree": attr_agree, "total": attr_total},
        "disagreements": disagreements,
        "missing_case_ids": missing,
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
    print(json.dumps(compare(cases, labels), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
