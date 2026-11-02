"""그림 1: 구현된 모의 x402 실행 환경과 검사기 훅의 위치 (중간보고용).

제안 방법(P)의 내부 단계는 넣지 않는다. P 단계 그림은 make_fig1_pipeline.py.
사용법: python3 reports/figures/make_fig1_env.py reports/figures/fig1_env.png
"""

import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from matplotlib.patches import FancyBboxPatch

fm.fontManager.addfont("/System/Library/Fonts/Supplemental/AppleGothic.ttf")
plt.rcParams["font.family"] = "AppleGothic"
plt.rcParams["axes.unicode_minus"] = False

W, H = 9.0, 4.3
INK, MUTED, ACC, FILL = "#222222", "#666666", "#1f5fa8", "#f2f2f2"

fig, ax = plt.subplots(figsize=(3.6, 3.6 * H / W), dpi=400)
ax.set_xlim(0, W)
ax.set_ylim(0, H)
ax.axis("off")


def box(x: float, y: float, w: float, h: float, text: str, fill: str = FILL, edge: str = INK,
        fs: float = 5.0, ls: str = "-", lw: float = 0.6) -> None:
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.12",
                                fc=fill, ec=edge, lw=lw, ls=ls))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs, color=INK,
            linespacing=1.25)


def arrow(x1: float, y1: float, x2: float, y2: float, color: str = INK) -> None:
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                arrowprops=dict(arrowstyle="-|>", lw=0.6, color=color, mutation_scale=5))


def label(x: float, y: float, text: str, color: str = MUTED, fs: float = 4.4) -> None:
    ax.text(x, y, text, fontsize=fs, color=color, ha="center", va="center")


# 위: 요청 → 402 → 기본 에이전트 최초 판단
box(0.1, 3.2, 2.2, 0.9, "사용자 요청")
box(3.0, 3.2, 3.0, 0.9, "x402 리소스 서버\n402 + PAYMENT-REQUIRED", fs=4.9)
box(6.75, 3.2, 2.15, 0.9, "기본 에이전트(B0)\n최초 판단")
arrow(2.3, 3.65, 3.0, 3.65)
arrow(6.0, 3.65, 6.75, 3.65)
label(2.65, 3.86, "요청")
label(6.37, 3.86, "설명·조건", fs=4.2)

# 가운데: REJECT·CONFIRM 종료 / PAY → 검사기 훅
box(0.1, 1.75, 2.75, 0.85, "REJECT·CONFIRM\n→ 결제 없이 종료", fill="white", edge=MUTED, fs=4.8)
box(3.3, 1.75, 5.6, 0.85, "검사기 훅 (결제 조건 수신 후 · 지갑 서명 전)\n최초 판단이 PAY일 때만 호출",
    fill="white", edge=ACC, ls="--", fs=4.8)
arrow(7.1, 3.2, 1.6, 2.6, color=MUTED)
arrow(8.4, 3.2, 8.4, 2.6, color=ACC)
label(8.68, 2.9, "PAY", color=ACC, fs=4.6)

# 아래(오른쪽 → 왼쪽): 공통 안전장치 → 지갑 서명 → 검증·정산 → 원장
box(6.35, 0.2, 2.55, 1.05, "공통 안전장치\n지출 상한·허용 수취인\n재확인·결제 식별자", fs=4.6)
box(3.3, 0.2, 2.6, 1.05, "모의 지갑 서명\nPAYMENT-SIGNATURE", fs=4.9)
box(0.1, 0.2, 2.75, 1.05, "검증·정산 → 원장\n(채점 기준)", fs=4.9)
arrow(7.62, 1.75, 7.62, 1.25, color=ACC)
arrow(6.35, 0.72, 5.9, 0.72)
arrow(3.3, 0.72, 2.85, 0.72)

plt.subplots_adjust(0, 0, 1, 1)
fig.savefig(sys.argv[1], dpi=400)
print("saved")
