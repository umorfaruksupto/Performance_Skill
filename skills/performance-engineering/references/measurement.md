# Measurement guide

Read the section that matches what you are measuring. The aim is a comparison you would defend to a skeptical reviewer: same workload, enough samples, spread reported, noise controlled.

## Contents
1. Principles
2. Controlling noise
3. Local benchmarks (A/B)
4. Statistics that matter
5. Load and throughput testing
6. Field / production metrics
7. Frontend lab measurement
8. Memory measurement
9. Deterministic proxies when timing is unreliable
10. Tool quick reference by ecosystem

---

## 1. Principles

- **Measure the thing the user experiences first**, then drill into components. A component that got 40% faster can leave end-to-end time unchanged.
- **Same workload, same environment, same build mode** for before and after. Record: commit, build flags, runtime version, hardware/instance type, dataset size, concurrency, cache state.
- **Warm vs cold is a choice, not an accident.** Decide which matters (first request after deploy? steady state?) and measure that deliberately. JITs (JVM, V8, .NET, PyPy) need warmup iterations; caches (OS page cache, DB buffer pool, CDN, HTTP) change results by orders of magnitude.
- **Repeat.** One run is an anecdote. Aim for ≥10 samples for coarse end-to-end timings, ≥30 when the expected effect is under ~10%.
- **Interleave A and B** (ABABAB…) rather than running all A then all B, so drift (thermal throttling, background jobs, noisy neighbours) hits both equally. `scripts/bench.py` does this.
- **Keep raw samples**, not only summaries, so the comparison can be re-analysed.

## 2. Controlling noise

Before trusting a small difference:

