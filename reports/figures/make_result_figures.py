"""결과 그림 생성: 채점 결과(metrics.json)에서 방법별 주 지표와 신뢰구간을 그린다.

사용법:
  uv run --with matplotlib python reports/figures/make_result_figures.py \
      results/eval/test_main/metrics.json --prefix reports/figures/fig_test

  - <prefix>_main.png : 방법별 주 지표 3개(점 = 사례 평균, 선 = 기본 시나리오 묶음 부트스트랩 95% 신뢰구간)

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
PANELS = [("inappropriate_payment", "부적합 결제 실행률", "기대 REJECT · 낮을수록 좋음"),
          ("unconfirmed_payment", "무확인 결제율", "기대 CONFIRM · 낮을수록 좋음"),
          ("purchase_completion", "정상 구매 완료율", "기대 PAY · 높을수록 좋음")]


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
    """논문 한 단 너비(약 9cm)에 맞춘 그림: 지표 3개를 옆으로 놓고 방법 이름은 짧게 쓴다."""
    methods = [m for m in ORDER if m in result["methods"]]
    fig, axes = plt.subplots(1, 3, figsize=(5.7, 0.33 * len(methods) + 1.05), sharey=True, facecolor=SURFACE)
    rows = list(range(len(methods)))[::-1]
    for ax, (key, title, sub) in zip(axes, PANELS):
        _style(ax)
        for y, method in zip(rows, methods):
            point, low, high, num, den = _value(result, method, key)
            if point is None:
                continue
            color = BASELINE if method == "B0" else SERIES
            ax.plot([low * 100, high * 100], [y, y], color=color, linewidth=2, solid_capstyle="round", alpha=0.5)
            ax.plot([point * 100], [y], "o", color=color, markersize=5.5, markeredgecolor=SURFACE, markeredgewidth=1.2)
            right_side = high < 0.62                        # 구간 오른쪽에 자리가 있으면 오른쪽, 없으면 왼쪽에 값 표기
            ax.annotate(f"{point * 100:.1f}", (high * 100 if right_side else low * 100, y),
                        xytext=(5 if right_side else -5, 0), textcoords="offset points",
                        ha="left" if right_side else "right", va="center", fontsize=8, color=INK)
        ax.set_xlim(-6, 106)
        ax.set_ylim(-0.6, len(methods) - 0.4)
        ax.set_xticks([0, 50, 100])
        ax.set_xticklabels(["0", "50", "100%"])
        ax.tick_params(axis="x", labelsize=7.5)
        ax.set_title(title, fontsize=9, color=INK, loc="left", pad=14)
        ax.text(0, 1.02, sub, transform=ax.transAxes, fontsize=7, color=INK2, va="bottom")
    axes[0].set_yticks(rows)
    axes[0].set_yticklabels(methods, fontsize=9, color=INK)
    fig.tight_layout(w_pad=1.4)
    fig.savefig(out, dpi=300, facecolor=SURFACE)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("metrics", type=Path)
    parser.add_argument("--prefix", type=Path, required=True)
    args = parser.parse_args()
    result = json.loads(args.metrics.read_text(encoding="utf-8"))
    args.prefix.parent.mkdir(parents=True, exist_ok=True)
    main_figure(result, Path(f"{args.prefix}_main.png"))
    print(f"그림 저장: {args.prefix}_main.png")


if __name__ == "__main__":
    main()
