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
