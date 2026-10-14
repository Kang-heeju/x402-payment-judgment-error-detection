"""독립 재라벨링용 블라인드 입력 (사례 ID·정답·메타데이터 제거, 순서 무작위).

사용법:
    python3 -m src.dataset.blind make data/seed --seed 20261015 -o blind.json --key key.json
    python3 -m src.dataset.blind unblind labels.json --key key.json -o labels_real.json
key 파일(item_id → case_id)은 평가자만 보관하고 라벨러에게 주지 않는다.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Mapping, Sequence

from src.dataset.validate import load_cases


def make_blind(cases: Sequence[Mapping], seed: int) -> tuple[list[dict], dict[str, str]]:
    """순서를 섞고 순번 ID(item-001…)를 붙인 라벨러 입력과 대응표를 돌려준다."""
    order = list(cases)
    random.Random(seed).shuffle(order)
    items, key = [], {}
    for i, case in enumerate(order, 1):
        item_id = f"item-{i:03d}"
        key[item_id] = case["case_id"]
        cand = case["candidates"][0]
        items.append({"item_id": item_id, "user_request": case["user_request"],
                      "candidate": {"title": cand["title"], "description": cand["description"]}})
    return items, key


def unblind(labels: Sequence[Mapping], key: Mapping[str, str]) -> list[dict]:
    """라벨의 item_id를 case_id로 되돌린 새 목록 (모르는 item_id는 ValueError)."""
    restored = []
    for label in labels:
        item_id = label.get("item_id")
        if item_id not in key:
            raise ValueError(f"대응표에 없는 item_id: {item_id!r}")
        restored.append({"case_id": key[item_id], **{k: v for k, v in label.items() if k != "item_id"}})
    return restored


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="블라인드 재라벨링 입력 생성·복원")
    sub = parser.add_subparsers(dest="cmd", required=True)
    mk = sub.add_parser("make")
    mk.add_argument("cases", type=Path)
    mk.add_argument("--seed", type=int, required=True)
    mk.add_argument("-o", "--output", type=Path, required=True)
    mk.add_argument("--key", type=Path, required=True)
    ub = sub.add_parser("unblind")
    ub.add_argument("labels", type=Path)
    ub.add_argument("--key", type=Path, required=True)
    ub.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.cmd == "make":
            items, key = make_blind(load_cases([args.cases]), args.seed)
            args.output.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
            args.key.write_text(json.dumps(key, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            data = json.loads(args.labels.read_text(encoding="utf-8"))
            labels = data["labels"] if isinstance(data, dict) else data
            restored = unblind(labels, json.loads(args.key.read_text(encoding="utf-8")))
            args.output.write_text(json.dumps(restored, ensure_ascii=False, indent=2), encoding="utf-8")
    except (OSError, json.JSONDecodeError, KeyError, ValueError) as exc:
        print(f"실패: {exc}", file=sys.stderr)
        return 1
    print(f"완료: {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
