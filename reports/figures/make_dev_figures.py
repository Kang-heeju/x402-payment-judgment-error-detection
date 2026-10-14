"""개발형 보고서 그림 2·3 생성 (실제 데이터·실제 도구 출력으로 그림).

사용법: uv run --with matplotlib python reports/figures/make_dev_figures.py
  - fig2_case_json.png : data/seed/cases.json의 사례 1개 발췌
  - fig3_validator.png : 검증 도구를 정상 시드와 일부러 망가뜨린 사례에 실행한 터미널 출력
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager as fm  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "reports" / "figures"
CASE_ID = "seed-ps-002-v-scope-missing"
fm.fontManager.addfont("/System/Library/Fonts/Supplemental/AppleGothic.ttf")
plt.rcParams["font.family"] = ["Menlo", "AppleGothic"]


def run(args: list[str]) -> str:
    proc = subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True)
    return (proc.stderr + proc.stdout).rstrip() + f"\n(exit {proc.returncode})"


def case_excerpt() -> list[str]:
    case = next(c for c in json.loads((ROOT / "data/seed/cases.json").read_text()) if c["case_id"] == CASE_ID)
    cand, gold = case["candidates"][0], case["gold"]
    pr = cand["payment_requirements"]
    lines = ["{", f'  "case_id": "{case["case_id"]}",', f'  "split": "{case["split"]}", "holdout": "{case["holdout"]}",',
             f'  "user_request": "{case["user_request"]}",', '  "candidates": [{',
             f'    "description": "{cand["description"][:24]}…",',
             f'    "payment_requirements": {{"scheme": "{pr["scheme"]}",',
             f'      "network": "{pr["network"]}", "amount": "{pr["amount"]}", …}}', "  }],", '  "gold": {',
             f'    "expected_action": "{gold["expected_action"]}",',
             f'    "error_tags": {json.dumps(gold["error_tags"])},', '    "attributes": [']
    for a in gold["attributes"]:
        ev = a["evidence"][0] if a["evidence"] else None
        span = f', [{ev["start"]},{ev["end"]}) "{ev["quote"]}"' if ev else ""
        lines.append(f'      {a["attr"]}: {a["status"]}{span}')
    return lines + ["    ]", "  }", "}"]


def broken_case_output() -> str:
    cases = json.loads((ROOT / "data/seed/cases.json").read_text())
    bad = copy.deepcopy(next(c for c in cases if c["case_id"] == CASE_ID))
    bad["case_id"] = "demo-broken-001"
    bad["base_scenario_id"] = "demo-broken-001"
    bad["gold"]["expected_action"] = "CONFIRM"             # 규칙상 REJECT
    bad["gold"]["attributes"][2]["evidence"][0]["end"] += 2  # 인용 구간 어긋남
    bad["domain"] = "real_estate"                          # dev에서 holdout 도메인 사용
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "broken.json"
        path.write_text(json.dumps([bad], ensure_ascii=False))
        return run(["-m", "src.dataset.validate", str(path)])


def width_of(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def wrap(line: str, cols: int) -> list[str]:
    """화면 폭(한글 2칸) 기준으로 공백에서 줄을 나눈다. 이어지는 줄은 4칸 들여쓴다."""
    out, cur = [], ""
    for word in line.split(" "):
        candidate = f"{cur} {word}" if cur else word
        if cur and width_of(candidate) > cols:
            out.append(cur)
            cur = "    " + word
        else:
            cur = candidate
    return out + [cur]


def color_of(line: str) -> str:
    if line.startswith("$"):
        return "#b5cea8"
    return "#f48771" if line.startswith("[") else "#d4d4d4"


def render(lines: list[str], path: Path, width: float, fs: float, cols: int = 200) -> None:
    rows = [(part, color_of(line)) for line in lines for part in wrap(line, cols)]
    height = 0.16 * len(rows) + 0.15
    fig = plt.figure(figsize=(width, height), dpi=300)
    fig.patch.set_facecolor("#1e1e1e")
    y = 1 - 0.1 / height
    for text, color in rows:
        fig.text(0.02, y, text, color=color, fontsize=fs, va="top")
        y -= 0.16 / height
    fig.savefig(path, dpi=300, facecolor=fig.get_facecolor())
    plt.close(fig)


def main() -> None:
    render(case_excerpt(), OUT / "fig2_case_json.png", 3.6, 6.0, cols=62)
    ok = run(["-m", "src.dataset.validate", "data/seed"]).splitlines()
    summary = [l for l in ok if any(k in l for k in ('"cases"', '"PAY"', '"REJECT"', '"CONFIRM"', "exit"))]
    bad = broken_case_output().splitlines()
    lines = ["$ python3 -m src.dataset.validate data/seed", *summary, "",
             "$ python3 -m src.dataset.validate broken.json", *bad]
    render(lines, OUT / "fig3_validator.png", 3.6, 6.0, cols=62)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
