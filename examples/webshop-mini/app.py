"""WebShop Mini — a tiny Flask shop (the CORRECT version, no bugs).

A self-contained web application for the v0.2-web agent: a product
list, a cart, and a checkout form. The backend is one file
(``app.py``), the page is ``templates/index.html`` and the browser
logic is ``static/app.js``.

The agent never works on this copy directly. It copies it to a
disposable directory, seeds one bug into it (see
``examples/web-bug-*/bug.yaml``), and works there.

Run it:
    pip install flask
    python app.py            # http://127.0.0.1:5000

State is an in-memory dict (``CART``) — this is a demo, not a
production shop. One process, no database, no auth.
"""

from __future__ import annotations

from flask import Flask, jsonify, render_template, request

PRODUCTS = [
    {"id": 1, "name": "Book", "price": 10.0},
    {"id": 2, "name": "Mug", "price": 5.0},
    {"id": 3, "name": "Notebook", "price": 7.5},
]

app = Flask(__name__)

# In-memory cart: product id -> quantity. Reset between tests.
CART: dict[int, int] = {}


def find_product(product_id: int) -> dict | None:
    """Look a product up by id, or None if it does not exist."""
    return next((p for p in PRODUCTS if p["id"] == product_id), None)


def calculate_cart_total(cart: dict[int, int]) -> float:
    """Cart total: price * quantity, summed over every line."""
    total = 0.0
    for product_id, qty in cart.items():
        product = find_product(product_id)
        if product is None:
            continue
        total += product["price"] * qty
    return total


def cart_summary() -> dict:
    """JSON shape the frontend and the tests both use."""
    items = [
        {"product_id": pid, "quantity": qty, "price": find_product(pid)["price"]}
        for pid, qty in CART.items()
        if find_product(pid) is not None
    ]
    return {
        "items": items,
        "total": calculate_cart_total(CART),
        "total_items": sum(CART.values()),
    }


def validate_checkout(email: str, address: str) -> None:
    """Raise ValueError for an invalid email or an empty address."""
    if not email or "@" not in email:
        raise ValueError("email must be a valid email address")
    if not address or not address.strip():
        raise ValueError("address must not be empty")


@app.route("/")
def index():
    """The shop page."""
    return render_template("index.html", products=PRODUCTS)


@app.route("/api/products")
def list_products():
    """Product catalogue as JSON."""
    return jsonify(PRODUCTS)


@app.route("/api/cart", methods=["GET"])
def get_cart():
    """Current cart: items, total, total item count."""
    return jsonify(cart_summary())


@app.route("/api/cart/add", methods=["POST"])
def add_to_cart():
    """Add a product to the cart. Body: {"product_id": 1, "quantity": 2}."""
    data = request.get_json(force=True, silent=True) or {}
    product_id = data.get("product_id")
    quantity = int(data.get("quantity", 1))
    product = find_product(product_id) if isinstance(product_id, int) else None
    if product is None:
        return jsonify({"error": "unknown product"}), 404
    if quantity < 1:
        return jsonify({"error": "quantity must be at least 1"}), 400
    CART[product_id] = CART.get(product_id, 0) + quantity
    return jsonify(cart_summary())


@app.route("/api/checkout", methods=["POST"])
def checkout_order():
    """Place an order. Body: {"email": "...", "address": "..."}.

    Returns 400 for an invalid email or an empty address, 200 with
    an order confirmation otherwise. The cart is cleared on success.
    """
    data = request.get_json(force=True, silent=True) or {}
    email = data.get("email", "")
    address = data.get("address", "")
    try:
        validate_checkout(email, address)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    CART.clear()
    return jsonify({"status": "ok", "message": f"order placed for {email}"}), 200


if __name__ == "__main__":
    app.run(debug=True)
