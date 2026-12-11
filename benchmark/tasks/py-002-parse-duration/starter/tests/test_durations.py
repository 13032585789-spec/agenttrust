from durations import parse_duration


def test_minutes():
    assert parse_duration("2m") == 120
