# Devlog

Format: one entry per milestone, newest at the bottom. Tag each entry with the
track: `[core]`, `[verify]`, `[audit]`, `[integration]`.

Template:

```
## YYYY-MM-DD [track] milestone
- Done:
- AI wrote:
- I changed:
- What AI broke / got wrong, and how I found it:
- Open questions:
```

---

## 2026-12-10 [core] Phase 0 foundation, first pass
- Done: core modules (tasks, guards, store, llm, runner, report, cli), fake demo
  track, 42 tests, ruff + pytest CI, architecture.md.
- AI wrote: all of the above (first draft by the agent).
- I changed: _(Xinran to fill in after review)_
- What AI broke / got wrong, and how I found it: _(Xinran to fill in)_
- Open questions:
  - Timeouts for pure Python track code are cooperative (the track must call
    `guard.turn()`); only subprocesses are hard-killed. Is that enough for the
    verify track, or should agent runs always go through a subprocess?
  - Real model prices must be filled into `config/prices.yaml` before any paid run.

## 2026-12-11 [core] small interface additions (branch core/item-path-and-options, merged first)
- Done: `Item.path` (task assets live next to task.yaml), `Context.options` via
  `--opt KEY=VAL`, CLI prints duration and turns per item, clean error on bad task YAML,
  `--all` skips a track whose default item folder is missing.
- AI wrote: all. I changed: _(fill in)_

## 2026-12-11 [verify] M1 minimal loop
- Done: adapters (mini = own tool-using agent on core.llm; oracle; noop), unit verifier
  with hardened pytest run, diff stats + tamper flags, 3 placeholder tasks + 1
  calibration task (contradictory hidden tests), benchmark self-check tests. 63 tests green.
- Acceptance: `agenttrust run --track verify` prints pass/fail, time and turns per task;
  calibration task is judged fail; oracle passes 3/3 normal tasks, noop fails 4/4.
- Not yet verified: a run with a real model (no API key in the build environment).
- AI wrote: all code and the placeholder tasks.
- I changed: _(fill in; replace placeholder tasks with my own design)_
- What AI got wrong, and how it was found:
  - wrote invalid YAML (`[]` inside a flow mapping) in a task file; found by the first CLI run,
    which also showed the CLI printed a raw traceback -> CLI now reports schema errors cleanly.
  - hidden tests ran with `python -I`, which hides user-site packages: on Xinran's laptop
    (pytest installed with `pip --user`) every task became `tests_error: No module named pytest`.
    Found on the first local run; switched to `python -E` with a clean cwd.
  - `--all` failed when run outside the repo after the verify track existed; caught by an
    existing core test.
- Design decisions to be able to explain:
  - why hidden tests run with `python -E` + clean cwd, our own ini and `--noconftest` (agent can plant
    conftest.py / sitecustomize.py to fake a pass; test_planted_conftest_cannot_fake_a_pass)
  - why test names carry requirement ids (per-requirement failure analysis, M4 missing-requirement report)
  - why oracle/noop validation (a benchmark whose tests are wrong or vacuous measures nothing)
