"""Save versioned interviewer drafts and finalize and review completed evaluations."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from account import Account, get_my_account
from interview_evaluation_models import (
    EvaluationEntry, EvaluationMaterials, EvaluationPermissions, EvaluationSubmission, InterviewEvaluationWorkspace, SavedEvaluation,
    SaveInterviewEvaluation, SubmitInterviewEvaluation, SubmittedEvaluationReview,
)
from interview_lifecycle import DETAIL_COLUMNS, DETAIL_FROM
from interview_materials import PrivatePreparationRoute, approved_material, fail, one, preparation_transaction, rows
from interview_preparation import BOOKING_PATH, booking_context, current_release, interview_scope, released_follow_ups
from interview_scheduling import ACTIVE_INTERVIEWER_SQL, INTERVIEWER_PATH
from staff import require_recruiter

router = APIRouter(route_class=PrivatePreparationRoute, tags=["interview-evaluation"])
PATH = INTERVIEWER_PATH + "/{interview_id}/evaluation"

BOOKING_SQL = f"""
    select {DETAIL_COLUMNS}, concat_ws(' ', a.first_name, a.last_name) as candidate_name,
           i.version, i.application_id, i.plan_version_id, a.status as application_status
    {DETAIL_FROM}
    join hirewise.applications a on a.id = i.application_id
    where i.id = %s and i.interviewer_id = %s
"""
LATEST_DRAFT_SQL = """
    select d.id, r.revision, r.updated_at
    from hirewise.interview_evaluation_drafts d
    join hirewise.interview_evaluation_revisions r on r.evaluation_id = d.id
    where d.interview_id = %s and d.assignment_revision = %s and d.preparation_revision = %s
    order by r.revision desc limit 1
