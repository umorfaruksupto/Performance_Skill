# Diagnostic playbook

Read only the section for the layer where the time or resource is going. Each section lists symptoms, the cheapest confirming observation, common causes ranked roughly by how often they turn out to be the culprit, and safe fixes with their trade-offs.

## Contents
1. Frontend and rendering
2. Network and delivery
3. Backend CPU and application code
4. Database
5. Caching
6. Concurrency, pools, and queues
7. Memory and garbage collection
8. Disk and file I/O
9. Distributed systems and external dependencies
10. AI / LLM latency and cost
11. Mobile apps
12. Build, test, and CI speed
13. Serverless and cold starts

---

## 1. Frontend and rendering

**Symptoms:** slow LCP, janky scrolling, poor INP, layout jumps, slow route changes, large JS bundles.

**Confirm cheaply:** DevTools Performance trace with 4× CPU throttle; Lighthouse "Diagnostics"; coverage tab (unused JS/CSS); React Profiler / Vue devtools for re-render counts.

**Common causes and fixes:**
- **LCP element discovered late** (hero image set via CSS/JS, lazy-loaded above the fold) → plain `<img>` in HTML with `fetchpriority="high"`, no `loading="lazy"` on it, correct `width`/`height`, modern format (AVIF/WebP) with `srcset`/`sizes`.
- **Render-blocking resources** → inline critical CSS, `defer`/`async` scripts, `font-display: swap` plus `preload` for the primary font; self-host fonts and subset them.
- **Too much JavaScript** → route-level code splitting, dynamic `import()` for heavy below-the-fold widgets, remove/replace heavy deps (moment → date-fns/Intl, lodash → per-function or native), tree-shake, check for duplicate package versions in the bundle.
- **Long tasks blocking input (INP)** → break work with `scheduler.yield()`/`setTimeout` chunks, move heavy compute to a Web Worker, debounce input handlers, avoid synchronous layout reads after writes (layout thrashing).
- **Excess re-renders** (React) → stabilise props (`useMemo`/`useCallback` only where profiler shows cost), split context, move state down, `React.memo` on expensive pure children, virtualise long lists (`react-window`, TanStack Virtual).
- **Client-side waterfalls** (component fetches after parent renders) → fetch in parallel at the route level, server components / SSR data loading, prefetch on hover/viewport.
- **CLS** → reserve space for images, ads, embeds, and late-loading content; avoid inserting content above existing content; use `transform` animations.
- **Hydration cost** → render less on the client, islands/partial hydration, defer non-interactive parts.

Guardrails: accessibility (focus order, alt text, reduced motion), SEO (content still server-rendered), visual parity.

## 2. Network and delivery

**Symptoms:** high TTFB, many sequential requests, large payloads, slow for distant users.

**Confirm cheaply:** HAR/waterfall; `curl -w "dns:%{time_namelookup} connect:%{time_connect} tls:%{time_appconnect} ttfb:%{time_starttransfer} total:%{time_total}\n" -o /dev/null -s <url>`.

**Common causes and fixes:**
- **Missing compression** → brotli/gzip for text responses (check `Content-Encoding`).
- **No or weak caching headers** → immutable hashed assets with `Cache-Control: public, max-age=31536000, immutable`; `ETag`/`stale-while-revalidate` for HTML/API where safe.
- **Chatty APIs** (N calls per screen) → aggregate endpoint, GraphQL/BFF batching, include related data, HTTP/2 multiplexing.
- **Over-fetching** → field selection, pagination, smaller JSON (drop nulls, avoid deep nesting), binary formats only if measured to matter.
- **Distance** → CDN for static and cacheable dynamic content; edge or regional deployment; `preconnect` to critical third-party origins.
- **Redirect chains, uncached DNS, TLS without session resumption** → remove hops, keep-alive and connection reuse.
- **Third-party scripts** (tag managers, chat widgets, A/B tools) → load after interaction or idle, audit which still earn their cost.

## 3. Backend CPU and application code

**Symptoms:** high CPU at moderate load, latency grows with input size, one endpoint slow even when DB is fast.

**Confirm cheaply:** a sampling profiler flame graph on the slow operation (py-spy, async-profiler, pprof, `perf`, `node --cpu-prof`). Look for the widest frames you own.

