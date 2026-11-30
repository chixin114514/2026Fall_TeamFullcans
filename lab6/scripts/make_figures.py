#!/usr/bin/env python3
"""Build every report figure from results/ and print the numbers used in the report.

  python3 scripts/make_figures.py       # runs scripts/analyze_results.py first

Figures show medians with 95 % block-bootstrap intervals, or rolling medians with
the middle half of the frame pairs as a band; definitions in analyze_results.py.
No row is dropped or imputed. A failed estimate never counts as below an error
value and is marked with a cross in the time plots.

Inputs : results/rpe/<method>.csv         (scripts/run_experiments.py)
         results/sweep/<method>_<px>.csv  (scripts/run_experiments.py --sweep)
         results/screenshots/*.png      (scripts/run_screenshots.sh, run_match_images.sh)
Outputs: report/figures/*.pdf and run_*.jpg, results/summary.json,
         results/figqa/ (PNG previews, panel-alignment, text and collision audits)
"""
import json
import subprocess
import sys
from pathlib import Path

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from PIL import Image  # noqa: E402

sys.dont_write_bytecode = True
import analyze_results as ar  # noqa: E402

LAB6 = Path(__file__).resolve().parents[1]
RES = LAB6 / "results"
FIG = LAB6 / "report" / "figures"
QA = RES / "figqa"
# Optional QA helpers (nature-figure skill); figures are produced without them.
SKILL = Path.home() / ".claude/skills/nature-figure/scripts"
# The collision audit needs PyMuPDF: python3 -m venv .build/venv-figqa &&
# .build/venv-figqa/bin/python -m pip install "pymupdf<1.25"
AUDIT_PY = LAB6 / ".build" / "venv-figqa" / "bin" / "python"
sys.path.insert(0, str(SKILL))
try:
    from audit_panel_alignment import require_matplotlib_panel_alignment
except ImportError:  # pragma: no cover
    require_matplotlib_panel_alignment = None

MM = 1 / 25.4
WIDTH = 166 * MM  # text width of the report
mpl.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans", "sans-serif"],
    "pdf.fonttype": 42, "svg.fonttype": "none",
    "font.size": 7, "axes.titlesize": 7, "axes.labelsize": 7, "legend.fontsize": 6.5,
    "xtick.labelsize": 6.5, "ytick.labelsize": 6.5,
    "axes.spines.right": False, "axes.spines.top": False, "axes.linewidth": 0.6,
    "xtick.major.width": 0.6, "ytick.major.width": 0.6,
    "xtick.major.size": 2.5, "ytick.major.size": 2.5,
    "legend.frameon": False, "lines.linewidth": 0.8,
})

# One family for the essential-matrix solvers (blue), black for the 2-point solver
# that uses the known rotation, red for the 3D-3D solver; no-RANSAC runs in grey.
METHODS = {
    "5pt": dict(label="5-point Nistér", color="#0F4D92"),
    "8pt": dict(label="8-point Longuet-Higgins", color="#7FA7D6"),
    "2pt": dict(label="2-point (known R)", color="#272727"),
    "arun": dict(label="3-point Arun (3D–3D)", color="#B64342"),
    "5pt_noransac": dict(label="5-point, no RANSAC", color="#9E9E9E"),
    "8pt_noransac": dict(label="8-point, no RANSAC", color="#C9C9C9"),
    "arun_noransac": dict(label="Arun, no RANSAC", color="#E9A6A1"),
}
SMOOTH_S = 2.0  # centred rolling median window for the time plots, in seconds


def plain_log(ax, which="xy", subs=(1.0, 2.0, 5.0)):
    """Log axis with decimal tick labels (no mathtext exponents, which render at 0.7x size)."""
    fmt = mpl.ticker.FuncFormatter(lambda v, _: f"{v:g}")
    for name in which:
        axis = ax.xaxis if name == "x" else ax.yaxis
        axis.set_major_locator(mpl.ticker.LogLocator(base=10, subs=subs))
        axis.set_major_formatter(fmt)
        axis.set_minor_locator(mpl.ticker.LogLocator(base=10, subs=np.arange(2, 10)))
        axis.set_minor_formatter(mpl.ticker.NullFormatter())


