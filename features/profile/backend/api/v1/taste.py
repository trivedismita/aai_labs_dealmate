from fastapi import APIRouter

router = APIRouter(prefix="/v1/users/me/taste", tags=["profile"])


@router.get("")
def get_taste():
    return {"status": "stub", "taste_profile": None}


@router.put("")
def put_taste():
    return {"status": "stub", "vector_updated": True}


@router.post("/recompute")
def recompute_taste():
    return {"status": "stub", "vector_updated": True}
