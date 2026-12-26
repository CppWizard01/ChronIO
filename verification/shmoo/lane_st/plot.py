from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

HERE = Path(__file__).resolve().parent
CSV_PATH = HERE / "lane_st.csv"
OUT_PNG = HERE / "lane_st.png"
LOAD_LABELS = ["Idle", "+L1 .AT", "+L1 .SER+CRC", "+L2–L3 bridge", "+Host SPI"]

INK, MUTED, ACCENT, PASS_GREEN, FAIL_CREAM = "#1F2430", "#6B7280", "#2E3B2A", "#4E8F2E", "#F6F4EC"
CMAP = LinearSegmentedColormap.from_list(
    "pista_jump",
    [
        (0.000, FAIL_CREAM), (0.380, "#E8EDD4"), (0.720, "#D1E2B0"),
        (0.978, "#B6D085"), (0.979, PASS_GREEN), (1.000, PASS_GREEN),
    ],
    N=512,
)

# 1. Load CSV directly into 2D grids
d = np.genfromtxt(CSV_PATH, delimiter=",", names=True)
xs, xi = np.unique(d["tper"].astype(int), return_inverse=True)
ys, yi = np.unique(d["load_level"].astype(int), return_inverse=True)
z_score = np.zeros((len(ys), len(xs)))
z_late = np.zeros((len(ys), len(xs)), dtype=int)
z_jit = np.zeros((len(ys), len(xs)), dtype=int)
z_score[yi, xi], z_late[yi, xi], z_jit[yi, xi] = d["score"], d["late"].astype(int), d["max_jitter"].astype(int)

# 2. Row-to-row invariance check for TPER >= 4
ge4 = xs >= 4
identical = (
    np.all(z_score[:, ge4] == 1.0) and np.all(z_late[:, ge4] == 0) and np.all(z_jit[:, ge4] == 0)
)
print(f"TPER >= 4: all 5 rows identical with score=1.0, LATE=0, jitter=0: {identical}")
print("TPER < 4 (1..3) summary:")
for c in np.flatnonzero(~ge4):
    print(f"  TPER={xs[c]}: late={z_late[:, c].tolist()}, "
          f"max_jitter={z_jit[:, c].tolist()}, score={np.round(z_score[:, c], 3).tolist()}")

# 3. Plot
plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Inter", "Helvetica Neue", "Arial", "DejaVu Sans"],
    "font.size": 10, "text.color": INK, "axes.labelcolor": INK,
    "axes.edgecolor": INK, "axes.linewidth": 0.8,
    "xtick.color": MUTED, "ytick.color": MUTED,
    "xtick.direction": "out", "ytick.direction": "out",
})

fig, ax = plt.subplots(figsize=(6.2, 4.6), dpi=300)
extent = [xs.min() - 0.5, xs.max() + 0.5, ys.min() - 0.5, ys.max() + 0.5]
im = ax.imshow(z_score, origin="lower", aspect="auto", cmap=CMAP, vmin=0.0, vmax=1.0, extent=extent, interpolation="nearest")

ax.axvline(3.5, color=ACCENT, lw=1.2, ls=(0, (4, 2)))

ax.legend(
    handles=[
        Patch(facecolor=PASS_GREEN, edgecolor=ACCENT, linewidth=0.5, label="LATE = 0, jitter = 0"),
        Patch(facecolor=FAIL_CREAM, edgecolor="#C7C2B4", linewidth=0.6, label="LATE = 1 (deadline miss)"),
        Line2D([], [], color=ACCENT, lw=1.2, ls=(0, (4, 2)), label="4-clk TDM limit (15 MHz)"),
    ],
    loc="lower right", frameon=True, facecolor="white", edgecolor="#D1D5DB",
    framealpha=0.96, borderpad=0.5, labelspacing=0.4, handlelength=1.6, fontsize=8.5,
)

ax.set(xlim=extent[:2], ylim=extent[2:], xticks=[1, 2, 4, 6, 8, 10, 12, 14, 16], yticks=ys)
ax.set_yticklabels([LOAD_LABELS[y] for y in ys], color=INK, fontsize=9)
ax.set_xlabel("Lane 0 target bit period TPER (clocks)", labelpad=6)
ax.set_ylabel("Background aggressor load", labelpad=6)
ax.tick_params(length=3, width=0.7)

top = ax.secondary_xaxis("top", functions=(
    lambda t: 60.0 / np.where(t == 0, 1e-9, t),
    lambda f: 60.0 / np.where(f == 0, 1e-9, f),
))
top.set_xlabel("Edge rate (MHz)", labelpad=6, color=MUTED, fontsize=9)
top.set_xticks([60, 30, 15, 10, 6, 4])
top.set_xticklabels(["60", "30", "15", "10", "6", "4"])
top.tick_params(length=3, width=0.7, labelsize=8.5)
top.spines["top"].set_color(INK)

cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.03, aspect=22)
cbar.set_label("Timing score", labelpad=6)
cbar.set_ticks([0.0, 0.25, 0.5, 0.75, 1.0])
cbar.outline.set_visible(False)
cbar.ax.tick_params(length=2, width=0.6, labelsize=8.5)

fig.tight_layout()
OUT_PNG.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(OUT_PNG, dpi=300, facecolor="white")
plt.close(fig)
print(f"Saved {OUT_PNG}")