def panel_label(ax, s, dx=30):
    """Bold panel letter at a fixed distance (points) from the top-left axes corner."""
    ax.annotate(s, xy=(0, 1), xycoords="axes fraction", xytext=(-dx, 2),
                textcoords="offset points", fontsize=8, fontweight="bold", va="bottom", ha="left")


# The audit scripts use Python 3.9 type aliases; this loader makes them run on 3.8.
PY38_LOADER = (
    "import sys, re; path = sys.argv.pop(1); src = open(path).read(); "
    "src = re.sub(r'(?m)^(\\w+ = )tuple\\[', r'\\1Tuple[', src); "
    "src = 'from __future__ import annotations\\nfrom typing import Tuple\\n' + "
    "src.replace('from __future__ import annotations\\n', ''); "
    "sys.argv[0] = path; exec(compile(src, path, 'exec'), "
    "{'__name__': '__main__', '__file__': path})")


def save(fig, name):
    FIG.mkdir(parents=True, exist_ok=True)
    QA.mkdir(parents=True, exist_ok=True)
    fig.canvas.draw()
    if require_matplotlib_panel_alignment is not None:
        require_matplotlib_panel_alignment(
            fig, json_out=str(QA / f"{name}.alignment.json"),
            overlay_svg=str(QA / f"{name}.alignment.svg"),
            tolerance_pt=1.5, gutter_tolerance_pt=1.5, strict=True)
    pdf = FIG / f"{name}.pdf"
    fig.savefig(pdf, bbox_inches="tight", pad_inches=0.02)
    fig.savefig(QA / f"{name}.png", dpi=300, bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)
    verdicts = []
    for script, python, extra in (
            ("audit_pdf_text.py", sys.executable, []),
            ("audit_figure_collisions.py", str(AUDIT_PY) if AUDIT_PY.exists() else sys.executable,
             ["--json-out", str(QA / f"{name}.collision-audit.json")])):
        if (SKILL / script).exists():
            loader = ["-c", PY38_LOADER] if script == "audit_figure_collisions.py" else []
            r = subprocess.run([python, "-B", *loader, str(SKILL / script), str(pdf), *extra],
                               capture_output=True, text=True)
            lines = [line for line in (r.stdout + r.stderr).splitlines() if line.strip()]
            verdict = next((line for line in lines if "verdict" in line.lower()), (lines or ["?"])[-1])
            verdicts.append(f"{script[6:-3]}: {verdict.strip()} (exit {r.returncode})")
    print(f"→ {pdf.relative_to(LAB6)}  " + " | ".join(verdicts))


def time_axis(frames):
    t0 = min(d["stamp"].min() for d in frames.values())
    for d in frames.values():
        d["t"] = d["stamp"] - t0


def rolling(d, values, q):
    """Centred rolling quantile over SMOOTH_S seconds; failed estimates are skipped."""
    s = pd.Series(np.where(np.isfinite(values), values, np.nan),
                  index=pd.to_timedelta(d["t"].values, unit="s"))
    return s.rolling(f"{int(SMOOTH_S * 1000)}ms", center=True, min_periods=1).quantile(q).values


def band(ax, d, values, color, label=None, floor=1e-6):
    """Rolling median line with the 25th-75th percentile band."""
    lo, mid, hi = (np.maximum(rolling(d, values, q), floor) for q in (0.25, 0.5, 0.75))
    ax.fill_between(d["t"], lo, hi, color=color, alpha=0.18, lw=0, rasterized=True)
    ax.plot(d["t"], mid, color=color, lw=0.8, label=label)


