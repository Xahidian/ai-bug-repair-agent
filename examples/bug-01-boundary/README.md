# bug-01-boundary — Boundary bug

**Bug:** `is_adult(18)` returns `False`.

**Cause (seeded):** the boundary check in `is_adult` uses `>` instead
of `>=`, so the edge value 18 is wrong.

**Failing test:** `tests/test_shop.py::test_is_adult_18`

**Expected behaviour:** `is_adult(18)` is `True`; `is_adult(17)` is `False`.