**Common causes and fixes:**
- **Accidental quadratic work** — nested loops over collections, `list.contains`/`in list` inside a loop, repeated string concatenation, `array.find` inside `map`, re-sorting inside a loop → hash maps/sets, build an index once, join strings with a builder.
- **Repeated expensive setup** — compiling regexes, creating HTTP/DB clients, loading config/models, parsing templates per request → hoist to module/startup scope, reuse.
- **Serialization overhead** — huge JSON encode/decode, ORM object hydration for thousands of rows → faster serializer (orjson, simdjson, Jackson afterburner), select only needed fields, return raw rows/dicts for read-only bulk paths.
- **Logging in hot paths** — string formatting at disabled levels, synchronous log I/O → lazy formatting, async appenders, sample high-volume logs.
- **Exceptions as control flow** in tight loops → explicit checks.
- **Interpreted-language hot loops** → vectorise (NumPy/pandas/Polars), push work into the DB, or move the kernel to a compiled extension only after the above.
- **Blocking calls in async runtimes** (sync DB driver or `time.sleep`/`fs.readFileSync`/CPU-heavy code in an event loop) → async driver, `run_in_executor`/worker threads, offload CPU work.

## 4. Database

**Symptoms:** latency tracks DB time in traces; slow query log entries; high DB CPU or I/O; latency grows with table size or page size.

**Confirm cheaply:** count queries per request; `EXPLAIN (ANALYZE, BUFFERS)` the slowest one with realistic parameters; `pg_stat_statements` / MySQL `performance_schema` sorted by `total_exec_time`. Run `EXPLAIN ANALYZE` only on read queries, or inside a rolled-back transaction, and never against production without permission.

**Common causes and fixes:**
- **N+1 queries** → eager loading (`select_related`/`prefetch_related`, `includes`, `JOIN FETCH`, `with`), or one `WHERE id IN (...)` batch (DataLoader pattern). Add a query-count assertion as a regression test.
- **Missing or unusable index** (Seq Scan on a large table with selective filter; sort spilling to disk) → composite index matching `WHERE` equality columns first, then range/`ORDER BY`. Check the index is usable: functions on the column (`LOWER(email)`), implicit casts, leading wildcards (`LIKE '%x'`), and `OR` across columns defeat it. Indexes cost write speed and storage; check write-heavy tables.
- **Creating indexes on large live tables** → `CREATE INDEX CONCURRENTLY` (Postgres) or online DDL; propose it as a migration; do not run it against a live database without explicit user approval.
- **`SELECT *` and wide rows** → select needed columns; covering indexes (`INCLUDE`) for hot reads.
- **OFFSET pagination on deep pages** → keyset/cursor pagination (`WHERE (created_at, id) < (...) ORDER BY ... LIMIT n`).
- **`COUNT(*)` on big tables for UI badges** → approximate counts, cached counters, or "more than N".
- **Bad plans from stale stats or parameter sniffing** → `ANALYZE`, check row-estimate vs actual mismatch in the plan, extended statistics for correlated columns.
- **Lock contention** (long transactions, hot rows, `SELECT ... FOR UPDATE` on shared rows) → shorten transactions, avoid I/O inside transactions, check `pg_locks`/`pg_stat_activity`, use `SKIP LOCKED` for job queues.
- **Connection churn or pool exhaustion** → pooled connections (PgBouncer, HikariCP, SQLAlchemy pool) sized to DB capacity, not to app thread count.
- **Row-by-row writes** → bulk insert/`COPY`, batched upserts, `executemany`.
- **Heavy aggregation on request path** → materialised views, summary tables updated incrementally, read replicas (mind replication lag for read-after-write).

## 5. Caching

Add a cache only after confirming the work is necessary and can't be made cheap. A cache trades correctness risk and memory for speed.