def fig_time(frames, panels, name, height, legend_names):
    """Stacked time series. panels: (column, y label, methods, scale, log axis)."""
    fig, axes = plt.subplots(len(panels), 1, figsize=(WIDTH, height * MM), sharex=True, squeeze=False,
                             gridspec_kw=dict(height_ratios=[0.55 if not p[4] else 1 for p in panels]))
    axes = axes[:, 0]
    for ax, (col, ylabel, names, scale, log) in zip(axes, panels):
        failed = []
        for n in names:
            d, color = frames[n], METHODS[n]["color"]
            if col == "gt_tran_norm":
                color = "#4D4D4D"
            y = d[col].values * scale
            band(ax, d, y, color, METHODS[n]["label"], floor=1e-3 if col == "rot_err_deg" else 1e-6)
            failed += [(t, color) for t in d["t"][~np.isfinite(y)]]
        for t, color in failed:
            ax.plot(t, 0.96, "x", color=color, ms=4, mew=1, transform=ax.get_xaxis_transform())
        if log:
            ax.set_yscale("log")
            plain_log(ax, "y", subs=(1.0,))
        else:
            ax.set_ylim(0, None)
        ax.set_ylabel(ylabel)
        ax.grid(axis="y", which="major", lw=0.3, color="#E3E3E3")
    axes[-1].set_xlabel("Time (s)")
    axes[0].set_xlim(0, max(d["t"].max() for d in frames.values()))
    fig.subplots_adjust(left=0.085, right=0.99, top=0.925, bottom=0.095, hspace=0.16)
    handles = [mpl.lines.Line2D([], [], color=METHODS[n]["color"], lw=1.4, label=METHODS[n]["label"])
               for n in legend_names]
    fig.legend(handles=handles, loc="upper center", ncol=len(handles), bbox_to_anchor=(0.54, 1.0))
    for ax, letter in zip(axes, "abc"):
        panel_label(ax, letter, dx=36)
    fig.align_ylabels(axes)
    save(fig, name)


def fig_summary(stats, name, height=105):
    """a, b: median errors with 95 % intervals. c: paired ratios of medians (RANSAC runs)."""
    rows = ["5pt", "8pt", "2pt", "arun", "5pt_noransac", "8pt_noransac", "arun_noransac"]
    ypos = np.array([0, 1, 2, 3, 4.5, 5.5, 6.5])
    pairs = [("5pt", "8pt"), ("2pt", "5pt"), ("arun", "5pt"), ("arun", "2pt")]
    short = {"5pt": "5-point", "8pt": "8-point", "2pt": "2-point", "arun": "Arun"}
    fig = plt.figure(figsize=(WIDTH, height * MM))
    gs = fig.add_gridspec(2, 2, height_ratios=[1.5, 1], left=0.19, right=0.985, top=0.955,
                          bottom=0.095, hspace=0.46, wspace=0.12)
    ax_r, ax_c = fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[1, :])
    ax_t = fig.add_subplot(gs[0, 1], sharey=ax_r)
    for ax, col, xlabel in ((ax_r, "rot_err_deg", "Median rotation error (deg)"),
                            (ax_t, "tran_err_unit", "Median translation-direction error")):
        for n, y in zip(rows, ypos):
            if n == "2pt" and col == "rot_err_deg":
                ax.text(0.03, y, "rotation is given", transform=ax.get_yaxis_transform(),
                        va="center", ha="left", fontsize=6, color="#4D4D4D")
                continue
            v, lo, hi = stats["median"][n][col]
            color = METHODS[n.replace("_noransac", "")]["color"]
            ax.errorbar(v, y, xerr=[[v - lo], [hi - v]], fmt="o", ms=3.6, color=color,
                        mfc="white" if "noransac" in n else color, elinewidth=1, capsize=2)
        ax.set_xscale("log")
        plain_log(ax, "x", subs=(1.0,) if col == "rot_err_deg" else (1.0, 2.0, 5.0))
        ax.set_xlabel(xlabel)
        ax.axhline(3.75, color="#BDBDBD", lw=0.6)
    meds = [v for n in rows for v in stats["median"][n]["tran_err_unit"]]
    ax_t.set_xlim(min(meds) / 1.3, max(meds) * 1.3)
    meds = [v for n in rows if n != "2pt" for v in stats["median"][n]["rot_err_deg"]]
    ax_r.set_xlim(min(meds) / 3 if min(meds) < 0.1 else min(meds) / 1.5, max(meds) * 1.5)
    ax_r.set_yticks(ypos)
    ax_r.set_yticklabels([short[n.replace("_noransac", "")] + (", no RANSAC" if "noransac" in n else "")
                          for n in rows])
    ax_r.set_ylim(7.1, -0.6)
    ax_t.tick_params(labelleft=False)
    ends = []
    for i, (a, b) in enumerate(pairs):
        for col, marker, off, label in (("rot_err_deg", "o", -0.16, "Rotation"),
                                        ("tran_err_unit", "s", 0.16, "Translation direction")):
            key = f"{a}_vs_{b}:{col}"
            if key not in stats["paired"]:
                continue
            v, lo, hi = stats["paired"][key]["median_ratio"]
            ends += [lo, hi]
            color = "#272727" if marker == "o" else "#B07A2A"
            ax_c.errorbar(v, i + off, xerr=[[v - lo], [hi - v]], fmt=marker, ms=3.4, color=color,
                          elinewidth=1, capsize=2, label=label if i == 0 else None)
    ax_c.axvline(1.0, color="#767676", lw=0.8, ls="--")
    ax_c.set_xscale("log")
    ticks = [t for t in (0.2, 0.3, 0.5, 0.7, 1, 1.5, 2, 3) if min(ends) / 1.15 < t < max(ends) * 1.15]
    ax_c.set_xlim(min(ends) / 1.15, max(ends) * 1.15)
    ax_c.set_xticks(ticks)
    ax_c.get_xaxis().set_major_formatter(mpl.ticker.FormatStrFormatter("%g"))
    ax_c.xaxis.set_minor_locator(mpl.ticker.NullLocator())
    ax_c.set_yticks(range(len(pairs)))
    ax_c.set_yticklabels([f"{short[a]} / {short[b]}" for a, b in pairs])
    ax_c.set_ylim(len(pairs) - 0.4, -0.6)
    ax_c.set_xlabel("Ratio of median errors on the same frame pairs (below 1: first method is better)")
    ax_c.grid(axis="x", lw=0.3, color="#E3E3E3")
    ax_c.legend(loc="lower left", bbox_to_anchor=(0.0, 1.0), ncol=2, borderaxespad=0.1)
    for ax, letter, dx in ((ax_r, "a", 82), (ax_t, "b", 9), (ax_c, "c", 82)):
        panel_label(ax, letter, dx=dx)
    save(fig, name)


