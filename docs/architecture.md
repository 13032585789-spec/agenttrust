# Architecture

AgentTrust answers two questions with one framework:

- **verify track** (P1, AgentCheck): did the agent do the task correctly?
- **audit track** (P2, SkillGuard): are the tools / Skills the agent uses safe?

Both tracks are plugins on top of `agenttrust/core`. Core knows nothing about
coding agents or Skills; tracks know nothing about SQLite, HTML or threads.

```
            benchmark/tasks/*.yaml        benchmark/skills/*.yaml
                     │                            │
                     ▼                            ▼
              ┌─────────────── core.tasks (load + schema check) ───────────────┐
              │                                                                 │
              ▼                                                                 ▼
        core.runner ── for each item: temp workspace + Guard + LLMClient ──► Track.evaluate(item, ctx)
              │                                                                 │  (verify/ or audit/)
              │◄──────────────────────────── Outcome(verdict, metrics, reason) ─┘
              ▼
        core.store (SQLite: runs, results)  ──►  core.report (Jinja2 HTML, one section per track)
```

## Layers and why they are split this way

| Module | Owns | Does not know about |
|---|---|---|
| `tasks.py` | YAML loading, common schema (`id`, `track`, `title`, `tags`, `budget`), duplicate ids. Track-specific fields stay in `Item.data`; a track declares extra required fields via `required_fields`. | what a task means |
| `guards.py` | Per-item `Guard` (timeout, max turns, item cost cap, repeated-action detection) and the run-wide `CostLedger`. | the agent, the model |
| `llm.py` | The only way to call a model: retries with backoff, EUR cost per call, `complete_json` with parse + shape check + repair prompt, `FakeProvider` for tests. Refuses to call a real model that has no price entry. | tracks, items |
| `runner.py` | Track registry, per-item temp workspace, thread pool with bounded concurrency, turning exceptions into verdicts, stopping the run when the budget is hit. | how a track judges |
| `store.py` | SQLite schema. One row per `(run_id, item_id)` with `track, verdict, metrics(JSON), cost, duration, reason`. | HTML |
| `report.py` | HTML from stored results only. Generic summary for every track, plus `track.summarize(results)` if the track defines it. | how results were produced |
| `cli.py` | `agenttrust run | scan | report`. | internals of any track |

Reasons for this split:
1. **Two tracks, one contract.** The result row is the only thing both tracks
   must agree on. The final cross-track report and the cross experiment
   (verify a coding agent that writes a Skill, then audit that Skill) only need
   rows, so they work without either track importing the other.
2. **Cost and safety are enforced in one place.** Because every model call goes
   through `LLMClient` and every step through `Guard`, the 15 EUR run cap and the
   loop protection cannot be bypassed by a track forgetting to check.
3. **Testable without a key.** `FakeProvider` + the `fake` track exercise the
   whole pipeline in CI with zero cost.

## How guards stop runaway agents

- **Timeout**: each `guard.turn()` and each `llm.complete()` checks elapsed time.
  Python code is stopped cooperatively; subprocesses started with `ctx.run_cmd`
  get the *remaining* time as a hard `subprocess` timeout and are killed.
- **Turn limit**: `max_turns` per item.
- **Repeated actions**: every action is fingerprinted (stable JSON hash, key order
  ignored). If one fingerprint appears `repeat_threshold` times within the last
  `repeat_window` turns, the item stops with `guard_stop / repeat_action`. This
  catches "read the same file forever" loops long before the turn limit.
- **Cost**: each call charges the item guard (`max_cost_eur`) and the shared run
  ledger (`--budget`, default 15 EUR). When the ledger is exceeded, the current
  item stops, remaining items are recorded as `skip`, and the CLI exits with
  code 2 asking for confirmation before spending more.

Item YAML can tighten limits per item via `budget: {timeout_s, max_turns, max_cost_eur}`.

## Verdicts

`pass | fail | error | guard_stop | skip`. `error` means the *track* crashed (a
bug in our code), `fail` means the agent or Skill was judged wrong / unsafe,
`guard_stop` means a guard ended the item. Pass rate is computed over
`pass + fail` only, so infrastructure problems never inflate or deflate it.

## How a track plugs in

1. Create a module that exposes `TRACK` (already registered in
   `core.runner.TRACK_MODULES`: `agenttrust.verify`, `agenttrust.audit`):

```python
from agenttrust.core.runner import Context, Outcome

class VerifyTrack:
    name = "verify"
    required_fields = {"repo": str, "prompt": str}   # checked by core.tasks

    def evaluate(self, item, ctx: Context) -> Outcome:
        ctx.run_cmd(["git", "clone", ...])          # in ctx.workspace, time-limited
        ...                                         # call ctx.guard.turn(action) per agent step
        obj, _ = ctx.llm.complete_json(prompt, schema={"verdict": str}, guard=ctx.guard)
        return Outcome("pass", metrics={"tests_passed": 12})

    def summarize(self, results):                   # optional, for report cards
        return {"mutation score": "..."}

TRACK = VerifyTrack()
```

2. Put items in `benchmark/tasks/` (verify) or `benchmark/skills/` (audit).
3. `agenttrust run --track verify` or `agenttrust scan benchmark/skills`, then
   `agenttrust report`.

Rules for phase 1 (from the delivery plan): tracks must not change core's public
interface. If a change is needed, open a small `core/<name>` branch, merge it to
main first, then rebase both track branches.
