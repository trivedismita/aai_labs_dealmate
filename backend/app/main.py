from fastapi import FastAPI

from features.alerts.backend.api.v1.alerts import router as alerts_router
from features.auth.backend.api.v1.auth import router as auth_router
from features.deals.backend.api.v1.deals import router as deals_router
from features.feed.backend.api.v1.feed import router as feed_router
from features.profile.backend.api.v1.taste import router as taste_router

app = FastAPI(title="Dealmate API", version="0.1.0")

for router in (
    auth_router,
    taste_router,
    deals_router,
    feed_router,
    alerts_router,
):
    app.include_router(router)


@app.get("/health", tags=["system"])
def health_check():
    return {"status": "ok"}
