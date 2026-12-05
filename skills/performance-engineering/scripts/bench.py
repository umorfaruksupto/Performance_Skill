#!/usr/bin/env python3
"""Interleaved A/B wall-clock benchmark for two shell commands.

Standard library only. Runs warmups for both commands, then alternates
A, B, A, B ... (randomising the order within each pair to cancel ordering
effects), records wall-clock milliseconds, writes raw samples to
<out>/a.txt and <out>/b.txt, and prints a comparison via compare.py.

Any non-zero exit code aborts the run, because timing a failing command
measures the failure path, not the work.

Example:
  python bench.py --a "python old.py data.csv" --b "python new.py data.csv" \
      --runs 30 --warmup 3 --out /tmp/bench
  python bench.py --a "./app-v1 --input big.json" --b "./app-v2 --input big.json" \
      --prepare "sync" --runs 20

Use --prepare to run a command before every timed run (e.g. clearing a
cache directory) when measuring cold behaviour. --prepare is not timed.
Commands run through the shell; only pass commands you trust.
"""
from __future__ import annotations

import argparse
import os
import random
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def run(cmd: str, timeout: float, show: bool) -> float:
    out = None if show else subprocess.DEVNULL
    start = time.perf_counter()
    proc = subprocess.run(cmd, shell=True, stdout=out, stderr=subprocess.PIPE, timeout=timeout)
    elapsed = (time.perf_counter() - start) * 1000.0
    if proc.returncode != 0:
        err = proc.stderr.decode(errors="replace").strip()[-2000:]
        raise RuntimeError(f"command failed (exit {proc.returncode}): {cmd}\n{err}")
    return elapsed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--a", required=True, help="baseline command")
    ap.add_argument("--b", required=True, help="candidate command")
    ap.add_argument("--runs", type=int, default=20, help="timed runs per command (default 20)")
    ap.add_argument("--warmup", type=int, default=2, help="untimed warmup runs per command (default 2)")
    ap.add_argument("--prepare", help="command run (untimed) before every timed run")
    ap.add_argument("--timeout", type=float, default=600, help="per-run timeout in seconds (default 600)")
    ap.add_argument("--out", default="bench-results", help="directory for raw samples (default ./bench-results)")
    ap.add_argument("--seed", type=int, default=0, help="seed for pair-order randomisation")
    ap.add_argument("--show-output", action="store_true", help="show command stdout")
    ap.add_argument("--min-effect", type=float, default=2.0, help="passed to compare.py (percent)")
    args = ap.parse_args(argv)

    if args.runs < 2:
        print("error: --runs must be >= 2", file=sys.stderr)
        return 2

    os.makedirs(args.out, exist_ok=True)
    rng = random.Random(args.seed)
    cmds = {"a": args.a, "b": args.b}
    samples = {"a": [], "b": []}

    try:
        for i in range(args.warmup):
            for key in ("a", "b"):
                run(cmds[key], args.timeout, args.show_output)
        for i in range(args.runs):
            order = ["a", "b"]
            rng.shuffle(order)
            for key in order:
                if args.prepare:
                    subprocess.run(args.prepare, shell=True, check=True, stdout=subprocess.DEVNULL)
                samples[key].append(run(cmds[key], args.timeout, args.show_output))
            print(f"\rrun {i + 1}/{args.runs}", end="", file=sys.stderr, flush=True)
        print(file=sys.stderr)
    except (RuntimeError, subprocess.SubprocessError) as exc:
        print(f"\nerror: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\ninterrupted; saving partial samples", file=sys.stderr)

    paths = {}
    for key in ("a", "b"):
        paths[key] = os.path.join(args.out, f"{key}.txt")
        with open(paths[key], "w", encoding="utf-8") as fh:
            fh.write(f"# command: {cmds[key]}\n")
            fh.write("\n".join(f"{v:.3f}" for v in samples[key]) + "\n")
    print(f"samples written to {paths['a']} and {paths['b']}\n")

    if min(len(samples["a"]), len(samples["b"])) < 2:
        print("not enough samples to compare", file=sys.stderr)
        return 1

    sys.path.insert(0, HERE)
    import compare  # noqa: E402

    return compare.main([paths["a"], paths["b"], "--unit", "ms", "--min-effect", str(args.min_effect)])


if __name__ == "__main__":
    sys.exit(main())
