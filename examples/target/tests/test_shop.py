"""Tests for the (correct) shop app. All pass on the clean target.

Each seeded bug breaks exactly one of these tests — that failing
test is the bug's reproduction.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from shop import apply_discount, calculate_total, checkout, is_adult  # noqa: E402


def test_is_adult_18():
    assert is_adult(18) is True


def test_is_adult_17():
    assert is_adult(17) is False


def test_is_adult_21():
    assert is_adult(21) is True


def test_apply_discount_10_percent():
    assert apply_discount(100.0, 10) == 90.0


def test_calculate_total():
    assert calculate_total(10.0, 3) == 30.0


def test_calculate_total_with_discount():
    assert calculate_total(10.0, 3, 10) == 27.0


def test_checkout_empty_email_rejected():
    import pytest

    with pytest.raises(ValueError):
        checkout("", ["book"])


def test_checkout_invalid_email_rejected():
    import pytest

    with pytest.raises(ValueError):
        checkout("not-an-email", ["book"])


def test_checkout_ok():
    assert checkout("a@example.com", ["book"]) == "order placed for a@example.com: 1 item(s)"