def fig_cdf(frames, name):
    fig, axes = plt.subplots(1, 2, figsize=(WIDTH, 68 * MM))
    for n in METHODS:
        d, base = frames[n], n.replace("_noransac", "")
        kw = dict(color=METHODS[base]["color"], lw=1.0, ls="--" if "noransac" in n else "-",
                  label=METHODS[n]["label"], where="post")
        for ax, col in zip(axes, ("rot_err_deg", "tran_err_unit")):
            if n == "2pt" and col == "rot_err_deg":
                continue  # rotation is given to the 2-point solver
            x = np.sort(d[col].values)  # failed estimates sort last and are never drawn
            y = np.arange(1, len(x) + 1) / len(x)
            keep = np.isfinite(x) & (x >= 1e-3)  # the axis starts at 1e-3; shares count every row
            ax.step(x[keep], y[keep], **kw)
    axes[0].set_xlabel("Rotation error (deg)")
    axes[1].set_xlabel("Translation-direction error (unit vectors)")
    for ax in axes:
        ax.set_xscale("log")
        plain_log(ax, "x", subs=(1.0,))
        ax.set_ylim(-0.025, 1.025)
        ax.grid(which="major", lw=0.3, color="#E3E3E3")
    axes[0].set_xlim(1e-3, 300)
    axes[1].set_xlim(1e-3, 2.5)
    axes[0].set_ylabel("Share of frame pairs below the error")
    axes[0].axvline(1.0, color="#767676", lw=0.6, ls=":")
    for v in (0.1, 0.5):
        axes[1].axvline(v, color="#767676", lw=0.6, ls=":")
    fig.subplots_adjust(left=0.075, right=0.985, top=0.8, bottom=0.14, wspace=0.14)
    handles, labels = axes[1].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=4, bbox_to_anchor=(0.53, 1.0))
    panel_label(axes[0], "a", dx=30)
    panel_label(axes[1], "b", dx=16)
    save(fig, name)


def errorbars(ax, x, triples, **kw):
    t = np.asarray(triples)
    ax.errorbar(x, t[:, 0], yerr=[t[:, 0] - t[:, 1], t[:, 2] - t[:, 0]], marker="o", ms=2.8,
                lw=1.0, elinewidth=0.8, capsize=1.8, **kw)


