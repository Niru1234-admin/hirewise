"""Transactional interview records shared by scheduling and application stage changes."""

from datetime import UTC
from uuid import UUID

from fastapi import HTTPException
from psycopg.rows import dict_row

from interview_scheduling_models import RecruiterInterview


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
            where n.interview_id = i.id order by n.version desc limit 1) as notification_status,
           array(select n.kind from hirewise.interview_notification_outbox n
                 where n.interview_id = i.id and n.state = 'failed' order by n.version) as failed_notification_kinds
    {DETAIL_FROM}
    where i.application_id = %s
"""

CANCEL_SQL = """
    update hirewise.interviews
    set status = 'cancelled', cancelled_at = now(), cancellation_reason = %s, version = version + 1
    where id = %s
"""
FUTURE_BOOKINGS_SQL = """
    select i.id, i.candidate_id, i.interviewer_id, i.invited_at is not null, u.email
    from hirewise.interviews i
    join auth.users u on u.id = i.candidate_id
    where i.application_id = %s and i.status <> 'cancelled' and i.starts_at > statement_timestamp()
    for update of i
"""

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


def cancel_booking(connection, actor_id, application_id, interview_id, reason, *, published, recipient):
    if published and (not recipient or len(recipient) > 254):
        # Publication captured a recipient even if the linked account later loses its email.
        previous = connection.execute(
            """select recipient from hirewise.interview_notification_outbox
               where interview_id = %s order by version desc limit 1""",
            (interview_id,),
        ).fetchone()
        recipient = previous[0] if previous else None
    connection.execute(CANCEL_SQL, (reason, interview_id))
    return record_event(
        connection, actor_id, application_id, interview_id, "cancelled",
        notice="cancel" if published else None, recipient=recipient,
    )


def cancel_future_interviews(connection, application_id, actor_id, reason):
    """Cancel future bookings while the caller holds the application row lock."""
    bookings = connection.execute(FUTURE_BOOKINGS_SQL, (application_id,)).fetchall()
    if not bookings:
        return
    lock_participant_calendars(connection, bookings[0][1], *(booking[2] for booking in bookings))
    for interview_id, _, _, published, recipient in bookings:
        cancel_booking(connection, actor_id, application_id, interview_id, reason, published=published, recipient=recipient)
