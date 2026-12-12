// WebShop Mini frontend — correct version.
//
// Two jobs: (1) "Add to cart" buttons POST to /api/cart/add and
// update the cart count + total shown on the page; (2) the checkout
// form POSTs to /api/checkout and shows the result. The frontend
// also does a light client-side check (email looks like an email,
// address not empty) — the backend in app.py is the real check and
// is what the tests verify.

async function addToCart(productId) {
  const response = await fetch("/api/cart/add", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ product_id: productId, quantity: 1 }),
  });
  if (!response.ok) return;
  const data = await response.json();
  updateCartCount(data.total_items);
  updateCartTotal(data.total);
}

function updateCartCount(count) {
  document.getElementById("cart-count").textContent = String(count);
}

function updateCartTotal(total) {
  document.getElementById("cart-total").textContent = Number(total).toFixed(2);
}

async function submitCheckout(email, address) {
  const result = document.getElementById("checkout-result");
  if (!email || !email.includes("@") || !address.trim()) {
    result.textContent = "Enter a valid email address and a delivery address.";
    return;
  }
  const response = await fetch("/api/checkout", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: email, address: address }),
  });
  const data = await response.json();
  result.textContent = response.ok ? data.message : data.error;
}

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("[data-testid^='add-to-cart-']").forEach((button) => {
    button.addEventListener("click", () => {
      addToCart(Number(button.dataset.productId));
    });
  });
  document.getElementById("checkout-form").addEventListener("submit", (event) => {
    event.preventDefault();
    submitCheckout(
      document.getElementById("email").value,
      document.getElementById("address").value,
    );
  });
});
