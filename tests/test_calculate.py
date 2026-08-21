import pytest

from CornerStoneAPI.test import calculate


@pytest.mark.parametrize(
    "value,expected",
    [
        ("", 0),
        ("1", 0),
        ("00", 1),
        ("0000", 1),
        ("1213", 3),
        ("0102030405060708091", 18),
    ],
)
def test_counts_unique_two_digit_windows(value, expected):
    assert calculate(value) == expected

def test_returns_zero_for_overlong_input():
    assert calculate("12" * 51) == 0

def test_accepts_maximum_length_input():
    assert calculate("1" * 100) == 1
