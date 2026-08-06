from fastapi import APIRouter

router = APIRouter(prefix="/v1", tags=["feed"])


@router.get("/feed")
def get_feed():
    return {"status": "stub", "personalization": "fallback_popular", "deals": []}


@router.post("/events")
def record_events():
    return {"status": "stub"}
