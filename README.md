# Performance Engineering — Agent Skill

An agent skill that makes coding agents diagnose, benchmark, and fix performance problems with measured evidence instead of guesswork: slow pages and endpoints, p95/p99 latency, N+1 and slow queries, memory leaks, throughput limits, queue backlog, Core Web Vitals, LLM latency and token cost, slow builds, and cold starts.

Works with Claude Code, Cursor, Codex, GitHub Copilot, Gemini CLI, OpenCode, Windsurf, and other agents that read the `SKILL.md` format.

## Install

```bash
npx skills add umorfaruksupto/Performance_Skill
```

Install globally (all projects):

```bash
npx skills add -g umorfaruksupto/Performance_Skill
```

## What it does

- **Measure first:** defines the user-facing operation, primary metric, and guardrails, then captures a reproducible baseline before editing.
- **Find the real bottleneck:** traces one slow operation across layers and separates queueing, CPU, I/O, transfer, and rendering.
- **Fix by leverage:** removes or batches work before reaching for caches, concurrency, or more hardware.
- **Verify honestly:** re-measures the same workload, checks the predicted mechanism and guardrails, and reports confidence intervals instead of single runs.
- **Clear reports:** ranked findings, before/after tables, trade-offs, and exact reproduction commands.

## Contents

```
skills/performance-engineering/
├── SKILL.md                    # workflow, fix-priority ladder, report template
├── references/
│   ├── measurement.md          # benchmarking stats, load testing, field metrics, tools per ecosystem
│   └── diagnosis.md            # playbooks for 13 layers (frontend, DB, memory, AI/LLM, CI, ...)
└── scripts/
    ├── bench.py                # interleaved A/B command timer (stdlib Python)
    └── compare.py              # bootstrap CI + verdict for two sample sets (stdlib Python)
```

The scripts need only Python 3.8+ and no packages:

```bash
python scripts/bench.py --a "./old-build" --b "./new-build" --runs 30 --warmup 3
python scripts/compare.py before.txt after.txt --unit ms --metric p95
```

## Example prompts

- "Our `/api/orders` endpoint got slow after last week's deploy. Find out why."
- "LCP on the product page is 4.1 s on mobile. Fix it."
- "The worker's memory keeps growing until it's OOM-killed."
- "Our chatbot takes 12 seconds to answer. Make it faster without hurting quality."

## License

MIT
