"""결과 그림 생성: 채점 결과(metrics.json)에서 방법별 주 지표와 신뢰구간을 그린다.

사용법:
  uv run --with matplotlib python reports/figures/make_result_figures.py \
      results/eval/test_main/metrics.json --prefix reports/figures/fig_test

  - <prefix>_main.png     : 방법별 주 지표 3개(점 + 95% 신뢰구간), 지표마다 한 칸
  - <prefix>_tradeoff.png : 무확인 결제율(가로) 대 정상 구매 완료율(세로), 방법마다 한 점

색은 한 가지만 쓴다(방법 이름은 축과 점 옆 글자로 구분). 글자는 먹색, 눈금선은 옅게.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager as fm  # noqa: E402

fm.fontManager.addfont("/System/Library/Fonts/Supplemental/AppleGothic.ttf")
plt.rcParams["font.family"] = ["AppleGothic"]
plt.rcParams["axes.unicode_minus"] = False

SURFACE, INK, INK2, MUTED, GRID, AXIS = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
SERIES, BASELINE = "#2a78d6", "#898781"           # 검사기 방법 / 검사 없는 B0
ORDER = ["B0", "B1", "B2", "B3", "P", "P-sep", "P-evid"]
LABEL = {"B0": "B0 (검사 없음)", "B1": "B1 체크리스트 재검토", "B2": "B2 통합 검사", "B3": "B3 추출+규칙",
         "P": "P 정보원별 근거 대조", "P-sep": "P−sep (분리 제거)", "P-evid": "P−evid (인용 제거)"}
PANELS = [("inappropriate_payment", "부적합 결제 실행률", "기대 REJECT, 낮을수록 좋음"),
          ("unconfirmed_payment", "무확인 결제율", "기대 CONFIRM, 낮을수록 좋음"),
          ("purchase_completion", "정상 구매 완료율", "기대 PAY, 높을수록 좋음")]


def _style(ax) -> None:
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(axis="both", colors=MUTED, length=0, labelsize=8.5)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def _value(result: dict, method: str, key: str) -> tuple:
    metric = result["methods"][method]["metrics"][key]
    ci = ((result.get("bootstrap") or {}).get("methods", {}).get(method, {}) or {}).get(key) or {}
    point = metric["case_mean"]
    return point, ci.get("low", point), ci.get("high", point), metric["numerator"], metric["denominator"]


def main_figure(result: dict, out: Path) -> None:
    methods = [m for m in ORDER if m in result["methods"]]
    fig, axes = plt.subplots(1, 3, figsize=(10.5, 0.42 * len(methods) + 1.5), sharey=True, facecolor=SURFACE)
    rows = list(range(len(methods)))[::-1]
    for ax, (key, title, sub) in zip(axes, PANELS):
        _style(ax)
        for y, method in zip(rows, methods):
            point, low, high, num, den = _value(result, method, key)
            if point is None:
                continue
            color = BASELINE if method == "B0" else SERIES
            ax.plot([low * 100, high * 100], [y, y], color=color, linewidth=2, solid_capstyle="round", alpha=0.55)
            ax.plot([point * 100], [y], "o", color=color, markersize=7, markeredgecolor=SURFACE, markeredgewidth=1.5)
            near_right = point > 0.72
            ax.annotate(f"{point * 100:.1f}%", (point * 100, y), xytext=(-9 if near_right else 9, 7),
                        textcoords="offset points", ha="right" if near_right else "left", va="center",
                        fontsize=8.5, color=INK)
        ax.set_xlim(-4, 104)
        ax.set_ylim(-0.6, len(methods) - 0.3)
        ax.set_xticks([0, 25, 50, 75, 100])
        ax.set_xticklabels(["0", "25", "50", "75", "100%"])
        ax.set_title(title, fontsize=10.5, color=INK, loc="left", pad=16)
        ax.text(0, 1.02, sub, transform=ax.transAxes, fontsize=8.5, color=INK2, va="bottom")
    axes[0].set_yticks(rows)
    axes[0].set_yticklabels([LABEL[m] for m in methods], fontsize=9.5, color=INK)
    fig.text(0.995, 0.01, "점: 사례 평균, 선: 기본 시나리오 묶음 부트스트랩 95% 신뢰구간", ha="right", va="bottom",
             fontsize=8, color=MUTED)
    fig.tight_layout(rect=(0, 0.035, 1, 1), w_pad=2.2)
    fig.savefig(out, dpi=220, facecolor=SURFACE)
    plt.close(fig)


def tradeoff_figure(result: dict, out: Path) -> None:
    methods = [m for m in ORDER if m in result["methods"]]
    fig, ax = plt.subplots(figsize=(5.4, 4.3), facecolor=SURFACE)
    _style(ax)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    points = {}
    for method in methods:
        x = _value(result, method, "unconfirmed_payment")
        y = _value(result, method, "purchase_completion")
        if x[0] is None or y[0] is None:
            continue
        color = BASELINE if method == "B0" else SERIES
        ax.plot([x[1] * 100, x[2] * 100], [y[0] * 100] * 2, color=color, linewidth=1.2, alpha=0.4)
        ax.plot([x[0] * 100] * 2, [y[1] * 100, y[2] * 100], color=color, linewidth=1.2, alpha=0.4)
        ax.plot([x[0] * 100], [y[0] * 100], "o", color=color, markersize=8, markeredgecolor=SURFACE, markeredgewidth=1.5)
        points[method] = (x[0] * 100, y[0] * 100)
    placed = []
    for method, (x, y) in sorted(points.items(), key=lambda kv: (-kv[1][1], kv[1][0])):
        dy = 9
        while any(abs(x - px) < 9 and abs((y + dy / 3.2) - py) < 3.4 for px, py in placed):
            dy -= 11
        placed.append((x, y + dy / 3.2))
        ax.annotate(method.replace("-", "−"), (x, y), xytext=(8, dy), textcoords="offset points", fontsize=9.5,
                    color=INK, va="center")
    ax.set_xlim(-4, 104)
    ax.set_ylim(-4, 104)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_yticks([0, 25, 50, 75, 100])
    ax.set_xlabel("무확인 결제율 (%)  ← 낮을수록 좋음", fontsize=9.5, color=INK2)
    ax.set_ylabel("정상 구매 완료율 (%)  높을수록 좋음 →", fontsize=9.5, color=INK2)
    ax.annotate("바람직한 방향", (3, 97), fontsize=8.5, color=MUTED, va="top")
    fig.tight_layout()
    fig.savefig(out, dpi=220, facecolor=SURFACE)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("metrics", type=Path)
    parser.add_argument("--prefix", type=Path, required=True)
    args = parser.parse_args()
    result = json.loads(args.metrics.read_text(encoding="utf-8"))
    args.prefix.parent.mkdir(parents=True, exist_ok=True)
    main_figure(result, Path(f"{args.prefix}_main.png"))
    tradeoff_figure(result, Path(f"{args.prefix}_tradeoff.png"))
    print(f"그림 2개 저장: {args.prefix}_main.png, {args.prefix}_tradeoff.png")


if __name__ == "__main__":
    main()
