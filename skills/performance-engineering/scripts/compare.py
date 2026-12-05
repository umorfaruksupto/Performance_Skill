#!/usr/bin/env python3
"""Compare two sets of performance samples (baseline A vs candidate B).

Standard library only. Reports n, mean, median, stdev, CV, p90/p95/p99, IQR
for each side, then a bootstrap confidence interval for the relative change
in the chosen statistic and a verdict.

Lower is better by default (latency, bytes, memory). Use --higher-is-better
for throughput-style metrics.

Input formats (auto-detected per file):
  * plain text: one number per line (blank lines and '#' comments ignored)
  * CSV: requires --column NAME
  * JSON: a list of numbers, a list of objects (requires --column), or
    {"samples": [...]}

Exit code: 0 always for a completed comparison (the verdict is in the
output), 2 for usage/input errors. Use --fail-on-regression to exit 1 when
the verdict is REGRESSED (handy in CI).

Examples:
  python compare.py a.txt b.txt --unit ms
  python compare.py before.csv after.csv --column duration_ms --metric p95
  python compare.py a.json b.json --higher-is-better --unit req/s --json
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import statistics
import sys
from typing import List, Optional, Sequence


def load_samples(path: str, column: Optional[str]) -> List[float]:
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    stripped = text.lstrip()
    values: List[float] = []
    if stripped.startswith("[") or stripped.startswith("{"):
        data = json.loads(text)
        if isinstance(data, dict):
            data = data.get("samples", data.get(column) if column else None)
            if data is None:
                raise ValueError(f"{path}: JSON object needs a 'samples' key or --column")
        for item in data:
            if isinstance(item, dict):
                if not column:
                    raise ValueError(f"{path}: list of objects requires --column")
                values.append(float(item[column]))
            else:
                values.append(float(item))
    elif column:
        reader = csv.DictReader(text.splitlines())
        if reader.fieldnames is None or column not in reader.fieldnames:
            raise ValueError(f"{path}: column '{column}' not found in CSV header")
        for row in reader:
            cell = (row.get(column) or "").strip()
            if cell:
                values.append(float(cell))
    else:
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                values.append(float(line.split(",")[0]))
    values = [v for v in values if math.isfinite(v)]
    if len(values) < 2:
        raise ValueError(f"{path}: need at least 2 numeric samples, got {len(values)}")
    return values


def percentile(sorted_vals: Sequence[float], q: float) -> float:
    """Linear-interpolated percentile, q in [0, 100]."""
    if not sorted_vals:
        return float("nan")
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * q / 100.0
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return sorted_vals[int(pos)]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def stat_fn(metric: str):
    if metric == "mean":
        return lambda xs: sum(xs) / len(xs)
    if metric == "median":
        return lambda xs: percentile(sorted(xs), 50)
    if metric.startswith("p") and metric[1:].replace(".", "", 1).isdigit():
        q = float(metric[1:])
        if not 0 < q < 100:
            raise ValueError("percentile metric must be between p0 and p100")
        return lambda xs: percentile(sorted(xs), q)
    raise ValueError(f"unknown metric '{metric}' (use mean, median, or pNN)")


def summarize(xs: Sequence[float]) -> dict:
    s = sorted(xs)
    mean = sum(s) / len(s)
    sd = statistics.stdev(s) if len(s) > 1 else 0.0
    return {
        "n": len(s),
        "mean": mean,
        "median": percentile(s, 50),
        "stdev": sd,
        "cv_pct": (sd / mean * 100.0) if mean else float("nan"),
        "min": s[0],
        "p25": percentile(s, 25),
        "p75": percentile(s, 75),
        "p90": percentile(s, 90),
        "p95": percentile(s, 95),
        "p99": percentile(s, 99),
        "max": s[-1],
    }


def bootstrap_rel_change(a, b, fn, iters, conf, seed):
    """CI for (stat(B) - stat(A)) / stat(A)."""
    rng = random.Random(seed)
    na, nb = len(a), len(b)
    diffs = []
    for _ in range(iters):
        ra = [a[rng.randrange(na)] for _ in range(na)]
        rb = [b[rng.randrange(nb)] for _ in range(nb)]
        sa = fn(ra)
        if sa == 0:
            continue
        diffs.append((fn(rb) - sa) / sa)
    if not diffs:
        return float("nan"), float("nan")
    diffs.sort()
    alpha = (1 - conf) / 2
    return percentile(diffs, alpha * 100), percentile(diffs, (1 - alpha) * 100)


def mann_whitney_p(a, b) -> float:
    """Two-sided Mann-Whitney U p-value via normal approximation with tie correction."""
    combined = sorted([(v, 0) for v in a] + [(v, 1) for v in b])
    ranks = [0.0] * len(combined)
    tie_term = 0.0
    i = 0
    while i < len(combined):
        j = i
        while j + 1 < len(combined) and combined[j + 1][0] == combined[i][0]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[k] = avg
        t = j - i + 1
        tie_term += t ** 3 - t
        i = j + 1
    n1, n2 = len(a), len(b)
    r1 = sum(r for r, (_, g) in zip(ranks, combined) if g == 0)
    u1 = r1 - n1 * (n1 + 1) / 2
    mu = n1 * n2 / 2
    n = n1 + n2
    var = n1 * n2 / 12 * ((n + 1) - tie_term / (n * (n - 1)))
    if var <= 0:
        return 1.0
    z = (abs(u1 - mu) - 0.5) / math.sqrt(var)
    return max(0.0, min(1.0, math.erfc(max(z, 0) / math.sqrt(2))))


def fmt(v: float, unit: str) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "nan"
    av = abs(v)
    s = f"{v:.4g}" if av < 1000 else f"{v:,.1f}"
    return f"{s} {unit}".rstrip()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("baseline", help="samples file for A (before)")
    ap.add_argument("candidate", help="samples file for B (after)")
    ap.add_argument("--column", help="column/key name for CSV or JSON objects")
    ap.add_argument("--metric", default="median", help="statistic to compare: median (default), mean, p90, p95, p99 ...")
    ap.add_argument("--unit", default="", help="unit label for display, e.g. ms, MB, req/s")
    ap.add_argument("--higher-is-better", action="store_true", help="treat larger values as better (throughput)")
    ap.add_argument("--min-effect", type=float, default=2.0, help="minimum relative change in %% to call a result (default 2)")
    ap.add_argument("--confidence", type=float, default=0.95, help="confidence level for the CI (default 0.95)")
    ap.add_argument("--iterations", type=int, default=5000, help="bootstrap resamples (default 5000)")
    ap.add_argument("--seed", type=int, default=12345, help="RNG seed for reproducible output")
    ap.add_argument("--json", action="store_true", help="print machine-readable JSON")
    ap.add_argument("--fail-on-regression", action="store_true", help="exit 1 when verdict is REGRESSED")
    args = ap.parse_args(argv)

    try:
        a = load_samples(args.baseline, args.column)
        b = load_samples(args.candidate, args.column)
        fn = stat_fn(args.metric)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    sa, sb = summarize(a), summarize(b)
    stat_a, stat_b = fn(a), fn(b)
    rel = (stat_b - stat_a) / stat_a if stat_a else float("nan")
    lo, hi = bootstrap_rel_change(a, b, fn, args.iterations, args.confidence, args.seed)
    p = mann_whitney_p(a, b)

    thr = args.min_effect / 100.0
    better_sign = 1 if args.higher_is_better else -1
    # Signed improvement interval: positive = better
    imp_lo, imp_hi = sorted((better_sign * lo, better_sign * hi))
    if imp_lo > thr:
        verdict = "IMPROVED"
    elif imp_hi < -thr:
        verdict = "REGRESSED"
    else:
        verdict = "INCONCLUSIVE"

    warnings = []
    for name, s in (("A", sa), ("B", sb)):
        if s["cv_pct"] > 10:
            warnings.append(f"{name} is noisy (CV {s['cv_pct']:.1f}%); add samples or reduce noise before trusting small effects")
        if s["n"] < 10:
            warnings.append(f"{name} has only {s['n']} samples; aim for >=10 (>=30 for effects under ~10%)")
    if args.metric.startswith("p"):
        q = float(args.metric[1:])
        need = math.ceil(10 / (1 - q / 100)) if q < 100 else None
        if need and min(sa["n"], sb["n"]) < need:
            warnings.append(f"{args.metric} needs roughly >={need} samples per side for a stable estimate")
    if verdict != "INCONCLUSIVE" and p > 0.05:
        warnings.append(f"Mann-Whitney p={p:.3f} disagrees with the CI; treat the verdict cautiously")

    result = {
        "metric": args.metric,
        "unit": args.unit,
        "lower_is_better": not args.higher_is_better,
        "baseline": sa,
        "candidate": sb,
        "stat_baseline": stat_a,
        "stat_candidate": stat_b,
        "relative_change_pct": rel * 100,
        "ci_pct": [lo * 100, hi * 100],
        "confidence": args.confidence,
        "mann_whitney_p": p,
        "min_effect_pct": args.min_effect,
        "verdict": verdict,
        "warnings": warnings,
    }

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        u = args.unit
        rows = ["n", "mean", "median", "stdev", "cv_pct", "min", "p25", "p75", "p90", "p95", "p99", "max"]
        print(f"{'':>8} {'A (baseline)':>16} {'B (candidate)':>16}")
        for r in rows:
            if r == "n":
                print(f"{r:>8} {sa[r]:>16d} {sb[r]:>16d}")
            elif r == "cv_pct":
                print(f"{'cv %':>8} {sa[r]:>16.2f} {sb[r]:>16.2f}")
            else:
                print(f"{r:>8} {fmt(sa[r], u):>16} {fmt(sb[r], u):>16}")
        print()
        direction = "higher is better" if args.higher_is_better else "lower is better"
        print(f"{args.metric}: {fmt(stat_a, u)} -> {fmt(stat_b, u)}  "
              f"change {rel * 100:+.2f}%  [{int(args.confidence * 100)}% CI {lo * 100:+.2f}% .. {hi * 100:+.2f}%]  ({direction})")
        print(f"Mann-Whitney U two-sided p = {p:.4f}; min effect = {args.min_effect}%")
        print(f"VERDICT: {verdict}")
        for w in warnings:
            print(f"warning: {w}")

    if args.fail_on_regression and verdict == "REGRESSED":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