def threshold_axis(ax, ticks, label):
    ax.set_xscale("log")
    ax.set_xlabel(label)
    ax.set_xticks(ticks)
    ax.get_xaxis().set_major_formatter(mpl.ticker.FormatStrFormatter("%g"))
    ax.xaxis.set_minor_locator(mpl.ticker.NullLocator())
    ax.grid(which="major", lw=0.3, color="#E3E3E3")


def fig_sweep(rows, name):
    fig, axes = plt.subplots(1, 3, figsize=(WIDTH, 58 * MM))
    for method, jitter in (("5pt", 0.965), ("8pt", 1.035), ("2pt", 1.0)):
        g = [r for r in rows if r["method"] == method]
        x = np.array([r["threshold"] for r in g]) * jitter
        kw = dict(color=METHODS[method]["color"], label=METHODS[method]["label"])
        errorbars(axes[0], x, [r["tran_err_unit"] for r in g], **kw)
        if method != "2pt":
            errorbars(axes[1], x, [r["rot_err_deg"] for r in g], **kw)
        errorbars(axes[2], x, 100 * np.array([r["inlier"] for r in g]), **kw)
    for ax, ylabel in zip(axes, ("Translation error", "Rotation error (deg)", "Inlier ratio (%)")):
        ax.set_ylabel(ylabel)
        threshold_axis(ax, [0.1, 0.2, 0.3, 0.5, 1], "RANSAC threshold (px)")
    for ax in axes[:2]:
        ax.set_yscale("log")
        plain_log(ax, "y")
    fig.subplots_adjust(left=0.08, right=0.99, top=0.84, bottom=0.17, wspace=0.34)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=3, bbox_to_anchor=(0.53, 1.0))
    for ax, letter in zip(axes, "abc"):
        panel_label(ax, letter, dx=30)
    save(fig, name)


def fig_sweep3d(rows, name):
    """Arun: medians and inlier ratio against the 3D inlier threshold (first 60 s)."""
    g = [r for r in rows if r["method"] == "arun"]
    x = 100 * np.array([r["threshold"] for r in g])
    fig, axes = plt.subplots(1, 3, figsize=(WIDTH, 50 * MM))
    for ax, key, scale, ylabel in zip(axes, ("rot_err_deg", "tran_err_m", "inlier"), (1, 1e3, 100),
                                      ("Rotation error (deg)", "Translation error (mm)", "Inlier ratio (%)")):
        errorbars(ax, x, scale * np.array([r[key] for r in g]), color=METHODS["arun"]["color"])
        ax.set_ylabel(ylabel)
        ax.set_ylim(0, None)
        threshold_axis(ax, x, "RANSAC threshold (cm)")
    fig.subplots_adjust(left=0.08, right=0.99, top=0.92, bottom=0.2, wspace=0.34)
    for ax, letter in zip(axes, "abc"):
        panel_label(ax, letter, dx=30)
    save(fig, name)


def fig_step(groups, name):
    """Median translation-direction error in four equal-size groups of true camera step."""
    fig, ax = plt.subplots(figsize=(125 * MM, 64 * MM))
    for n, g in groups.items():
        errorbars(ax, g["step_mm"], np.column_stack([g["median"], g["lo"], g["hi"]]),
                  color=METHODS[n]["color"], label=METHODS[n]["label"])
    ax.set_yscale("log")
    plain_log(ax, "y")
    ax.set_xlabel("Median camera step in the group (mm)")
    ax.set_ylabel("Median translation-direction error")
    ax.grid(which="major", lw=0.3, color="#E3E3E3")
    fig.subplots_adjust(left=0.13, right=0.69, top=0.97, bottom=0.16)
    ax.legend(loc="center left", bbox_to_anchor=(1.02, 0.5))
    save(fig, name)


def stats(d):
    rot, tu, tm = d["rot_err_deg"], d["tran_err_unit"], d["tran_err_m"]
    return dict(
        frames=int(len(d)), valid=float(d["valid"].mean()),
        rot_med_deg=float(rot.median()), rot_p90_deg=float(rot.quantile(0.9)),
        rot_lt1deg=float((rot < 1).mean()), rot_lt01deg=float((rot < 0.1).mean()),
        tu_med=float(tu.median()), tu_p90=float(tu.quantile(0.9)),
        tu_lt05=float((tu < 0.5).mean()), tu_lt01=float((tu < 0.1).mean()),
        tm_med_mm=float(1e3 * tm.median()),
        gt_step_med_mm=float(1e3 * d["gt_tran_norm"].median()),
        matches_med=float(d["n_matches"].median()),
        inlier_ratio_med=float((d["n_inliers"] / d["n_matches"]).median()),
        time_ms_med=float(d["time_ms"].median()),
    )