"""


def submission_for_booking(connection, interview_id):
    row = one(connection, """
        select s.*, l.materials_version_id
        from hirewise.interview_evaluation_submissions s
        join hirewise.interview_material_releases l
            on l.interview_id = s.interview_id and l.revision = s.preparation_revision
        where s.interview_id = %s
    """, (interview_id,))
    return EvaluationSubmission(**row) if row else None


def interview_not_found():
    return fail(404, "not_found", "Interview not found.")


def evaluation_context(connection, interview_id, interviewer_id, *, write=False):
    # Scheduling locks the application before the booking and the interviewer role.
    # Holding the application lock also serializes reads with interview consent changes.
    application = connection.execute("""
        select 1 from hirewise.applications a
        where exists (
            select 1 from hirewise.interviews i
            where i.id = %s and i.interviewer_id = %s and i.application_id = a.id
        ) for share of a
    """, (interview_id, interviewer_id)).fetchone()
    if application is None:
        raise interview_not_found()
    booking = one(connection, BOOKING_SQL + (" for update of i" if write else " for share of i"),
                  (interview_id, interviewer_id))
    if booking is None or connection.execute(ACTIVE_INTERVIEWER_SQL, (interviewer_id,)).fetchone() is None:
        raise interview_not_found()
    assignment = connection.execute("""
        select revision, interviewer_id from hirewise.interview_assignment_versions
        where interview_id = %s order by revision desc limit 1
    """, (interview_id,)).fetchone()
    if assignment is None or assignment[1] != interviewer_id:
        raise interview_not_found()
    return booking, assignment[0], current_release(connection, interview_id)


def read_evaluation(connection, saved, materials, follow_ups, submission=None):
    entries = rows(connection, """
        select criterion_id, score, notes from hirewise.interview_evaluation_entries
        where evaluation_id = %s and revision = %s
    """, (saved["id"], saved["revision"]))
    positions = {UUID(criterion["id"]): index for index, criterion in enumerate(materials["criteria"])}
    return SavedEvaluation(
        **saved, materials_version_id=materials["id"], rubric_version_id=materials["rubric_version_id"],
        follow_up_version_id=follow_ups["version_id"] if follow_ups else None,
        entries=sorted(entries, key=lambda entry: positions.get(entry["criterion_id"], len(positions))),
        state="submitted" if submission else "draft",
        submitted_at=submission.submitted_at if submission else None,
        submitted_by=submission.submitted_by if submission else None,
    )


def read_submitted_evaluation(connection, submission, materials, follow_ups):
    saved = one(connection, """
        select evaluation_id as id, revision, updated_at from hirewise.interview_evaluation_revisions
        where evaluation_id = %s and revision = %s
    """, (submission.evaluation_id, submission.evaluation_revision))
    return read_evaluation(connection, saved, materials, follow_ups, submission)


def permissions(booking, materials_state, draft, materials, submission=None):
    if materials_state != "ready":
        return EvaluationPermissions(can_save=False, save_blockers=[materials_state], submit_blockers=[materials_state])
    if submission:
        return EvaluationPermissions(
            can_save=False, save_blockers=["already_submitted"], submit_blockers=["already_submitted"],
        )
    if booking["status"] != "invited":
        return EvaluationPermissions(can_save=False, save_blockers=["not_invited"], submit_blockers=["not_invited"])
    submit_blockers = []
    if booking["starts_at"] > datetime.now(UTC):
        submit_blockers.append("interview_not_started")
    criteria = {criterion.id for criterion in materials.criteria}
    if (draft is None or not criteria or {entry.criterion_id for entry in draft.entries} != criteria
            or any(entry.score is None or not entry.notes.strip() for entry in draft.entries)):
        submit_blockers.append("incomplete_evaluation")
    return EvaluationPermissions(can_save=True, can_submit=not submit_blockers, save_blockers=[],
                                 submit_blockers=submit_blockers)


def workspace(connection, booking, assignment_revision, release, submission):
    materials = follow_ups = draft = material_view = None
    if booking["status"] == "cancelled" or booking["application_status"] != "shortlisted":
        state = "unavailable"
    elif release is None:
        state = "not_prepared"
    else:
        state = "ready"
        materials = approved_material(connection, interview_scope(booking), release["materials_version_id"])
        material_view = EvaluationMaterials(**materials)
        follow_ups = released_follow_ups(connection, booking["id"], booking["application_id"], release)
        if submission and submission.assignment_revision == assignment_revision:
            draft = read_submitted_evaluation(connection, submission, materials, follow_ups)
        elif submission is None:
            saved = one(connection, LATEST_DRAFT_SQL, (booking["id"], assignment_revision, release["revision"]))
            if saved:
                draft = read_evaluation(connection, saved, materials, follow_ups)
    return InterviewEvaluationWorkspace(
        interview=booking, interview_version=booking["version"], assignment_revision=assignment_revision,
        preparation_revision=release["revision"] if release else 0, materials_state=state,
        materials=material_view, follow_ups=follow_ups, evaluation=draft,
        permissions=permissions(booking, state, draft, material_view, submission),
    )


def validate_revisions(request, booking, assignment_revision, release):
    if request.expected_assignment_revision != assignment_revision:
        raise fail(409, "stale_assignment", "The interview assignment changed. Reload before continuing.")
    if request.expected_interview_version != booking["version"]:
        raise fail(409, "stale_interview", "The interview changed. Reload before continuing.")
    if request.expected_preparation_revision != (release["revision"] if release else 0) or (
        release is not None and request.materials_version_id != release["materials_version_id"]
    ):
        raise fail(409, "stale_preparation", "The released materials changed. Reload before continuing.")


def already_submitted():
    return fail(409, "already_submitted", "This interview evaluation has already been submitted.")


def validated_entries(entries: list[EvaluationEntry], materials):
    expected = [criterion.id for criterion in materials.criteria]
    by_criterion = {entry.criterion_id: entry for entry in entries}
    if len(entries) != len(expected) or by_criterion.keys() != set(expected):
        raise fail(422, "invalid_entries", "Enter exactly one evaluation entry for each released criterion.")
    issues = [
        {"criterion_id": str(entry.criterion_id), "field": "notes", "code": "notes_required"}
        for entry in entries if entry.score is not None and not entry.notes.strip()
    ]
    if issues:
        raise HTTPException(422, {
            "code": "invalid_entries", "message": "Add supporting notes for each scored criterion.", "issues": issues,
        })
    return [by_criterion[criterion_id] for criterion_id in expected]


@router.get(PATH, response_model=InterviewEvaluationWorkspace)
def get_interview_evaluation(interview_id: UUID, interviewer: Account = Depends(get_my_account)):
    with preparation_transaction() as connection:
        context = evaluation_context(connection, interview_id, interviewer.id)
        return workspace(connection, *context, submission_for_booking(connection, interview_id))


@router.put(PATH, response_model=InterviewEvaluationWorkspace)
def save_interview_evaluation(interview_id: UUID, request: SaveInterviewEvaluation,
                              interviewer: Account = Depends(get_my_account)):
    with preparation_transaction() as connection:
        booking, assignment_revision, release = evaluation_context(connection, interview_id, interviewer.id, write=True)
        validate_revisions(request, booking, assignment_revision, release)
        if submission_for_booking(connection, interview_id):
            raise already_submitted()
        current = workspace(connection, booking, assignment_revision, release, None)
        if not current.permissions.can_save:
            raise fail(409, "evaluation_unavailable", "Draft scoring is unavailable for this interview.")
        draft = current.evaluation
        revision = draft.revision if draft else 0
        if request.expected_evaluation_revision != revision:
            raise fail(409, "stale_evaluation", "The evaluation has changed. Reload before saving.")
        entries = validated_entries(request.entries, current.materials)
        if draft is None:
            connection.execute("""
                insert into hirewise.interview_preparation_freezes (interview_id, preparation_revision)
                values (%s, %s) on conflict (interview_id) do nothing
            """, (interview_id, release["revision"]))
            (evaluation_id,) = connection.execute("""
                insert into hirewise.interview_evaluation_drafts (interview_id, assignment_revision, preparation_revision)
                values (%s, %s, %s) returning id
            """, (interview_id, assignment_revision, release["revision"])).fetchone()
        else:
            evaluation_id = draft.id
        revision += 1
        (updated_at,) = connection.execute("""
            insert into hirewise.interview_evaluation_revisions (evaluation_id, revision)
            values (%s, %s) returning updated_at
        """, (evaluation_id, revision)).fetchone()
        with connection.cursor() as cursor:
            cursor.executemany("""
                insert into hirewise.interview_evaluation_entries (evaluation_id, revision, criterion_id, score, notes)
                values (%s, %s, %s, %s, %s)
            """, [(evaluation_id, revision, entry.criterion_id, entry.score, entry.notes) for entry in entries])
        current.evaluation = SavedEvaluation(
            id=evaluation_id, revision=revision, materials_version_id=current.materials.id,
            rubric_version_id=current.materials.rubric_version_id,
            follow_up_version_id=current.follow_ups.version_id if current.follow_ups else None,
            entries=entries, updated_at=updated_at,
        )
        current.permissions = permissions(booking, current.materials_state, current.evaluation, current.materials)
        return current


@router.post(PATH + "/submit", response_model=EvaluationSubmission)
def submit_interview_evaluation(interview_id: UUID, request: SubmitInterviewEvaluation,
                                interviewer: Account = Depends(get_my_account)):
    with preparation_transaction() as connection:
        booking, assignment_revision, release = evaluation_context(connection, interview_id, interviewer.id, write=True)
        if not request.assessment_confirmed:
            raise fail(422, "confirmation_required", "Confirm that the assessment took place.")
        existing = submission_for_booking(connection, interview_id)
        if existing:
            if (existing.submitted_by == interviewer.id
                    and existing.assignment_revision == assignment_revision == request.expected_assignment_revision
                    and existing.interview_version == request.expected_interview_version
                    and existing.preparation_revision == request.expected_preparation_revision
                    and existing.evaluation_revision == request.expected_evaluation_revision
                    and existing.materials_version_id == request.materials_version_id):
                return existing
            raise already_submitted()

        validate_revisions(request, booking, assignment_revision, release)
        current = workspace(connection, booking, assignment_revision, release, None)
        saved = current.evaluation
        if request.expected_evaluation_revision != (saved.revision if saved else 0):
            raise fail(409, "stale_evaluation", "The evaluation changed. Reload before submitting.")
        if not current.permissions.can_submit:
            blocker = current.permissions.submit_blockers[0]
            message = {
                "interview_not_started": "The scheduled start must pass before you can submit the evaluation.",
                "incomplete_evaluation": "Save a score and supporting notes for every criterion before submitting.",
            }.get(blocker, "Submission is unavailable for this interview.")
            raise fail(409, blocker, message)

        connection.execute("""
            insert into hirewise.interview_evaluation_submissions
                (interview_id, assignment_revision, preparation_revision, interview_version,
                 evaluation_id, evaluation_revision, assessment_confirmed, submitted_by)
            values (%s, %s, %s, %s, %s, %s, %s, %s)
        """, (interview_id, assignment_revision, release["revision"], booking["version"],
              saved.id, saved.revision, request.assessment_confirmed, interviewer.id))
        return submission_for_booking(connection, interview_id)


@router.get(BOOKING_PATH + "/evaluation", response_model=SubmittedEvaluationReview | None)
def review_interview_evaluation(vacancy_id: UUID, application_id: UUID, interview_id: UUID,
                                recruiter: Account = Depends(require_recruiter)):
    with preparation_transaction() as connection:
        booking, _, _ = booking_context(connection, recruiter.id, vacancy_id, application_id, interview_id)
        submission = submission_for_booking(connection, interview_id)
        if submission is None:
            return None
        release = one(connection, """
            select materials_version_id, follow_up_version_id from hirewise.interview_material_releases
            where interview_id = %s and revision = %s
        """, (interview_id, submission.preparation_revision))
        materials = approved_material(connection, interview_scope(booking), submission.materials_version_id)
        follow_ups = released_follow_ups(connection, interview_id, application_id, release)
        return SubmittedEvaluationReview(submission=submission, materials=materials, follow_ups=follow_ups,
                                         evaluation=read_submitted_evaluation(connection, submission, materials, follow_ups))
