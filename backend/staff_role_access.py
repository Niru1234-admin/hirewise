"""US-005–008: verified role gates for the four additional staff workspaces."""

import logging
from typing import Literal

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from account import Account, get_my_account
from cv_uploads import db_connection

StaffRole = Literal["interviewer", "hiring_manager", "management", "admin"]
router = APIRouter(prefix="/api/staff/access", tags=["staff-access"])
logger = logging.getLogger(__name__)
NO_STORE = {"Cache-Control": "private, no-store"}

ROLE_SQL = """
    select 1
    from hirewise.staff_roles
    where user_id = %s and role = %s
"""


class StaffAccessResult(BaseModel):
    role: StaffRole


def check_staff_role(account: Account, role: StaffRole) -> Account:
    """Authorize the verified account, not a role claimed by the browser."""
    try:
        with db_connection() as connection:
            match = connection.execute(ROLE_SQL, (account.id, role)).fetchone()
    except (psycopg.Error, KeyError) as error:
        logger.error("Staff role lookup failed (%s)", type(error).__name__)
        raise HTTPException(
            status_code=503,
            detail="Staff access is temporarily unavailable.",
            headers=NO_STORE,
        ) from error

    if match is None:
        raise HTTPException(status_code=403, detail="Access denied.", headers=NO_STORE)

    return account


def require_staff_role(role: StaffRole):
    """Use Depends(require_staff_role("admin")) on future role-only APIs.

    Data endpoints must separately enforce any record-level permissions.
    """
    def dependency(account: Account = Depends(get_my_account)) -> Account:
        return check_staff_role(account, role)

    return dependency


@router.get("/{role}", response_model=StaffAccessResult)
def get_staff_access(
    role: StaffRole,
    response: Response,
    account: Account = Depends(get_my_account),
) -> StaffAccessResult:
    check_staff_role(account, role)
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return StaffAccessResult(role=role)
