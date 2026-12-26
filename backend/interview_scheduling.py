from contextlib import contextmanager
from datetime import UTC, datetime
import logging
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from psycopg.rows import dict_row

from account import Account, get_my_account
from cv_uploads import db_connection
from interview_rounds import LATEST_PLAN_SQL, PLAN_ROUNDS_SQL
from interview_scheduling_models import (
    AssignedInterview, Booking, CancelInterview, InterviewDetails, InterviewRound,
    InterviewWorkspace, RecruiterInterview, RescheduleInterview, ScheduleInterview, VersionedChange,
)
from staff import require_recruiter
from vacancy_criteria import PRIVATE_HEADERS, read_assigned_description

logger = logging.getLogger(__name__)
RECRUITER_PATH = "/api/staff/recruiter/vacancies/{vacancy_id}/applicants/{application_id}/interviews"
CANDIDATE_PATH = "/api/me/applications/{application_id}/interviews"
INTERVIEWER_PATH = "/api/staff/interviewer/interviews"


class PrivateInterviewRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def private_handle(request: Request):
            try:
                response = await handle(request)
            except RequestValidationError:
                response = JSONResponse({"detail": "Check the interview details and try again."}, 422)
            except HTTPException as error:
                if error.status_code in (401, 403, 404):
                    logger.warning(
                        "Interview access denied method=%s route=%s status=%s",
                        request.method, self.path, error.status_code,
                    )
                response = JSONResponse({"detail": error.detail}, error.status_code, headers=error.headers)
            response.headers.update(PRIVATE_HEADERS)
            return response

        return private_handle


router = APIRouter(route_class=PrivateInterviewRoute, tags=["interviews"])

APPLICATION_SQL = """
    select a.status, a.candidate_id, u.email
    from hirewise.applications a
    left join auth.users u on u.id = a.candidate_id
    where a.vacancy_id = %s and a.id = %s
"""
INTERVIEWER_ROSTER_SQL = """
    select directory.user_id as id, coalesce(nullif(btrim(directory.display_name), ''), u.email) as name
    from hirewise.staff_roles role
    join hirewise.staff_account_directory directory using (user_id)
    join auth.users u on u.id = role.user_id
    where role.role = 'interviewer' and directory.deactivated_at is null
"""
ACTIVE_INTERVIEWER_SQL = INTERVIEWER_ROSTER_SQL + """
    and role.user_id = %s for share of role, directory
"""
DETAIL_COLUMNS = """
    i.id, v.title as vacancy_title, i.round_number, r.title as round_title,
    r.kind as round_kind, i.starts_at, i.ends_at, i.status,
    case when i.status <> 'cancelled' then i.meeting_url end as meeting_url,
    case when i.status <> 'cancelled' then i.location end as location,
    i.cancellation_reason
"""
DETAIL_FROM = """
    from hirewise.interviews i
    join hirewise.vacancies v on v.id = i.vacancy_id
    join hirewise.vacancy_interview_plan_versions p on p.id = i.plan_version_id
    join hirewise.vacancy_interview_rounds r
      on r.plan_version_id = i.plan_version_id and r.round_number = i.round_number
"""
RECRUITER_DETAILS_SQL = f"""
    select {DETAIL_COLUMNS}, i.interviewer_id, i.version, p.version as plan_version,
           (select n.state from hirewise.interview_notification_outbox n
            where n.interview_id = i.id order by n.version desc limit 1) as notification_status
    {DETAIL_FROM}
    where i.application_id = %s
"""
CANDIDATE_DETAILS_SQL = f"""
    select {DETAIL_COLUMNS}
    {DETAIL_FROM}
    where i.application_id = %s and i.candidate_id = %s and i.invited_at is not null
    order by i.starts_at, i.id
"""
ASSIGNED_DETAILS_SQL = f"""
    select {DETAIL_COLUMNS}, concat_ws(' ', a.first_name, a.last_name) as candidate_name
    {DETAIL_FROM}
    join hirewise.applications a on a.id = i.application_id
    where i.interviewer_id = %s
    order by i.starts_at, i.id
"""
LOCK_INTERVIEW_SQL = """
    select version, status, starts_at, invited_at, ends_at, interviewer_id, meeting_url, location
    from hirewise.interviews
    where application_id = %s and id = %s
    for update
"""
INSERT_INTERVIEW_SQL = """
    insert into hirewise.interviews (
        application_id, vacancy_id, candidate_id, plan_version_id, round_number,
        interviewer_id, starts_at, ends_at, meeting_url, location
    ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    returning id
"""
RESCHEDULE_SQL = """
    update hirewise.interviews
    set interviewer_id = %s, starts_at = %s, ends_at = %s, meeting_url = %s,
        location = %s, version = version + 1
    where id = %s
"""
INVITE_SQL = """
    update hirewise.interviews
    set status = 'invited', invited_at = now(), version = version + 1
    where id = %s
"""
CANCEL_SQL = """
    update hirewise.interviews
    set status = 'cancelled', cancelled_at = now(), cancellation_reason = %s, version = version + 1
    where id = %s
"""


