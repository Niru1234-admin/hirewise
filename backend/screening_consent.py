"""Application-scoped consent policy for candidate-specific automation."""
from typing import Literal

from fastapi import HTTPException

AI_NOTICE_VERSION = "2026-12-27-v1"
ConsentChoice = Literal["accepted", "declined"]
PRIVATE_HEADERS = {"Cache-Control": "private, no-store"}


def ai_allowed(choice: str | None) -> bool:
    return choice == "accepted"


def require_ai_consent(choice: str | None) -> None:
    if not ai_allowed(choice):
        raise HTTPException(
            409, "Manual screening is required for this application.", headers=PRIVATE_HEADERS
        )
