import pytest
from pager import paginate

DATA = list(range(10))


def test_r1_first_page():
    assert paginate(DATA, 1, 3) == [0, 1, 2]


def test_r1_consecutive_pages():
    assert paginate(DATA, 2, 3) == [3, 4, 5]
    assert paginate(DATA, 3, 3) == [6, 7, 8]


def test_r2_partial_last_page():
    assert paginate(DATA, 4, 3) == [9]


def test_r3_past_the_end():
    assert paginate(DATA, 5, 3) == []


@pytest.mark.parametrize("page,size", [(0, 3), (-1, 3), (1, 0), (1, -2)])
def test_r4_invalid_arguments(page, size):
    with pytest.raises(ValueError):
        paginate(DATA, page, size)