@contextmanager
def scheduling_transaction():
    try:
        with db_connection() as connection, connection.transaction():
            connection.execute("set local lock_timeout = '5s'")
            connection.execute("set local statement_timeout = '10s'")
            yield connection
    except (psycopg.errors.UniqueViolation, psycopg.errors.ExclusionViolation) as error:
        constraint = error.diag.constraint_name
        if constraint == "interviews_active_application_round":
            raise HTTPException(409, "This application already has a booking for that round.") from None
        if constraint in ("interviews_interviewer_no_overlap", "interviews_candidate_no_overlap"):
            raise HTTPException(409, "The candidate or interviewer already has a booking in that time slot.") from None
        logger.error("Interview transaction failed (%s)", type(error).__name__)
        raise HTTPException(503, "Interview scheduling is temporarily unavailable.") from None
    except (psycopg.Error, KeyError) as error:
        logger.warning("Interview transaction failed (%s)", type(error).__name__)
        raise HTTPException(503, "Interview scheduling is temporarily unavailable.") from None


def application_context(connection, recruiter_id, vacancy_id, application_id, *, write=False, plan=False):
    read_assigned_description(connection, recruiter_id, vacancy_id, lock_for_approval=plan)
    query = APPLICATION_SQL + (" for no key update of a" if write else "")
    row = connection.execute(query, (vacancy_id, application_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Application not found.")
    return row


def can_schedule(application):
    stage, candidate_id, _ = application
    return stage == "shortlisted" and candidate_id is not None


def require_shortlisted(application):
    if not can_schedule(application):
        raise HTTPException(409, "Interview scheduling requires a shortlisted candidate with a linked account.")


def require_future(starts_at):
    if starts_at <= datetime.now(UTC):
        raise HTTPException(409, "The interview must start in the future.")


def require_active_interviewer(connection, interviewer_id, *, for_staff=False):
    if connection.execute(ACTIVE_INTERVIEWER_SQL, (interviewer_id,)).fetchone() is None:
        if for_staff:
            raise HTTPException(403, "Access denied.")
        raise HTTPException(409, "Select an active interviewer.")


def current_interview(connection, application_id, interview_id, expected_version):
    row = connection.execute(LOCK_INTERVIEW_SQL, (application_id, interview_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Interview not found.")
    if row[0] != expected_version:
        raise HTTPException(409, "The interview changed. Reload before continuing.")
    if row[1] == "cancelled":
        raise HTTPException(409, "This interview has been cancelled.")
    return row


def lock_participant_calendars(connection, *user_ids: UUID) -> None:
    # GiST exclusions enforce the invariant. Serializing shared calendars avoids
    # deadlocks between simultaneous conflicting writes to different vacancies.
    keys = connection.execute(
        """select distinct hashtextextended('hirewise.interview:' || user_id::text, 0) as lock_key
           from unnest(%s::uuid[]) as participants(user_id)
           order by lock_key""",
        (list(user_ids),),
    ).fetchall()
    for (key,) in keys:
        connection.execute("select pg_advisory_xact_lock(%s::bigint)", (key,))


def booking_values(booking: Booking):
    return booking.interviewer_id, booking.starts_at, booking.ends_at, booking.meeting_url, booking.location


def recruiter_interview(connection, application_id, interview_id):
    with connection.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute(RECRUITER_DETAILS_SQL + " and i.id = %s", (application_id, interview_id)).fetchone()
    return RecruiterInterview.model_validate(row)


def record_event(connection, actor_id, application_id, interview_id, action, *, notice=None, recipient=None):
    interview = recruiter_interview(connection, application_id, interview_id)
    connection.execute(
        """insert into hirewise.interview_audit (interview_id, version, action, actor_id)
           values (%s, %s, %s, %s)""",
        (interview_id, interview.version, action, actor_id),
    )
    if notice is None:
        return interview
    if not recipient:
        raise HTTPException(409, "The candidate account has no email address for this notification.")

    subject = {
        "invite": "Your HireWise interview invitation",
        "reschedule": "Your HireWise interview has been rescheduled",
        "cancel": "Your HireWise interview has been cancelled",
    }[notice]
    date_format = "%Y-%m-%d %H:%M UTC"
    starts = interview.starts_at.astimezone(UTC).strftime(date_format)
    ends = interview.ends_at.astimezone(UTC).strftime(date_format)
    message = (
        f"{subject}\n\nVacancy: {interview.vacancy_title}\n"
        f"Round {interview.round_number}: {interview.round_title}\nStart: {starts}\nEnd: {ends}\n"
    )
    if notice == "cancel":
        message += f"Reason: {interview.cancellation_reason}\n"
    else:
        message += f"Meeting: {interview.meeting_url or interview.location}\n"
    message += "\nSign in to HireWise to view your interview details."
    connection.execute(
        """insert into hirewise.interview_notification_outbox
             (interview_id, version, kind, recipient, subject, message)
           values (%s, %s, %s, %s, %s, %s)""",
        (interview_id, interview.version, notice, recipient, subject, message),
    )
    return interview.model_copy(update={"notification_status": "pending"})


@router.get(RECRUITER_PATH, response_model=InterviewWorkspace)
def get_recruiter_interviews(vacancy_id: UUID, application_id: UUID, recruiter: Account = Depends(require_recruiter)):
    with scheduling_transaction() as connection:
        application = application_context(connection, recruiter.id, vacancy_id, application_id)
        plan = connection.execute(LATEST_PLAN_SQL, (vacancy_id,)).fetchone()
        rounds = []
        if plan:
            rounds = [
                InterviewRound(round_number=number, title=title, kind=kind, required=required)
                for number, title, kind, required in connection.execute(PLAN_ROUNDS_SQL, (plan[0],))
            ]
        with connection.cursor(row_factory=dict_row) as cursor:
            interviews = cursor.execute(
                RECRUITER_DETAILS_SQL + " order by i.starts_at, i.id", (application_id,)
            ).fetchall()
            interviewers = cursor.execute(INTERVIEWER_ROSTER_SQL + " order by name, id").fetchall() if can_schedule(application) else []
        return InterviewWorkspace(
            interviews=interviews, interviewers=interviewers, plan_version=plan[1] if plan else 0,
            rounds=rounds, can_schedule=can_schedule(application),
        )


@router.post(RECRUITER_PATH, response_model=RecruiterInterview, status_code=201)
def schedule_interview(
    vacancy_id: UUID, application_id: UUID, booking: ScheduleInterview,
    recruiter: Account = Depends(require_recruiter),
):
    with scheduling_transaction() as connection:
        application = application_context(connection, recruiter.id, vacancy_id, application_id, write=True, plan=True)
        require_shortlisted(application)
        plan = connection.execute(LATEST_PLAN_SQL, (vacancy_id,)).fetchone()
        if not plan or plan[1] != booking.plan_version:
            raise HTTPException(409, "The interview plan changed. Reload before scheduling.")
        if connection.execute(
            """select 1 from hirewise.vacancy_interview_rounds where plan_version_id = %s and round_number = %s""",
            (plan[0], booking.round_number),
        ).fetchone() is None:
            raise HTTPException(422, "Select a round from the vacancy interview plan.")
        require_active_interviewer(connection, booking.interviewer_id)
        lock_participant_calendars(connection, application[1], booking.interviewer_id)
        require_future(booking.starts_at)
        (interview_id,) = connection.execute(
            INSERT_INTERVIEW_SQL,
            (application_id, vacancy_id, application[1], plan[0], booking.round_number, *booking_values(booking)),
        ).fetchone()
        return record_event(connection, recruiter.id, application_id, interview_id, "scheduled")


@router.post(RECRUITER_PATH + "/{interview_id}/invite", response_model=RecruiterInterview)
def invite_candidate(
    vacancy_id: UUID, application_id: UUID, interview_id: UUID, change: VersionedChange,
    recruiter: Account = Depends(require_recruiter),
):
    with scheduling_transaction() as connection:
        application = application_context(connection, recruiter.id, vacancy_id, application_id, write=True)
        require_shortlisted(application)
        current = current_interview(connection, application_id, interview_id, change.expected_version)
        if current[1] != "scheduled":
            raise HTTPException(409, "The candidate has already been invited.")
        require_active_interviewer(connection, current[5])
        lock_participant_calendars(connection, application[1], current[5])
        require_future(current[2])
        connection.execute(INVITE_SQL, (interview_id,))
        return record_event(
            connection, recruiter.id, application_id, interview_id, "invited", notice="invite", recipient=application[2],
        )


@router.post(RECRUITER_PATH + "/{interview_id}/reschedule", response_model=RecruiterInterview)
def reschedule_interview(
    vacancy_id: UUID, application_id: UUID, interview_id: UUID, change: RescheduleInterview,
    recruiter: Account = Depends(require_recruiter),
):
    with scheduling_transaction() as connection:
        application = application_context(connection, recruiter.id, vacancy_id, application_id, write=True)
        require_shortlisted(application)
        current = current_interview(connection, application_id, interview_id, change.expected_version)
        require_active_interviewer(connection, change.interviewer_id)
        lock_participant_calendars(connection, application[1], current[5], change.interviewer_id)
        require_future(current[2])
        require_future(change.starts_at)
        if booking_values(change) == (current[5], current[2], current[4], current[6], current[7]):
            raise HTTPException(409, "Change the interview arrangements before rescheduling.")
        connection.execute(RESCHEDULE_SQL, (*booking_values(change), interview_id))
        return record_event(
            connection, recruiter.id, application_id, interview_id, "rescheduled",
            notice="reschedule" if current[3] else None, recipient=application[2],
        )


@router.post(RECRUITER_PATH + "/{interview_id}/cancel", response_model=RecruiterInterview)
def cancel_interview(
    vacancy_id: UUID, application_id: UUID, interview_id: UUID, change: CancelInterview,
    recruiter: Account = Depends(require_recruiter),
):
    with scheduling_transaction() as connection:
        application = application_context(connection, recruiter.id, vacancy_id, application_id, write=True)
        current = current_interview(connection, application_id, interview_id, change.expected_version)
        lock_participant_calendars(connection, application[1], current[5])
        require_future(current[2])
        connection.execute(CANCEL_SQL, (change.reason, interview_id))
        return record_event(
            connection, recruiter.id, application_id, interview_id, "cancelled",
            notice="cancel" if current[3] else None, recipient=application[2],
        )


@router.get(CANDIDATE_PATH, response_model=list[InterviewDetails])
def get_candidate_interviews(application_id: UUID, candidate: Account = Depends(get_my_account)):
    with scheduling_transaction() as connection:
        if connection.execute(
            "select 1 from hirewise.applications where id = %s and candidate_id = %s",
            (application_id, candidate.id),
        ).fetchone() is None:
            raise HTTPException(404, "Application not found.")
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(CANDIDATE_DETAILS_SQL, (application_id, candidate.id)).fetchall()


@router.get(INTERVIEWER_PATH, response_model=list[AssignedInterview])
def get_assigned_interviews(interviewer: Account = Depends(get_my_account)):
    with scheduling_transaction() as connection:
        require_active_interviewer(connection, interviewer.id, for_staff=True)
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(ASSIGNED_DETAILS_SQL, (interviewer.id,)).fetchall()
