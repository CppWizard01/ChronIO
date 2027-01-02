"""Plot UART RX eye diagram from uart_eye.csv."""

from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

TPER_RX, NOM_S = 60, 30
HERE = Path(__file__).resolve().parent
CSV_PATH = HERE / "uart_eye.csv"
OUT_PNG = HERE / "uart_eye.png"

INK, MUTED, ACCENT, PASS_GREEN = "#1F2430", "#6B7280", "#2E3B2A", "#4E8F2E"
CMAP = LinearSegmentedColormap.from_list(
    "pista_jump",
    [
        (0.000, "#F6F4EC"), (0.380, "#E8EDD4"), (0.720, "#D1E2B0"),
        (0.978, "#B6D085"), (0.979, PASS_GREEN), (1.000, PASS_GREEN),
    ],
    N=512,
)

d = np.genfromtxt(CSV_PATH, delimiter=",", names=True)
xs, xi = np.unique(d["tper_tx"].astype(int), return_inverse=True)
ys, yi = np.unique(d["sample_offset_s"].astype(int), return_inverse=True)
z_plot = np.zeros((len(ys), len(xs)))
z_plot[yi, xi] = np.where(d["all_pass"] == 1, 1.0, np.minimum(d["bit_acc"], 0.9845))

# Theoretical 8N1 bounds (only bit 0 and bit 7 constrain the eye)
t_fine = np.linspace(xs.min() - 0.5, xs.max() + 0.5, 800)
dt = t_fine - TPER_RX
lo = np.maximum(dt, 8 * dt)
hi = np.minimum(dt, 8 * dt) + (t_fine - 1.0)
ok = lo <= hi
t_poly = np.r_[t_fine[ok], t_fine[ok][::-1], t_fine[ok][0]]
s_poly = np.r_[lo[ok], hi[ok][::-1], lo[ok][0]]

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
im = ax.imshow(z_plot, origin="lower", aspect="auto", cmap=CMAP, vmin=0.3, vmax=1.0, extent=extent, interpolation="nearest")

ax.plot(t_poly, s_poly, color=ACCENT, lw=1.2, ls=(0, (4, 2)), solid_joinstyle="round")
ax.scatter([TPER_RX], [NOM_S], s=38, color="white", edgecolor=INK, linewidths=1.0, zorder=5)

ax.legend(
    handles=[
        Patch(facecolor=PASS_GREEN, edgecolor=ACCENT, linewidth=0.5, label="Error-free (8/8 bytes)"),
        Line2D([], [], color=ACCENT, lw=1.2, ls=(0, (4, 2)), label="Theoretical 8N1 bound"),
        Line2D([], [], marker="o", ls="none", ms=5.8, mfc="white", mec=INK, mew=1.0, label="Nominal (60, 30)"),
    ],
    loc="lower right", frameon=True, facecolor="white", edgecolor="#D1D5DB",
    framealpha=0.96, borderpad=0.5, labelspacing=0.4, handlelength=1.6, fontsize=8.5,
)

ax.set(xlim=extent[:2], ylim=extent[2:], xticks=np.arange(45, xs.max() + 1, 5), yticks=np.arange(0, ys.max() + 1, 10))
ax.set_xlabel("TX bit period (clocks)", labelpad=6)
ax.set_ylabel("RX sample offset (clocks)", labelpad=6)
ax.tick_params(length=3, width=0.7)

top = ax.secondary_xaxis("top", functions=(
    lambda t: (TPER_RX / np.where(t == 0, 1e-9, t) - 1.0) * 100.0,
    lambda e: TPER_RX / (1.0 + e / 100.0),
))
top.set_xlabel("TX baud error (%)", labelpad=6, color=MUTED, fontsize=9)
top.set_xticks([20, 10, 0, -10, -20])
top.tick_params(length=3, width=0.7, labelsize=8.5)
top.spines["top"].set_color(INK)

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
