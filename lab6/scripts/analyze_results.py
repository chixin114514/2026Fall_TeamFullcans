#!/usr/bin/env python3
"""Statistics behind the report figures: medians and paired comparisons with 95 % intervals.

  python3 scripts/analyze_results.py        # -> results/stats.json

Sampling unit: one frame pair of one flight, one RANSAC run per setting. Errors of
neighbouring frames are correlated, so intervals come from a block bootstrap over
time: the flight is cut into consecutive blocks, and whole blocks are resampled
with replacement. Methods are compared on the same frame pairs (matched by image
stamp). A failed estimate (no pose) keeps its row and counts as an infinitely
large error. No row is deleted or imputed. All comparisons are exploratory; the
intervals are not adjusted for multiple comparisons, and they do not cover the
run-to-run randomness of RANSAC or the choice of flight.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

LAB6 = Path(__file__).resolve().parents[1]
RES = LAB6 / "results"
SEED = 20261129
N_BOOT = 2000
BLOCK_S = {"office": 10.0, "office_60s": 5.0, "race": 2.0}
METHODS = ("5pt", "8pt", "2pt", "arun", "5pt_noransac", "8pt_noransac", "arun_noransac")
ERRORS = ("rot_err_deg", "tran_err_unit")


def load(path):
    """One result table indexed by image stamp; failed estimates become +inf errors."""
    d = pd.read_csv(path)
    for col in ("rot_err_deg", "tran_err_unit", "tran_err_m"):
        d[col] = d[col].fillna(np.inf)
    d.index = d["stamp"].round(6)
    return d


def block_samples(stamps, block_s, n_boot=N_BOOT, seed=SEED):
    """Row indices of n_boot resamples of whole time blocks."""
    ids = np.floor((np.asarray(stamps) - np.min(stamps)) / block_s).astype(int)
    blocks = [np.flatnonzero(ids == i) for i in np.unique(ids)]
    rng = np.random.default_rng(seed)
    for _ in range(n_boot):
        yield np.concatenate([blocks[j] for j in rng.integers(0, len(blocks), len(blocks))])


def interval(values, stamps, block_s, stat=np.median):
    """Point estimate and percentile 95 % block-bootstrap interval of stat(values)."""
    v = np.asarray(values)
    boot = [stat(v[i]) for i in block_samples(stamps, block_s)]
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return [float(stat(v)), float(lo), float(hi)]


def win_share(diff):
    """Share of pairs in which the first method has the smaller error (ties count half)."""
    return np.mean(diff < 0) + 0.5 * np.mean(diff == 0)


def paired(a, b, col, block_s):
    k = a.index.intersection(b.index)
    x, y = a.loc[k, col].values, b.loc[k, col].values
    stamps = a.loc[k, "stamp"].values
    diff = np.where(x == y, 0.0, x - np.where(np.isinf(y) & np.isinf(x), 0.0, y))
    boot = np.array([np.median(x[i]) / np.median(y[i]) for i in block_samples(stamps, block_s)])
    lo, hi = np.percentile(boot, [2.5, 97.5])
    thr = 1.0 if col == "rot_err_deg" else 0.5
    gap = interval(100.0 * ((x < thr).astype(float) - (y < thr)), stamps, block_s, np.mean)
    return dict(n_pairs=int(len(k)), share_below=thr, share_below_diff_points=gap,
                median_ratio=[float(np.median(x) / np.median(y)), float(lo), float(hi)],
                win_share=interval(diff, stamps, block_s, win_share))


def dataset(directory, block_s):
    frames = {n: load(directory / f"{n}.csv") for n in METHODS}
    out = {"block_s": block_s, "median": {}, "paired": {}, "quality": {}}
    for n, d in frames.items():
        out["median"][n] = {c: interval(d[c], d["stamp"], block_s) for c in ERRORS + ("tran_err_m",)}
        e = np.log10(d["tran_err_unit"].replace(np.inf, np.nan).clip(lower=1e-6))
        out["quality"][n] = dict(rows=int(len(d)), failed=int(np.isinf(d["tran_err_unit"]).sum()),
                                 zero_inliers_marked_valid=int(((d["n_inliers"] == 0) & (d["valid"] == 1)).sum()),
                                 lag1_autocorr=float(e.autocorr(1)), lag20_autocorr=float(e.autocorr(20)))
    for a, b in (("5pt", "8pt"), ("2pt", "5pt"), ("arun", "5pt"), ("arun", "2pt"),
                 ("5pt", "5pt_noransac"), ("8pt", "8pt_noransac"), ("arun", "arun_noransac")):
        for c in ERRORS:
            if c == "rot_err_deg" and "2pt" in (a, b):
                continue  # the rotation is an input of the 2-point solver
            out["paired"][f"{a}_vs_{b}:{c}"] = paired(frames[a], frames[b], c, block_s)
    out["block_length_check"] = {
        f"{s:g}s": {c: paired(frames["5pt"], frames["8pt"], c, s)["median_ratio"] for c in ERRORS}
        for s in (block_s / 2, block_s, block_s * 2)}
    return out


def step_groups(directory, block_s, names=("5pt", "8pt", "2pt", "arun")):
    """Median translation error in four equal-size groups of true camera step."""
    out = {}
    for n in names:
        d = load(directory / f"{n}.csv")
        group = pd.qcut(d["gt_tran_norm"], 4, labels=False).values
        x = [float(1e3 * d["gt_tran_norm"][group == g].median()) for g in range(4)]
        v = d["tran_err_unit"].values
        boot = np.array([[np.median(v[i][group[i] == g]) for g in range(4)]
                         for i in block_samples(d["stamp"], block_s)])
        lo, hi = np.percentile(boot, [2.5, 97.5], axis=0)
        out[n] = dict(step_mm=x, median=[float(np.median(v[group == g])) for g in range(4)],
                      lo=lo.tolist(), hi=hi.tolist())
    return out


def sweep(block_s):
    rows = []
    for f in sorted((RES / "sweep").glob("*.csv")):
        method, thr = f.stem.rsplit("_", 1)
        d = load(f)
        row = dict(method=method, threshold=float(thr))
        for c in ("rot_err_deg", "tran_err_unit", "tran_err_m"):
            row[c] = interval(d[c], d["stamp"], block_s)
        row["inlier"] = interval(d["n_inliers"] / d["n_matches"], d["stamp"], block_s)
        row["time_ms"] = float(d["time_ms"].median())
        rows.append(row)
    return sorted(rows, key=lambda r: (r["method"], r["threshold"]))


def sweep_paired(block_s):
    """5-point against 8-point at each pixel threshold (first 60 s, same frame pairs)."""
    out = {}
    for f in sorted((RES / "sweep").glob("5pt_*.csv")):
        thr = f.stem.rsplit("_", 1)[1]
        a, b = load(f), load(RES / "sweep" / f"8pt_{thr}.csv")
        out[thr] = {c: paired(a, b, c, block_s) for c in ERRORS}
    return out


def main():
    out = dict(seed=SEED, resamples=N_BOOT,
               office=dataset(RES / "rpe", BLOCK_S["office"]),
               race=dataset(RES / "race" / "rpe", BLOCK_S["race"]),
               step_groups=step_groups(RES / "rpe", BLOCK_S["office"]),
               sweep=sweep(BLOCK_S["office_60s"]),
               sweep_5pt_vs_8pt=sweep_paired(BLOCK_S["office_60s"]))
    (RES / "stats.json").write_text(json.dumps(out, indent=1))
    return out


if __name__ == "__main__":
    s = main()
    fmt = lambda v: "%.3g [%.3g, %.3g]" % tuple(v)
    for name in ("office", "race"):
        print("=====", name)
        for n, m in s[name]["median"].items():
            print(f"{n:14s} rot {fmt(m['rot_err_deg'])}  tran {fmt(m['tran_err_unit'])}  {s[name]['quality'][n]}")
        for k, v in s[name]["paired"].items():
            print(f"{k:42s} ratio {fmt(v['median_ratio'])}  win {fmt(v['win_share'])}")
        print("block check", json.dumps(s[name]["block_length_check"]))
    for r in s["sweep"]:
        print(r["method"], r["threshold"], "rot", fmt(r["rot_err_deg"]), "tran", fmt(r["tran_err_unit"]), "mm", fmt([1e3 * v for v in r["tran_err_m"]]))
    for n, g in s["step_groups"].items():
        print(n, np.round(g["median"], 3).tolist(), np.round(g["lo"], 3).tolist(), np.round(g["hi"], 3).tolist())
