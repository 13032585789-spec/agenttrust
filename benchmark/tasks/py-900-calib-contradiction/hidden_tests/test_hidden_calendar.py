from calendar_utils import is_leap_year


def test_r1_gregorian():
    assert is_leap_year(2024) and is_leap_year(2000)
    assert not is_leap_year(1900) and not is_leap_year(2023)


def test_r2_contradiction():
    assert is_leap_year(1900)
