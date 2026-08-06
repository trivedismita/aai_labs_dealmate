// Profile — editable taste profile (per API Spec §6.1, §8.6)
// Fetches enums from GET /taxonomy & GET /merchants (not hardcoded), PUT /taste → vector recompute
// Auth: httpOnly+Secure+SameSite=Lax 7d + CSRF (CONFIRMED 08/05) — no Bearer
export default function ProfilePage() {
  // TODO: fetch GET /v1/users/me, GET /v1/taxonomy, GET /v1/merchants
  // Render: display_name, email (read-only), categories chips, attributes typeahead,
  // price_min/max + currency (USD-only 422, max≥min), budget tier, merchants multi-select
  // Save → PUT /v1/users/me/taste {categories, attributes, brands, merchants, price_range, budget_preference}
  // States: skeleton/loading, empty needs_onboarding, validation, 409 STALE_WRITE, success toast aria-live
  return <div>Profile — see dealmate-profile-mock.html (pxl.cl/c4mtd, feed preview hidden on signup v3)</div>
}