- Close or pause heavy background processes; on laptops, plug in power and disable low-power mode.
- Linux: check `nproc`, `uptime` load average; optionally pin with `taskset -c 2`, set governor `performance` if you own the machine. Don't change system settings on shared machines.
- Containers/CI runners and cloud VMs are noisy (shared CPU, burst credits). Use more samples, or compare deterministic counts instead.
- Disable debug logging, profilers, and coverage instrumentation in timed runs (but measure with them separately if that's the real environment).
- Check variability: if the coefficient of variation (stdev/mean) exceeds ~5–10%, find the noise source or increase samples before concluding anything.
- Dead-code elimination and constant folding can make microbenchmarks measure nothing. Consume results (`black_box`, `Blackhole`, `benchmark.pedantic`, return the value).

## 3. Local benchmarks (A/B)

Prefer, in order: the project's existing benchmark suite → a standard harness for the ecosystem (table in §10) → `hyperfine` for CLI commands → bundled scripts.

Bundled scripts (stdlib-only Python 3.8+):

```bash
# Interleaved A/B with warmup; saves raw samples and prints a comparison
python scripts/bench.py --a "git -C ../baseline-wt run-thing" --b "./run-thing" \
    --runs 30 --warmup 3 --out /tmp/bench

# Compare any two sample files (one number per line, or CSV/JSON column)
python scripts/compare.py /tmp/bench/a.txt /tmp/bench/b.txt --unit ms
python scripts/compare.py before.csv after.csv --column duration_ms --metric p95
```

`compare.py` exits 0 and prints a verdict of `IMPROVED`, `REGRESSED`, or `INCONCLUSIVE` based on whether the bootstrap confidence interval for the change excludes zero and exceeds the `--min-effect` threshold (default 2%).

Getting a clean baseline without disturbing the user's working tree:

```bash
git worktree add ../perf-baseline <base-commit>   # separate checkout, local edits untouched
# build/run baseline in ../perf-baseline, candidate in the current tree
git worktree remove ../perf-baseline               # when done
```

For regressions across many commits: `git bisect start <bad> <good>` then `git bisect run ./perf-check.sh`, where the script exits non-zero when the metric exceeds a threshold (use a median of several runs inside the script to avoid noisy bisects).

## 4. Statistics that matter

- **Report the median and a spread** (IQR, or min/max for small n), plus p95/p99 for latency distributions. Latency is almost always right-skewed; the mean is pulled by outliers and hides the tail.
- **Percentiles need enough samples:** p99 from 50 samples is essentially the max. Rough minimum: n ≥ 10 / (1 − percentile) → p95 needs ≥200, p99 needs ≥1000 for a stable estimate.
- **Confidence interval for the difference** is more useful than a p-value. `compare.py` uses a bootstrap on the chosen statistic (median by default), which makes no normality assumption.
- **Practical significance:** a statistically real 0.5% change is usually not worth complexity. State the minimum effect you care about up front.
- **Don't average percentiles** across hosts or time windows; merge the raw data or histograms instead.
- **Multiple comparisons:** when trying many variants, some will look better by chance. Re-run the winner fresh before claiming it.
- **Bimodal distributions** (two humps) mean two code paths (cache hit/miss, GC/no-GC, fast/slow shard). Split them instead of summarizing them together.

## 5. Load and throughput testing

Only against systems you are authorized to load — local, ephemeral, or a dedicated staging environment. Never point a load generator at production or third-party APIs without explicit permission; paid APIs can incur real costs.

- **Open vs closed model.** Closed-loop tools (fixed N virtual users waiting for responses — classic `ab`, default JMeter/Locust) slow their own request rate when the server slows, hiding latency. Use an open model with a fixed arrival rate for latency-under-load questions: `k6` with `constant-arrival-rate`, `vegeta attack -rate`, `wrk2 -R`.
- **Coordinated omission:** if the tool doesn't account for requests that *should* have been sent during a stall, reported tail latencies are wildly optimistic. wrk2, vegeta, and k6 arrival-rate executors handle this; plain wrk/ab do not.
- **Find the knee:** step the arrival rate up (e.g., 25%, 50%, 75%, 100%, 125% of expected peak) and plot p50/p99 and error rate per step. The knee where p99 explodes is the capacity; Little's law (concurrency = throughput × latency) helps sanity-check pool and worker sizes.
- **Watch the server, not just the client:** CPU, memory, GC, connection pool usage, DB connections, queue depth, saturation of the load generator itself (if the generator is at 100% CPU, you measured the generator).
- **Soak tests** (constant load for 30–120 min) reveal leaks, pool exhaustion, log/disk growth, and cache churn that short tests miss.
- **Realistic data:** an empty DB or 10-row tables make every query fast. Use production-like volumes and distributions (with synthetic or anonymised data).

Example k6 open-model scenario:

```js
export const options = {
  scenarios: { steady: { executor: 'constant-arrival-rate', rate: 200, timeUnit: '1s',
                         duration: '3m', preAllocatedVUs: 100, maxVUs: 500 } },
  thresholds: { http_req_duration: ['p(95)<300', 'p(99)<800'], http_req_failed: ['rate<0.01'] },
};
```

## 6. Field / production metrics

Lab results show potential; field data shows reality. When telemetry exists (APM, RUM, logs, OpenTelemetry, CloudWatch/Datadog/Grafana/Sentry/New Relic, CrUX), use it to:

- Pick the highest-impact operations: rank by `p95 latency × request count` (total user-time lost), not by worst single latency.
- Segment: by endpoint, tenant, region, device class, app version, payload size. Regressions often hide in one segment.
- Compare equal windows (same weekday/hour) before vs after a deploy; account for traffic mix changes.
- For Core Web Vitals, use the 75th percentile of real users (the threshold Google uses): LCP ≤ 2.5 s, INP ≤ 200 ms, CLS ≤ 0.1. Lab tools cannot measure INP faithfully; use RUM or CrUX.
- Read-only queries against observability tools are fine; don't change alerting, sampling, or retention without being asked.

## 7. Frontend lab measurement

- Lighthouse / PageSpeed (`npx lighthouse <url> --preset=desktop|--form-factor=mobile --throttling-method=simulate --output=json`), run ≥5 times and take the median; single Lighthouse scores vary by several points.
- Chrome DevTools Performance panel with CPU throttling (4×–6×) and network throttling to approximate mid-range mobile.
- WebPageTest for filmstrips, waterfall, and repeat-view behaviour.
- Bundle analysis: `source-map-explorer`, `webpack-bundle-analyzer`, `vite-bundle-visualizer`, `next build` output; measure gzip/brotli size, not raw.
- Measure production builds served the way production serves them (compression, HTTP/2/3, CDN caching).

## 8. Memory measurement

- Distinguish: **leak** (unbounded growth per operation), **bloat** (high but stable), **churn** (allocation rate causing GC pressure), and **fragmentation** (RSS high while heap is small).
- Growth test: run the operation N times, force GC where possible, record heap/RSS at intervals. Steady growth per iteration = leak; plateau = cache or pool warmup.
- Compare heap snapshots/dumps at two points and diff retained objects by type and retainer path.
- Peak RSS: `/usr/bin/time -v <cmd>` (Linux, "Maximum resident set size") or `/usr/bin/time -l` (macOS).
- Report allocations/op alongside time/op for hot paths; reducing allocation often reduces tail latency through fewer GC pauses.

## 9. Deterministic proxies when timing is unreliable

When the environment is too noisy or unavailable, count something that causes the latency:

| Proxy | How to get it |
|---|---|
| DB queries per request | ORM query logging, `django-debug-toolbar`/`assertNumQueries`, Rails `ActiveSupport::Notifications`, Hibernate statistics, `pg_stat_statements` delta |
| Rows scanned / buffers read | `EXPLAIN (ANALYZE, BUFFERS)` |
| Network round trips, bytes | HAR file, DevTools network, `curl -w` timings, proxy logs |
| Allocations | `-benchmem`, `tracemalloc`, JFR, dotnet-counters, DHAT |
| Instructions / cache misses | `perf stat -e instructions,cache-misses`, `valgrind --tool=cachegrind` (very stable across runs) |
| LLM tokens / calls | provider usage fields in responses, tracing tools |
| Bundle bytes | build output, `gzip -c file | wc -c` |

These support narrow claims ("51 → 2 queries") that remain true regardless of noise. Say explicitly that end-to-end impact is inferred, not measured.

## 10. Tool quick reference by ecosystem

| Ecosystem | Benchmark | CPU profile | Memory |
|---|---|---|---|
| Python | `pytest-benchmark`, `pyperf`, `timeit` | `py-spy record -o prof.svg -- python app.py`, `cProfile` + `snakeviz`, `scalene` | `tracemalloc`, `memray`, `scalene` |
| Node / JS | `tinybench`, `vitest bench`, `benchmark.js` | `node --cpu-prof`, `0x`, `clinic flame` | `--heapsnapshot-signal`, DevTools heap snapshots, `clinic heapprofiler` |
| Go | `go test -bench . -benchmem -count 10` + `benchstat` | `pprof` (`-cpuprofile`, `net/http/pprof`) | `pprof -alloc_space / -inuse_space` |
| Java / Kotlin | JMH | async-profiler, JFR + JMC | JFR, heap dump + Eclipse MAT |
| .NET | BenchmarkDotNet | `dotnet-trace`, PerfView | `dotnet-counters`, `dotnet-gcdump` |
| Rust | `criterion`, `divan` | `cargo flamegraph`, `perf` | `dhat`, `heaptrack` |
| C / C++ | Google Benchmark | `perf record -g` + flamegraph, VTune | `heaptrack`, `valgrind massif` |
| Ruby | `benchmark-ips` | `stackprof`, `rbspy` | `memory_profiler`, `derailed_benchmarks` |
| PHP | `phpbench` | Xdebug profiler, Blackfire, SPX | Blackfire |
| SQL | `EXPLAIN (ANALYZE, BUFFERS)`, `pg_stat_statements`, MySQL `EXPLAIN ANALYZE`, slow query log | — | — |
| HTTP / CLI | `hyperfine`, `k6`, `vegeta`, `wrk2`, `oha` | — | — |
| Browser | Lighthouse, WebPageTest, DevTools Performance | DevTools | DevTools Memory |

Sampling profilers (py-spy, async-profiler, perf, pprof) have low overhead and are safe for realistic loads; instrumenting/tracing profilers (cProfile, Xdebug) distort timings of small functions — use them to find call counts, not precise durations.
