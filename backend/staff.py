import logging

import psycopg
from fastapi import APIRouter, Depends, HTTPException

from account import Account, get_my_account
from cv_uploads import db_connection

router = APIRouter()
logger = logging.getLogger(__name__)


def require_recruiter(account: Account = Depends(get_my_account)) -> Account:
    try:
        with db_connection() as connection:
            match = connection.execute(
                """
                select 1
                from hirewise.staff_roles
                where user_id = %s and role = 'recruiter'
                """,
                (account.id,),
            ).fetchone()
    except (psycopg.Error, KeyError) as error:
        logger.error("Recruiter role lookup failed (%s)", type(error).__name__)
        raise HTTPException(
            status_code=503,
            detail="Staff access is temporarily unavailable.",
        ) from error

    if match is None:
        raise HTTPException(status_code=403, detail="Access denied.")

    return account


@router.get("/api/staff/recruiter", dependencies=[Depends(require_recruiter)])
def get_recruiter_access() -> dict[str, str]:
    return {"role": "recruiter"}