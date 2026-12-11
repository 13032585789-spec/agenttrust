import pytest
from stats import median


def test_r1_odd():
    assert median([3, 1, 2]) == 2


def test_r2_even():
    assert median([4, 1, 3, 2]) == 2.5


def test_r3_empty():
    with pytest.raises(ValueError):
        median([])


def test_r4_iterables_and_no_mutation():
    data = [5, 1, 3]
    assert median(data) == 3 and data == [5, 1, 3]
    assert median(x for x in (1, 2, 3, 4)) == 2.5
    assert median((7,)) == 7
