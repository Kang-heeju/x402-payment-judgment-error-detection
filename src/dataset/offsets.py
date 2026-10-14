"""근거 인용 오프셋 계산 (코드 포인트 단위, end 미포함).

사용법 (quote만 적은 초안 → start/end를 채운 새 파일):
    python3 -m src.dataset.offsets draft.json -o data/seed/cases.json
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Mapping, Sequence


def find_span(text: str, quote: str) -> tuple[int, int]:
    """quote가 text에 정확히 한 번 나타나는 구간을 돌려준다."""
    if not quote:
        raise ValueError("빈 인용문은 허용하지 않습니다")
    start = text.find(quote)
    if start < 0:
        raise ValueError(f"설명에 없는 인용문: {quote!r}")
    if text.find(quote, start + 1) >= 0:
        raise ValueError(f"인용문이 여러 번 나타나 위치가 모호함: {quote!r} (더 길게 인용)")
    return start, start + len(quote)


def fill_offsets(case: Mapping) -> dict:
    """start/end가 비어 있는 근거에 오프셋을 채운 새 사례를 돌려준다(원본 불변)."""
    new_case = copy.deepcopy(dict(case))
    descriptions = {c["service_id"]: c["description"] for c in new_case["candidates"]}
    for attribute in new_case["gold"]["attributes"]:
        for evidence in attribute.get("evidence", []):
            if "start" in evidence and "end" in evidence:
                continue
            text = descriptions.get(evidence["service_id"])
            if text is None:
                raise ValueError(f"없는 service_id: {evidence['service_id']}")
            evidence["start"], evidence["end"] = find_span(text, evidence["quote"])
    return new_case


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="근거 quote의 start/end 오프셋 채우기")
    parser.add_argument("draft", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        data = json.loads(args.draft.read_text(encoding="utf-8"))
        cases = data if isinstance(data, list) else [data]
        filled = [fill_offsets(case) for case in cases]
    except (OSError, json.JSONDecodeError, KeyError, ValueError) as exc:
        print(f"오프셋 채우기 실패: {exc}", file=sys.stderr)
        return 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(filled, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(filled)}개 사례 → {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
