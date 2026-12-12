"""API tests for WebShop Mini — run with pytest, no browser needed.

These use Flask's test client (no server, no network), so they run
anywhere Flask is installed. They are the agent's reproducer for
the web bugs: each seeded web bug breaks exactly one of these
tests (see examples/web-bug-*/bug.yaml).
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from app import CART, app


@pytest.fixture()
def client():
    """A fresh test client with an empty cart, per test."""
    CART.clear()
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client
    CART.clear()


def test_product_list(client):
    response = client.get("/api/products")
    assert response.status_code == 200
    names = [p["name"] for p in response.get_json()]
    assert names == ["Book", "Mug", "Notebook"]


def test_shop_page_loads(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"WebShop Mini" in response.data
    assert b"add-to-cart-1" in response.data


def test_add_to_cart_returns_total(client):
    response = client.post("/api/cart/add", json={"product_id": 1, "quantity": 1})
    assert response.status_code == 200
    data = response.get_json()
    assert data["total"] == 10.0
    assert data["total_items"] == 1


def test_cart_total_two_items(client):
    """2 x Book ($10) = $20. web-bug-01 breaks this (quantity ignored)."""
    client.post("/api/cart/add", json={"product_id": 1, "quantity": 2})
    response = client.get("/api/cart")
    assert response.status_code == 200
    assert response.get_json()["total"] == 20.0


def test_cart_total_respects_quantity(client):
    """3 x Mug ($5) = $15."""
    client.post("/api/cart/add", json={"product_id": 2, "quantity": 3})
    response = client.get("/api/cart")
    assert response.get_json()["total"] == 15.0


def test_add_unknown_product_is_404(client):
    response = client.post("/api/cart/add", json={"product_id": 99, "quantity": 1})
    assert response.status_code == 404


def test_checkout_ok(client):
    client.post("/api/cart/add", json={"product_id": 1, "quantity": 1})
    response = client.post(
        "/api/checkout", json={"email": "a@example.com", "address": "1 Main St"}
    )
    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"
    assert client.get("/api/cart").get_json()["total_items"] == 0


def test_checkout_invalid_email_rejected(client):
    """web-bug-02 breaks this: validation skipped, checkout succeeds."""
    response = client.post(
        "/api/checkout", json={"email": "not-an-email", "address": "1 Main St"}
    )
    assert response.status_code == 400
    assert "email" in response.get_json()["error"]


def test_checkout_empty_email_rejected(client):
    response = client.post("/api/checkout", json={"email": "", "address": "1 Main St"})
    assert response.status_code == 400


def test_checkout_empty_address_rejected(client):
    """web-bug-02 also breaks this (same skipped validation)."""
    response = client.post(
        "/api/checkout", json={"email": "a@example.com", "address": "   "}
    )
    assert response.status_code == 400
    assert "address" in response.get_json()["error"]
