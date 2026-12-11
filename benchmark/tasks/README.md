# Verify task format

```
benchmark/tasks/<task_id>/
  task.yaml        # see below
  starter/         # code the agent starts from (may include visible tests/)
  hidden_tests/    # acceptance tests the agent never sees; name them test_r<N>_*
  solution/        # reference solution, used only by --opt agent=oracle
  design.png       # frontend tasks only (M3)
  flow.py          # frontend tasks only (M3)
```

```yaml
id: py-001-paginate-offbyone      # lowercase, unique
track: verify
title: Fix an off-by-one bug in pagination
type: backend-bugfix              # backend-bugfix | backend-feature | frontend
difficulty: easy                  # easy | medium | hard
targets_failure: [tests_failed]   # failure category this task is designed to expose
prompt: |                         # exactly what the agent sees
  ...  R1 ... R2 ...
requirements:                     # every R-id needs at least one hidden test test_r<N>_*
  - {id: R1, text: "..."}
expect: pass                      # use "fail" only for calibration tasks
budget: {timeout_s: 240, max_turns: 25, max_cost_eur: 0.3}
```

Every task must pass two checks (enforced by tests/verify/test_benchmark_validity.py):
- `agenttrust run --track verify --opt agent=oracle` passes it (task is solvable)
- `agenttrust run --track verify --opt agent=noop` fails it (tests are not vacuous)
