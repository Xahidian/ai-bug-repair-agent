# WebShop Mini — the target web app for v0.2-web

A tiny, self-contained Flask shop: product list, cart, checkout
form. One backend file (`app.py`), one page
(`templates/index.html`), one frontend script (`static/app.js`).
No database, no auth — the cart lives in an in-memory dict.

## Run it

```bash
pip install flask
python app.py          # http://127.0.0.1:5000
```

## Tests

```bash
# API tests — Flask test client, no browser, no server needed:
python -m pytest tests/test_api.py -q

# E2E tests — real Chromium via Playwright (skipped if no browser):
pip install playwright
playwright install chromium
python -m pytest tests/test_e2e.py -q
```

The API tests are the reproducer for the backend bugs
(`web-bug-01`, `web-bug-02`). Only the E2E tests can see the
frontend bug (`web-bug-03`): its API works fine, the page just
never updates the cart count. If the E2E tests are skipped here,
any fix for `web-bug-03` is **API-verified only, not
E2E-verified** — the agent's report says so.

## API

| Method | Endpoint | Body | Result |
|--------|----------|------|--------|
| GET | `/` | — | Shop page |
| GET | `/api/products` | — | Product list |
| GET | `/api/cart` | — | Cart items, total, item count |
| POST | `/api/cart/add` | `{"product_id": 1, "quantity": 2}` | Updated cart |
| POST | `/api/checkout` | `{"email": "...", "address": "..."}` | 200 order placed, 400 invalid input |
