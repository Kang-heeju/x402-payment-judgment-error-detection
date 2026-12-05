"""블라인드 재판정 결과와 초안 정답의 비교 (v2 세트 검수용, docs/v2-authoring.md 8절).

라벨러 입력은 `src.dataset.blind make`로 만든다(사례 ID·정답·메타데이터 제거, 순서 무작위).
라벨러 출력 형식: {"judgments": [{"item_id": "item-001", "attributes": [{"attr": "target", "requirement": "...",
"status": "supports|contradicts|not_stated", "quotes": ["..."]}], "note": "해석이 갈릴 수 있으면 이유"}]}

기대 행동은 라벨러가 적지 않고, 라벨러의 속성 판정에서 같은 규칙(`labels.derive_action`)으로 유도해 비교한다.

사용법:
    python3 -m src.dataset.relabel_compare data_v2/dev --key key.json --labels a.json b.json -o summary.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Mapping, Sequence

from src.dataset import labels as label_rules
from src.dataset.validate import load_cases


def derive(attributes: Sequence[Mapping]) -> str:
    merged = {}
    for a in attributes:                       # 같은 속성을 여러 번 적었으면 결정 규칙과 같은 순서로 합친다
        prev, cur = merged.get(a["attr"]), a["status"]
        order = ("contradicts", "not_stated", "supports")
        merged[a["attr"]] = cur if prev is None else min(prev, cur, key=order.index)
    return label_rules.derive_action([{"attr": k, "status": v} for k, v in merged.items()]), merged


def compare(cases: Sequence[Mapping], judgments: Sequence[Mapping], key: Mapping[str, str]) -> dict:
    by_case = {key[j["item_id"]]: j for j in judgments if j.get("item_id") in key}
    action = attr_agree = attr_total = 0
    disagreements, missing, flagged = [], [], []
    for case in cases:
        gold = case["gold"]
        judged = by_case.get(case["case_id"])
        gold_attrs = {a["attr"]: a["status"] for a in gold["attributes"]}
        attr_total += len(gold_attrs)
        if judged is None:
            missing.append(case["case_id"])
            continue
        try:
            derived, merged = derive(judged["attributes"])
        except (KeyError, ValueError) as exc:
            disagreements.append({"case_id": case["case_id"], "error": str(exc)})
            continue
        diff = {k: {"gold": v, "label": merged.get(k, "absent")} for k, v in gold_attrs.items() if merged.get(k) != v}
        extra = {k: v for k, v in merged.items() if k not in gold_attrs}
        attr_agree += len(gold_attrs) - len(diff)
        action += derived == gold["expected_action"]
        if judged.get("note"):
            flagged.append({"case_id": case["case_id"], "note": judged["note"]})
        if derived != gold["expected_action"] or diff or extra:
            disagreements.append({"case_id": case["case_id"], "gold_action": gold["expected_action"],
                                  "label_action": derived, "attributes": diff, "extra_attributes": extra,
                                  "note": judged.get("note", "")})
    return {"n_cases": len(cases), "action": {"agree": action, "total": len(cases)},
            "attributes": {"agree": attr_agree, "total": attr_total},
            "action_disagreements": [d["case_id"] for d in disagreements
                                     if d.get("label_action") != d.get("gold_action")],
            "disagreements": disagreements, "missing_case_ids": missing, "flagged": flagged}


def main(argv: Sequence[str] = None) -> int:
    p = argparse.ArgumentParser(description="블라인드 재판정과 초안 정답 비교")
    p.add_argument("cases", type=Path)
    p.add_argument("--key", type=Path, required=True)
    p.add_argument("--labels", nargs="+", type=Path, required=True)
    p.add_argument("-o", "--output", type=Path, required=True)
    args = p.parse_args(argv)
    cases = load_cases([args.cases])
    key = json.loads(args.key.read_text(encoding="utf-8"))
    result = {}
    for path in args.labels:
        data = json.loads(path.read_text(encoding="utf-8"))
        result[path.name] = compare(cases, data["judgments"] if isinstance(data, dict) else data, key)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    for name, r in result.items():
        print(f"{name}: 기대 행동 {r['action']['agree']}/{r['action']['total']}, 속성 {r['attributes']['agree']}/"
              f"{r['attributes']['total']}, 누락 {len(r['missing_case_ids'])}, 행동 불일치 {r['action_disagreements']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
