# web-bug-02-checkout-validation — validation bug (backend)

Checkout accepts an invalid email (`not-an-email`) and an empty
address: the `validate_checkout(email, address)` call in
`checkout_order` (`app.py`) is skipped, so `POST /api/checkout`
returns **200** instead of **400**.

- Failing test:
  `tests/test_api.py::test_checkout_invalid_email_rejected`
  (the empty-address test
  `test_checkout_empty_address_rejected` fails for the same reason)
- Reproducer: pytest API test (Flask test client, no browser)
- Expected: invalid email → 400 with an "email" error; empty /
  blank address → 400 with an "address" error.

The frontend (`static/app.js`, `submitCheckout`) also does a
light client-side check, but the backend is the real check — that
is what the tests verify.

Run it:

```bash
PYTHONPATH=src python -m agent run --bug web-bug-02-checkout-validation --mock-model
```
