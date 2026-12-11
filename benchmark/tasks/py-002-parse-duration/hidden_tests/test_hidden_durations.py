import pytest
from durations import parse_duration


@pytest.mark.parametrize("text,secs", [("45s", 45), ("2m", 120), ("1h", 3600), ("0s", 0)])
def test_r1_single_unit(text, secs):
    assert parse_duration(text) == secs


@pytest.mark.parametrize("text,secs", [("1h30m", 5400), ("2h5s", 7205), ("1h1m1s", 3661)])
def test_r2_combined(text, secs):
    assert parse_duration(text) == secs


@pytest.mark.parametrize("text", ["", "3x", "h", "-5m", "1h 30m", " 5s"])
def test_r3_malformed(text):
    with pytest.raises(ValueError):
        parse_duration(text)


@pytest.mark.parametrize("text", ["30m1h", "1m2m", "5s1m"])
def test_r4_order_and_repeats(text):
    with pytest.raises(ValueError):
        parse_duration(text)
