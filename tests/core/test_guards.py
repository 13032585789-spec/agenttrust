import pytest

from agenttrust.core.guards import (
    BudgetTripped,
    CostLedger,
    Guard,
    Limits,
    RepeatTripped,
    TimeoutTripped,
    TurnLimitTripped,
)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_turn_limit():
    g = Guard(Limits(max_turns=3))
    for i in range(3):
        g.turn({"i": i})
    with pytest.raises(TurnLimitTripped):
        g.turn({"i": 99})


def test_timeout_with_fake_clock():
    clock = Clock()
    g = Guard(Limits(timeout_s=10), clock=clock)
    g.turn("a")
    clock.t = 11
    with pytest.raises(TimeoutTripped):
        g.turn("b")


def test_repeat_detection_trips_on_identical_actions():
    g = Guard(Limits(repeat_window=6, repeat_threshold=3, max_turns=100))
    g.turn({"tool": "ls", "args": [1]})
    g.turn({"tool": "ls", "args": [1]})
    with pytest.raises(RepeatTripped):
        g.turn({"args": [1], "tool": "ls"})  # key order must not matter


def test_repeat_detection_allows_varied_actions():
    g = Guard(Limits(repeat_window=4, repeat_threshold=3, max_turns=100))
    for i in range(30):
        g.turn({"tool": "ls", "i": i % 5})  # each action recurs only every 5 turns


def test_item_budget():
    g = Guard(Limits(max_cost_eur=0.10))
    g.charge(0.06)
    with pytest.raises(BudgetTripped):
        g.charge(0.06)


def test_run_ledger_shared_across_items():
    ledger = CostLedger(cap_eur=0.10)
    a, b = Guard(Limits(), ledger=ledger), Guard(Limits(), ledger=ledger)
    a.charge(0.06)
    with pytest.raises(BudgetTripped, match="run budget"):
        b.charge(0.06)


def test_limits_merged_with_item_overrides():
    m = Limits(timeout_s=300, max_turns=50).merged({"timeout_s": 5, "max_turns": 7.0})
    assert m.timeout_s == 5 and m.max_turns == 7 and isinstance(m.max_turns, int)
