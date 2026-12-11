# AgentTrust

An agent reliability platform that answers two questions: **did the agent do it
right** (verify track) and **are the tools it uses safe** (audit track). Both
tracks share one task format, one result store and one report.

> Status: phase 0 (shared core) done; verify track M1 done with placeholder tasks.
> No run with a real model yet, so there are no benchmark results to show. This README will
> only ever report numbers that were actually measured.

## Quick start

```bash
pip install -e ".[dev]"
pytest -q                               # core tests
agenttrust run --track fake             # demo track, no API key, zero cost
agenttrust report --tracks fake         # -> results/report.html

# verify track: self-check the benchmark with reference agents (no key needed)
agenttrust run --track verify --opt agent=oracle   # must pass all normal tasks
agenttrust run --track verify --opt agent=noop     # must fail all tasks

# real run (needs ANTHROPIC_API_KEY and config/prices.yaml)
agenttrust run --track verify --opt agent=mini --provider anthropic --model <model-id>
```

Commands:

| Command | What it does |
|---|---|
| `agenttrust run --track verify\|audit\|fake [--items PATH]` | run one track |
| `agenttrust run --all` | run verify then audit on `benchmark/` |
| `agenttrust scan PATH` | audit a Skill or sample directory |
| `agenttrust report` | HTML report from the latest run of each track |

Budget flags: `--budget` (run cap, default 15 EUR), `--item-budget`, `--timeout`,
`--max-turns`. Real models need `--provider anthropic --model <id>`, the
`ANTHROPIC_API_KEY` env var, and a price entry in `config/prices.yaml`
(copy `config/prices.example.yaml`).

## Layout

```
agenttrust/core/     shared foundation: tasks, runner, guards, store, report, llm, cli
agenttrust/verify/   verify track (P1)      agenttrust/audit/   audit track (P2)
agenttrust/demo/     fake track used to test the pipeline
benchmark/           tasks/ (verify), skills/ (audit), demo/
docs/                architecture.md, devlog.md, threat_model.md (audit)
```

See [docs/architecture.md](docs/architecture.md) for how tracks plug into core.
