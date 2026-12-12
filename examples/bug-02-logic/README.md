# bug-02-logic — Logic bug (inverted discount)

**Bug:** `apply_discount(100.0, 10)` returns `110.0` instead of `90.0`.

**Cause (seeded):** the comparison / arithmetic is inverted — the
discount is added (`1 + percent / 100`) instead of subtracted.

**Failing test:** `tests/test_shop.py::test_apply_discount_10_percent`

**Expected behaviour:** `apply_discount(100.0, 10) == 90.0`.
