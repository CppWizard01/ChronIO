from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

HERE = Path(__file__).resolve().parent
CSV_PATH = HERE / "dpll_margin.csv"
OUT_PNG = HERE / "dpll_margin.png"

INK, MUTED, ACCENT, PASS_GREEN = "#1F2430", "#6B7280", "#2E3B2A", "#4E8F2E"
CMAP = LinearSegmentedColormap.from_list(
    "pista_jump",
    [
        (0.000, "#F6F4EC"), (0.380, "#E8EDD4"), (0.720, "#D1E2B0"),
        (0.978, "#B6D085"), (0.979, PASS_GREEN), (1.000, PASS_GREEN),
    ],
    N=512,
)

# 1. Load CSV directly into 2D grids
d = np.genfromtxt(CSV_PATH, delimiter=",", names=True)
xs, xi = np.unique(d["df_pct"], return_inverse=True)
ys, yi = np.unique(d["n_run"].astype(int), return_inverse=True)
z_pass = np.zeros((len(ys), len(xs)), dtype=int)
z_plot = np.zeros((len(ys), len(xs)))
z_pass[yi, xi] = d["all_pass"].astype(int)
z_plot[yi, xi] = np.where(d["all_pass"] == 1, 1.0, np.minimum(d["bit_acc"], 0.985))

# 2. Theory agreement & CAN/USB operating ranges
theory_ok = (xs[None, :] >= -50.0 / (ys[:, None] + 0.5)) & (xs[None, :] <= 50.0 / (ys[:, None] - 0.5))
print(f"Theory agreement vs all_pass (4/4 phases 60/60): {np.mean(theory_ok == (z_pass == 1)) * 100.0:.1f}%")
for n_chk, name in [(5, "CAN (5-bit)"), (6, "USB (6-bit)")]:
    ok_dfs = xs[z_pass[int(np.where(ys == n_chk)[0][0])] == 1]
    print(f"  {name}: measured pass {ok_dfs.min():+.1f}% .. {ok_dfs.max():+.1f}% "
          f"(theory {-50.0 / (n_chk + 0.5):+.2f}% .. {+50.0 / (n_chk - 0.5):+.2f}%)")

n_fine = np.linspace(ys.min() - 0.5, ys.max() + 0.5, 600)
df_hi = 50.0 / np.where(n_fine > 0.55, n_fine - 0.5, np.nan)
df_lo = -50.0 / (n_fine + 0.5)
extent = [xs.min() - 0.25, xs.max() + 0.25, ys.min() - 0.5, ys.max() + 0.5]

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
im = ax.imshow(z_plot, origin="lower", aspect="auto", cmap=CMAP, vmin=0.4, vmax=1.0, extent=extent, interpolation="nearest")

for curve in (df_hi, df_lo):
    m = (curve >= extent[0]) & (curve <= extent[1])
    ax.plot(curve[m], n_fine[m], color=ACCENT, lw=1.2, ls=(0, (4, 2)))

ax.plot([-1.58, 1.58], [5, 5], color="white", lw=1.2, zorder=4)
ax.plot([-1.50, 1.50], [6, 6], color="white", lw=1.2, zorder=4)
ax.scatter([0, 0], [5, 6], s=38, color="white", edgecolor=INK, linewidths=1.0, zorder=5)
ax.annotate("CAN (5-bit)", (0, 5), xytext=(0, -10), ha="center", va="top",
            textcoords="offset points", color="white", fontweight="medium", fontsize=8.5, zorder=5)
ax.annotate("USB (6-bit)", (0, 6), xytext=(0, 9), ha="center", va="bottom",
            textcoords="offset points", color="white", fontweight="medium", fontsize=8.5, zorder=5)

ax.legend(
    handles=[
        Patch(facecolor=PASS_GREEN, edgecolor=ACCENT, linewidth=0.5, label="Error-free (4/4 phases)"),
        Line2D([], [], color=ACCENT, lw=1.2, ls=(0, (4, 2)), label="Theoretical DPLL bound"),
        Line2D([], [], marker="o", ls="none", ms=5.8, mfc="white", mec=INK, mew=1.0, label="CAN / USB operating pts"),
    ],
    loc="upper right", frameon=True, facecolor="white", edgecolor="#D1D5DB",
    framealpha=0.96, borderpad=0.5, labelspacing=0.4, handlelength=1.6, fontsize=8.5,
)

ax.set(xlim=extent[:2], ylim=extent[2:], xticks=np.arange(-15, 16, 5), yticks=[1, 4, 8, 12, 16])
ax.set_xlabel("TX frequency offset Δf / f0 (%)", labelpad=6)
ax.set_ylabel("Edge-free run length (bits)", labelpad=6)
ax.tick_params(length=3, width=0.7)

cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.03, aspect=22)
cbar.set_label("Bit accuracy", labelpad=6)
cbar.set_ticks([0.4, 0.6, 0.8, 1.0])
cbar.outline.set_visible(False)
cbar.ax.tick_params(length=2, width=0.6, labelsize=8.5)

fig.tight_layout()
OUT_PNG.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(OUT_PNG, dpi=300, facecolor="white")
plt.close(fig)
print(f"Saved {OUT_PNG}")
