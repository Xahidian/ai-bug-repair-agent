# bug-03-validation — Missing validation check

**Bug:** `checkout("", ["book"])` places the order instead of
raising `ValueError`.

**Cause (seeded):** the email validation check is missing — the
first check in `checkout` tests `items` instead of the email.

**Failing test:** `tests/test_shop.py::test_checkout_empty_email_rejected`

**Expected behaviour:** `checkout("", ["book"])` raises `ValueError`.
