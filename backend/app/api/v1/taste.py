# Taste profile CRUD — matches API Spec §4, §6.1, §F5
# GET /v1/users/me/taste → 200 {taste_profile}
# PUT /v1/users/me/taste {categories[], attributes[], brands[], merchants[], price_range:{min,max,currency}, budget_preference} → 200 {taste_profile, vector_updated:true} · 422 on unknown enum or max<min, USD-only 422 (Q6)
# POST /v1/users/me/taste/recompute → 200 (manual nudge for demo)
# Validation: merchants ⊆ allowlist (GET /merchants), enums from GET /taxonomy, taste_vector vector(N) never returned (384-dim hash stub until Kimi Q3), N=384 interim
# Auth: session cookie httpOnly+Secure+SameSite=Lax 7d + CSRF on mutations (CONFIRMED 08/05)

from fastapi import APIRouter

router = APIRouter()


@router.get("/users/me/taste")
def get_taste(): ...
@router.put("/users/me/taste")
def put_taste(): ...  # validates, recomputes fingerprint-like taste_vector via embedding_client stub
@router.post("/users/me/taste/recompute")
def recompute(): ...
