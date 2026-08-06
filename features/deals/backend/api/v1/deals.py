from fastapi import APIRouter

router = APIRouter(prefix="/v1/deals", tags=["deals"])


@router.post("/validate-url")
def validate_url():
    return {"status": "stub", "valid": True}


@router.post("")
def create_deal():
    return {"status": "stub"}


@router.post("/{deal_id}/publish")
def publish_deal(deal_id: str):
    return {"status": "stub", "deal_id": deal_id}
