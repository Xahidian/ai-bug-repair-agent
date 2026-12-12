"""Tiny shop app — the CORRECT version (no bugs).

The agent works on a disposable copy of this app, with one bug
seeded into it (see examples/bug-*/bug.yaml). The correct code here
is the reference the agent must rediscover; it is never shown to
the model as "the fix".
"""


def is_adult(age: int) -> bool:
    """True for adults: age 18 and over."""
    return age >= 18


def apply_discount(total: float, percent: float) -> float:
    """Apply a percentage discount, e.g. 10 -> 10% off."""
    return total * (1 - percent / 100)


def calculate_total(price: float, quantity: int, discount_percent: float = 0.0) -> float:
    """Line total: price * quantity, then the discount."""
    return apply_discount(price * quantity, discount_percent)


def checkout(email: str, items: list[str]) -> str:
    """Place an order. Raises ValueError for an empty/invalid email."""
    if not email or "@" not in email:
        raise ValueError("email must not be empty")
    if not items:
        raise ValueError("order must contain at least one item")
    return f"order placed for {email}: {len(items)} item(s)"
