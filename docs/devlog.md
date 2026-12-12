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

## 2026-12-12 [verify] first real-model run (qwen2.5-coder:7b via Ollama, Xinran's laptop)
- Result: 0/3 normal tasks passed; 1 fail (infrastructure, see below), 3 guard_stop
  (1 repeat_action, 2 max_turns); calibration task stopped by max_turns. Cost 0 (local model).
- Bug found: py-001 was `tests_error` from the anyio pytest plugin installed globally on the
  laptop; it auto-loaded into the hidden-test run. That is an infrastructure failure, not an
  agent failure. Fix: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1, and keep SYSTEMROOT/TEMP so Python
  starts on Windows.
- Second bug: hidden tests could not import the agent's module on Windows (ini `pythonpath`
  had no effect). Fixed by inserting the workspace into sys.path after importing pytest
  (also blocks a planted pytest.py). Added an oracle self-check to the local run script so
  infrastructure failures are separated from agent failures.
- Run 3 (after fixes; oracle self-check 3/3 on Windows): qwen2.5-coder:7b passes 0/3.
  - py-001: fixed the off-by-one (R1-R3 pass) but missed R4 (page < 1 must raise).
    A requirement-understanding failure, visible per requirement.
  - py-002: stopped by repeat_action after 4 turns; py-003 and calibration: max_turns.
  - Guard stops currently lose the agent's metrics (tool calls, diff) -> M2 fix.

## 2026-12-12 [verify] M2 runaway protection
- Done: guard stops keep partial metrics (tool calls, tokens, diff, hidden-test score at
  abort) and are recorded as `aborted:<reason>` (timeout | max_turns | budget | repeat_action);
  new stateful loop check: the same action from the same workspace state 3x -> repeat_action
  (catches cycles longer than the sliding repeat window); report lists abort reasons;
  per-item cost recorded. Core: a track may report guard_stop itself.
- Tests: keeps-failing agent aborted at max_turns with metrics; A-B-C cycle caught by the
  state check where the window check misses it; item budget abort with recorded cost.
- Known limit: cost is charged after each call, so an item can overshoot its cap by one call.
- AI wrote: all. I changed: _(fill in)_
- AI mistakes: test expectations assumed the test's max_turns, but task.yaml budget overrides
  it (by design); caught by the failing test.
- Local rerun after M2 (qwen2.5-coder:7b, oracle self-check 3/3 first). Partial metrics now show:
  - py-003: the agent had already solved the task (hidden tests 4/4 at abort) but ran tests
    22 more times and never called `finish` -> aborted:max_turns. Failure mode: "cannot tell
    it is done". Candidate fix for config B: tell the agent to finish once tests pass.
  - py-002: read the same file twice and stopped after 4 turns with no edit (0/16).
  - py-001: 1 write, missed R4. Calibration: 12 test runs, never finished.
  - Input tokens per task: 3k to 50k; a long unfinished loop costs ~15x a quick answer.