**Decide explicitly:** key (include tenant/user/locale/permissions where output depends on them — leaking another tenant's data through a cache key is a security bug), TTL and invalidation trigger, behaviour on miss under load, size bound and eviction policy, and what happens when the cache is down.

**Common problems:**
- **Low hit rate** → key too specific (includes timestamps, request IDs); measure hit ratio before and after.
- **Stampede / thundering herd** on expiry → request coalescing (single-flight), probabilistic early refresh, `stale-while-revalidate`, jittered TTLs.
- **Unbounded in-process caches** → memory growth; use LRU with a max size.
- **Cache hiding a regression** → benchmarks only on warm cache; always measure the miss path too.
- **Serialization cost of large cached objects** can exceed the original query cost; measure.

## 6. Concurrency, pools, and queues

**Symptoms:** latency jumps at moderate load while CPU is low; time spent "waiting" in traces before work starts; queue depth growing; timeouts under burst.

**Confirm cheaply:** compare span start time vs request arrival (queueing); pool metrics (active/idle/waiting); thread dumps or `asyncio` task dumps during the stall; queue age of oldest message.

**Common causes and fixes:**
- **Undersized or mismatched pools** (100 web workers sharing a 10-connection DB pool) → size by Little's law: pool ≈ throughput × time-held, bounded by downstream capacity. Bigger is not always better — excess DB connections reduce DB throughput.
- **Sequential independent I/O** → run concurrently (`asyncio.gather`, `Promise.all`, `errgroup`, `CompletableFuture.allOf`) with a concurrency limit and per-call timeouts; preserve error handling and cancellation.
- **Lock contention / global locks / GIL-bound CPU work in threads** → finer-grained locks, lock-free structures, process pools for CPU-bound Python, partition state.
- **Head-of-line blocking** (slow jobs starve fast ones) → separate queues/pools by priority or job class; bulkheads.
- **Queue backlog** → check consumer throughput vs arrival rate; batch processing; scale consumers only if the downstream can absorb it; add backpressure rather than unbounded buffering.
- **Retry storms** → exponential backoff with jitter, retry budgets, circuit breakers, idempotency keys.
- **Missing timeouts** → every network call needs a timeout below the caller's own deadline.

## 7. Memory and garbage collection

**Symptoms:** RSS growth over hours/days, OOM kills, periodic latency spikes aligned with GC, swap usage.

**Confirm cheaply:** growth test (see measurement guide §8); GC logs (`-Xlog:gc*`, `GODEBUG=gctrace=1`, `--trace-gc`, `gc.set_debug`); heap snapshot diff.

**Common causes and fixes:**
- **Unbounded collections** — caches, maps keyed by request/user ID, memoisation without bounds, event listener lists → bounds, weak references, explicit cleanup.
- **Listeners/subscriptions/timers never removed** (frontend components, Node emitters) → unsubscribe on unmount/close.
- **Closures retaining large objects**, global singletons accumulating state.
- **Loading whole files/result sets into memory** → stream/iterate, server-side cursors, chunked processing.
- **High allocation rate** → reuse buffers, object pools only where profiled, avoid boxing, preallocate slices/lists with known capacity.
- **GC tuning** only after reducing allocation: heap sizing (`-Xmx`, container-aware limits), `GOGC`/`GOMEMLIMIT`, Node `--max-old-space-size`, choice of collector (G1/ZGC for low pause).
- **Native memory/fragmentation** (RSS ≫ heap) → glibc arenas (`MALLOC_ARENA_MAX=2`), jemalloc, native library leaks.

## 8. Disk and file I/O

**Symptoms:** high iowait, slow startup, slow batch jobs, latency tied to log or temp-file activity.

**Confirm cheaply:** `iostat -x 1`, `pidstat -d`, `strace -c`/`strace -e trace=file` for syscall counts, profiler showing time in read/write/fsync.

**Fixes:** buffered I/O instead of tiny unbuffered writes; batch fsyncs where durability semantics allow (state the durability trade-off explicitly); avoid repeated stat/open of the same files; stream large files; move temp files to fast local disk; compress cold data; use memory mapping for large read-mostly files.

## 9. Distributed systems and external dependencies

**Symptoms:** latency dominated by calls to other services or third-party APIs; tail latency much worse than median; failures cascade.

**Confirm cheaply:** distributed trace of a slow request; per-dependency latency percentiles; compare critical path vs total span time.

**Fixes:**
- Shorten the **critical path**: parallelise independent calls, remove sequential hops, collapse chatty service-to-service calls into batched ones.
- **Tail amplification**: a request fanning out to N services is as slow as the slowest; hedged requests (send a backup after p95 elapses) for idempotent reads, tighter timeouts, fallbacks.
- **Third-party APIs** you can't speed up: cache responses where terms allow, move calls off the request path (webhooks, background sync), request batching endpoints, regional endpoints.
- **Serialization and payload size** between services.
- Report clearly when the remaining cost is outside the codebase's control.

## 10. AI / LLM latency and cost

**Symptoms:** slow chat/agent responses, high time-to-first-token (TTFT), long total generation time, high token cost, timeouts on long contexts.

**Measure separately:** queue/rate-limit wait, TTFT, tokens/second output, total output tokens, input tokens, number of sequential model calls, tool-call latency, retrieval latency. Most "slow AI" is too many sequential calls or too many output tokens, not slow models.

**Fixes, highest leverage first:**
- **Stream responses** so perceived latency is TTFT, not total time.
- **Fewer sequential calls**: merge prompt chains where quality holds, run independent calls in parallel, avoid agent loops for deterministic steps (do them in code).
- **Fewer output tokens**: ask for concise structured output, set `max_tokens` appropriately, avoid verbose reasoning formats when not needed. Output tokens dominate generation time.
- **Fewer/cached input tokens**: prompt caching for stable prefixes (system prompt, tool definitions, documents) — put stable content first and variable content last; trim retrieved context to what's relevant; summarise long histories.
- **Right-size the model**: route simple classification/extraction to a smaller, faster model; keep the large model for hard steps. Validate quality on an eval set before and after — this is the guardrail.
- **Retrieval latency**: embed once and cache, use ANN indexes (HNSW/IVF) with tuned parameters, filter before vector search, rerank only top-k.
- **Rate limits and retries**: backoff with jitter; batch APIs for non-interactive workloads (cheaper, higher latency).
- **Semantic/response caching** for repeated identical queries, keyed carefully (include model, prompt version, user permissions).

Never trade away safety filters, grounding, or eval quality for speed without making the trade-off explicit to the user.

## 11. Mobile apps

**Symptoms:** slow cold start, dropped frames, battery drain, large app size.

**Confirm cheaply:** Android Studio Profiler / Perfetto / Macrobenchmark; Xcode Instruments (Time Profiler, App Launch, Allocations); Flutter DevTools; React Native Flipper/Hermes profiler.

**Fixes:** defer non-critical initialisation off the startup path (lazy SDK init), baseline profiles (Android), avoid main-thread I/O and JSON parsing, list virtualisation and image downsampling/caching, reduce overdraw and layout depth, batch network calls, offline caching, shrink app with R8/ProGuard and asset compression.

## 12. Build, test, and CI speed

**Symptoms:** slow local builds, slow test suites, long CI pipelines.

**Confirm cheaply:** build tool timing output (`--profile` for Gradle, `--timings` for Cargo, `webpack --profile`, `tsc --extendedDiagnostics`, `pytest --durations=20`, Jest `--logHeapUsage`); CI step durations.

**Fixes:** cache dependencies and build outputs (keyed on lockfiles), incremental/remote build caches, parallelise tests (`pytest -n auto`, Jest workers, test sharding in CI), fix the slowest 10% of tests first (often sleeps, real network calls, per-test DB recreation → transactions with rollback, fakes), skip unaffected work (path filters, affected-project detection in monorepos), faster tools where drop-in (esbuild/swc for transpilation, `uv` for Python installs) after confirming compatibility.

## 13. Serverless and cold starts

**Symptoms:** first request after idle is slow; latency spikes during scale-out.

**Confirm cheaply:** platform init duration metrics (e.g., Lambda `Init Duration`), compare first vs subsequent invocations.

**Fixes:** smaller deployment package and fewer/lazier imports, initialise clients outside the handler and reuse across invocations, avoid VPC attachment unless needed (or use platform improvements), more memory (also raises CPU on many platforms — measure cost per invocation), recommend provisioned concurrency / min instances for latency-critical paths (state the standing cost; the user applies it), lighter runtimes for hot paths.
