import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from matplotlib.patches import FancyBboxPatch

fm.fontManager.addfont("/System/Library/Fonts/Supplemental/AppleGothic.ttf")
plt.rcParams["font.family"] = "AppleGothic"
plt.rcParams["axes.unicode_minus"] = False

W, H = 9.0, 7.6
fig, ax = plt.subplots(figsize=(3.6, 3.04), dpi=400)
ax.set_xlim(0, W); ax.set_ylim(0, H); ax.axis("off")
INK, MUTED, ACC, FILL, PFILL = "#222222", "#666666", "#1f5fa8", "#f2f2f2", "#e8f0fa"

def box(x, y, w, h, text, fill=FILL, edge=INK, fs=5.6, bold=False, lw=0.6, ls="-"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.12",
                                fc=fill, ec=edge, lw=lw, ls=ls))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs,
            color=INK, fontweight="bold" if bold else "normal", linespacing=1.25)

def arrow(x1, y1, x2, y2, label=None, color=INK, lx=0.0, ly=0.0, fs=4.8):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                arrowprops=dict(arrowstyle="-|>", lw=0.6, color=color, mutation_scale=5))
    if label:
        ax.text((x1 + x2) / 2 + lx, (y1 + y2) / 2 + ly, label, fontsize=fs, color=color,
                ha="center", va="center")

# top row: request -> resource server (402) -> agent initial decision
box(0.1, 6.45, 2.2, 0.9, "사용자 요청")
box(3.0, 6.45, 3.0, 0.9, "x402 리소스 서버\n402 + PAYMENT-REQUIRED", fs=5.2)
box(6.75, 6.45, 2.15, 0.9, "기본 에이전트\n최초 판단")
arrow(2.3, 6.9, 3.0, 6.9)
arrow(6.0, 6.9, 6.75, 6.9)
ax.text(2.65, 7.1, "요청", fontsize=4.6, color=MUTED, ha="center")
ax.text(6.37, 7.1, "설명·조건", fontsize=4.2, color=MUTED, ha="center")

# REJECT / CONFIRM exit
arrow(8.4, 6.45, 8.4, 5.85, color=MUTED)
box(6.75, 5.05, 2.15, 0.8, "REJECT·CONFIRM\n→ 결제 없이 종료", fill="white", edge=MUTED, fs=4.8)

# PAY -> checker hook (P)
arrow(7.1, 6.45, 5.7, 5.92, color=ACC)
ax.text(6.55, 6.38, "PAY", fontsize=4.8, color=ACC, ha="center", va="center")
ax.add_patch(FancyBboxPatch((0.1, 1.95), 6.4, 3.95, boxstyle="round,pad=0.02,rounding_size=0.15",
                            fc=PFILL, ec=ACC, lw=0.8))
ax.text(0.3, 5.62, "검사기 훅 (결제 조건 수신 후 · 지갑 서명 전) — 제안 방법 P",
        fontsize=5.1, color=ACC, va="center")
steps = [
    ("① 요구 추출", "요청만 입력\n대상·기간·범위·유형·갱신"),
    ("② 근거 추출", "설명만 입력\n제공 주장 + 인용문"),
    ("③ 인용 확인·판정", "인용 실재(코드 확인)\n지지·반박·미확인"),
    ("④ 구매 사유 대조", "최초 판단의 사유가\n근거로 뒷받침되는가"),
]
xs = [0.3, 3.35]; ys = [3.95, 2.2]
for i, (title, sub) in enumerate(steps):
    x, y = xs[i % 2], ys[i // 2]
    box(x, y, 2.95, 1.45, f"{title}\n{sub}", fill="white", edge=ACC, fs=5.0)
arrow(3.25, 4.67, 3.35, 4.67, color=ACC)
arrow(4.82, 3.95, 1.78, 3.65, color=ACC)
arrow(3.25, 2.92, 3.35, 2.92, color=ACC)
box(6.75, 2.2, 2.15, 2.15, "⑤ 결정\n반박 → REJECT\n미확인 → CONFIRM\n모두 지지 → PAY", fill="white", edge=ACC, fs=5.0)
arrow(6.3, 2.92, 6.75, 2.92, color=ACC)

# bottom (right -> left): safeguards -> sign -> settle/ledger
box(6.35, 0.2, 2.55, 1.15, "공통 안전장치\n지출 상한·허용 수취인\n재확인·결제 식별자", fs=4.7)
box(3.3, 0.2, 2.6, 1.15, "지갑 서명\nPAYMENT-SIGNATURE", fs=5.0)
box(0.1, 0.2, 2.75, 1.15, "검증·정산 → 원장\n(채점 기준)", fs=5.0)
arrow(7.82, 2.2, 7.82, 1.35, color=ACC)
ax.text(8.12, 1.78, "PAY", fontsize=4.8, color=ACC, ha="center", va="center")
arrow(6.35, 0.78, 5.9, 0.78)
arrow(3.3, 0.78, 2.85, 0.78)
plt.subplots_adjust(0, 0, 1, 1)
fig.savefig(sys.argv[1], dpi=400)
print("saved")
