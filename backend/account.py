import os
from uuid import UUID

import httpx
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

router = APIRouter()


class Account(BaseModel):
    id: UUID
    email: str


@router.get("/api/me", response_model=Account)
def get_my_account(authorization: str | None = Header(default=None)):
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(status_code=401, detail="Please sign in.")

    project_url = os.getenv("SUPABASE_URL")
    public_key = os.getenv("SUPABASE_PUBLISHABLE_KEY")
    if not project_url or not public_key:
        raise HTTPException(status_code=503, detail="Account service unavailable.")

    try:
        response = httpx.get(
            f"{project_url.rstrip('/')}/auth/v1/user",
            headers={
                "apikey": public_key,
                "Authorization": f"Bearer {token.strip()}",
            },
            timeout=8,
        )
    except httpx.RequestError:
        raise HTTPException(
            status_code=503, detail="Account service unavailable."
        ) from None

    if response.status_code in (401, 403):
        raise HTTPException(status_code=401, detail="Please sign in again.")

    if response.status_code != 200:
        raise HTTPException(status_code=503, detail="Account service unavailable.")

    try:
        user = response.json()
        return Account(id=user["id"], email=user["email"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=503, detail="Account service unavailable.") from None