def run_images():
    """Crop the screenshots of the real runs into report/figures/run_*.jpg."""
    shots = RES / "screenshots"

    def put(src, name, box=None, width=None):
        im = Image.open(shots / f"{src}.png").convert("RGB")
        if box:
            im = im.crop(box)
        if width and im.width > width:
            im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        im.save(FIG / f"run_{name}.jpg", quality=90)
        print(f"→ report/figures/run_{name}.jpg")

    put("d4_5pt_ransac", "rviz_window")
    view = (660, 150, 1880, 985)  # 3D view of the RViz window (office)
    for src, name in (("d4_8pt_ransac", "office_8pt"), ("d4_2pt_ransac", "office_2pt"),
                      ("d5_arun_ransac", "office_arun"), ("d4_5pt_no_ransac", "office_noransac")):
        put(src, name, view)
    put("bonus_race_5pt", "race_rviz", (505, 63, 1905, 985))
    # match images: drop the 35 px caption band burnt in by the node
    for frame in ("0150", "0600"):
        put(f"match_office_1px_frame{frame}", f"match_{frame}", (0, 35, 1440, 480))
        put(f"match_office_0.1px_frame{frame}", f"match_{frame}_strict", (720, 35, 1440, 480))
    put("match_race_1px_frame0120", "match_race", (720, 35, 1440, 480))  # RANSAC half


def main():
    s = ar.main()  # results/stats.json
    summary = {}
    office = {n: ar.load(RES / "rpe" / f"{n}.csv") for n in METHODS}
    time_axis(office)
    summary.update({n: stats(d) for n, d in office.items()})
    d2 = ["5pt", "8pt", "2pt"]
    fig_summary(s["office"], "d4_d5_summary")
    fig_time(office, [("gt_tran_norm", "Step (mm)", ["5pt"], 1e3, False),
                      ("rot_err_deg", "Rotation error (deg)", ["5pt", "8pt"], 1.0, True),
                      ("tran_err_unit", "Translation error", d2, 1.0, True)],
             "d4_rpe_time", 112, d2)
    arun = ["arun", "arun_noransac"]
    fig_time(office, [("rot_err_deg", "Rotation error (deg)", arun, 1.0, True),
                      ("tran_err_m", "Translation error (mm)", arun, 1e3, True)],
             "d5_arun_rpe_time", 82, arun)
    fig_cdf(office, "d4_d5_error_cdf")
    fig_step(s["step_groups"], "d4_d5_step_size")
    fig_sweep(s["sweep"], "d4_threshold_sweep")
    fig_sweep3d(s["sweep"], "d5_threshold_sweep")

    race = {n: ar.load(RES / "race" / "rpe" / f"{n}.csv") for n in METHODS}
    time_axis(race)
    summary["_race"] = {n: stats(d) for n, d in race.items()}
    d4 = ["5pt", "8pt", "2pt", "arun"]
    fig_time(race, [("gt_tran_norm", "Step (cm)", ["5pt"], 1e2, False),
                    ("rot_err_deg", "Rotation error (deg)", ["5pt", "8pt", "arun"], 1.0, True),
                    ("tran_err_unit", "Translation error", d4, 1.0, True)],
             "bonus_race_rpe", 94, d4)
    fig_summary(s["race"], "bonus_race_summary", height=94)
    run_images()

    (RES / "summary.json").write_text(json.dumps(summary, indent=2))
    cols = ["frames", "rot_med_deg", "rot_lt1deg", "tu_med", "tu_lt05", "tu_lt01", "tm_med_mm",
            "inlier_ratio_med", "time_ms_med"]
    print(pd.DataFrame({k: v for k, v in summary.items() if not k.startswith("_")}).T[cols]
          .to_string(float_format="%.4g"))
    print("race:")
    print(pd.DataFrame(summary["_race"]).T[cols].to_string(float_format="%.4g"))


if __name__ == "__main__":
    main()
