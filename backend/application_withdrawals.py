import logging
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from account import Account, get_my_account
from cv_uploads import db_connection
from interview_lifecycle import cancel_future_interviews


router = APIRouter(prefix="/api/me/applications")
logger = logging.getLogger(__name__)
PRIVATE_HEADERS = {"Cache-Control": "private, no-store"}
WITHDRAWABLE_STAGES = frozenset({"submitted", "screening", "shortlisted"})
WITHDRAWAL_REASON = "Withdrawn by candidate."

LOCK_APPLICATION_SQL = """
    select status::text
    from hirewise.applications
    where id = %s and candidate_id = %s
    for update
"""

WITHDRAW_APPLICATION_SQL = """
    update hirewise.applications
    set status = 'withdrawn'
    where id = %s and candidate_id = %s
"""

RECORD_WITHDRAWAL_SQL = """
    insert into hirewise.application_stage_history (
        application_id, changed_by, previous_status, new_status, reason
    )
    values (%s, %s, %s, 'withdrawn', %s)
"""


class ApplicationWithdrawal(BaseModel):
    application_id: UUID
    status: Literal["withdrawn"] = "withdrawn"


@router.post("/{application_id}/withdraw", response_model=ApplicationWithdrawal)
def withdraw_my_application(
    application_id: UUID,
    response: Response,
    account: Account = Depends(get_my_account),
) -> ApplicationWithdrawal:
    response.headers.update(PRIVATE_HEADERS)

    try:
        with db_connection() as connection, connection.transaction():
            row = connection.execute(LOCK_APPLICATION_SQL, (application_id, account.id)).fetchone()
            if row is None:
                raise HTTPException(404, "Application not found.", headers=PRIVATE_HEADERS)

            (current_status,) = row
            if current_status == "withdrawn":
                return ApplicationWithdrawal(application_id=application_id)
            if current_status not in WITHDRAWABLE_STAGES:
                raise HTTPException(
                    409, "This application can no longer be withdrawn.", headers=PRIVATE_HEADERS
                )

            connection.execute(WITHDRAW_APPLICATION_SQL, (application_id, account.id))
            connection.execute(
                RECORD_WITHDRAWAL_SQL,
                (application_id, account.id, current_status, WITHDRAWAL_REASON),
            )
            cancel_future_interviews(connection, application_id, account.id, "The application was withdrawn.")
    except (psycopg.Error, KeyError) as error:
        logger.warning("Application withdrawal failed (%s)", type(error).__name__)
        raise HTTPException(503, "Could not withdraw the application.", headers=PRIVATE_HEADERS) from error

    return ApplicationWithdrawal(application_id=application_id)
