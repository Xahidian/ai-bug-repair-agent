# web-bug-01-cart-total — backend / API bug (logic)

Adding 2 × Book ($10) to the cart returns a total of **$10**
instead of **$20**: `calculate_cart_total` in `app.py` adds the
price once per line and ignores the quantity.

- Failing test: `tests/test_api.py::test_cart_total_two_items`
  (`POST /api/cart/add {"product_id": 1, "quantity": 2}`, then
  `GET /api/cart` → `total` should be `20.0`)
- Reproducer: pytest API test (Flask test client, no browser)
- Expected: the cart total is `price * quantity`, summed per line.

Run it:

```bash
PYTHONPATH=src python -m agent run --bug web-bug-01-cart-total --mock-model
```
