from fastapi import APIRouter

router = APIRouter(prefix="/v1", tags=["alerts"])


@router.post("/alerts/parse")
def parse_alert():
    return {"status": "stub", "parsed": {}, "ambiguities": []}


@router.post("/alerts")
def create_alert():
    return {"status": "stub"}


@router.put("/users/me/digest")
def update_digest():
    return {"status": "stub"}
