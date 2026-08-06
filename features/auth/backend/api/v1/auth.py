from fastapi import APIRouter

router = APIRouter(prefix="/v1/auth", tags=["auth"])


@router.post("/login")
def login():
    return {"status": "stub", "session": "httpOnly secure cookie + csrf"}


@router.post("/logout")
def logout():
    return {"status": "stub"}
