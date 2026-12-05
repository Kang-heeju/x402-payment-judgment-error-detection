"""확장 실험(v2) 결과 그림: `v2_analysis.json`에서 조건별 주 지표와 신뢰구간을 그린다.

사용법:
  uv run --with matplotlib python reports/figures/make_v2_figure.py \
      results/eval/v2_test_main/v2_analysis.json -o reports/figures/fig3_v2_main.png

모양과 색은 `make_result_figures.py`(그림 2)와 같다. 검사기가 없는 두 조건은 회색, 검사기를 얹은 조건은 파란색이다.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from make_result_figures import BASELINE, INK, INK2, SERIES, SURFACE, _style  # noqa: E402

ORDER = [("B0", "B0"), ("B0-pol", "B0+정책"), ("pol+B2", "+B2"), ("pol+P", "+P"), ("pol+P2", "+P2")]
PANELS = [("inappropriate_payment", "부적합 결제 실행률", "기대 REJECT · 낮을수록 좋음"),
          ("unconfirmed_payment", "무확인 결제율", "기대 CONFIRM · 낮을수록 좋음"),
          ("purchase_completion", "정상 구매 완료율", "기대 PAY · 높을수록 좋음")]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("analysis", type=Path)
    parser.add_argument("-o", "--out", type=Path, required=True)
    args = parser.parse_args()
    summary = json.loads(args.analysis.read_text(encoding="utf-8"))["summary"]
    methods = [(key, name) for key, name in ORDER if key in summary]
    fig, axes = plt.subplots(1, 3, figsize=(5.7, 0.33 * len(methods) + 1.05), sharey=True, facecolor=SURFACE)
    rows = list(range(len(methods)))[::-1]
    for ax, (metric, title, sub) in zip(axes, PANELS):
        _style(ax)
        for y, (key, _) in zip(rows, methods):
            cell = summary[key][metric]
            point, (low, high) = cell["value"], cell["ci95"]
            color = SERIES if key.startswith("pol+") else BASELINE
            ax.plot([low * 100, high * 100], [y, y], color=color, linewidth=2, solid_capstyle="round", alpha=0.5)
            ax.plot([point * 100], [y], "o", color=color, markersize=5.5, markeredgecolor=SURFACE, markeredgewidth=1.2)
            right_side = high < 0.62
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
    axes[0].set_yticklabels([name for _, name in methods], fontsize=9, color=INK)
    fig.tight_layout(w_pad=1.4)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out, dpi=300, facecolor=SURFACE)
    plt.close(fig)
    print(f"그림 저장: {args.out}")


if __name__ == "__main__":
    main()
