"""Candidate consent, scoped follow-ups, and audited release to a booking."""

from contextlib import contextmanager
from uuid import UUID

from fastapi import APIRouter, Depends
from psycopg.types.json import Jsonb

from account import Account, get_my_account
from interview_ai import CONTACT_DETAIL, DraftUnavailable, generate_follow_ups
from interview_materials import (
    PrivatePreparationRoute, approved_material, fail, generation_failed,
    material_workspace, one, preparation_transaction, require_revision, rows,
)
from interview_materials_models import (
    INTERVIEW_NOTICE, INTERVIEW_PURPOSE, BookingPreparation, Consent, ConsentRequest,
    FollowUpRequest, FollowUpWorkspace, GenerateFollowUps, MaterialRelease, ReleaseRequest,
    SaveFollowUps, validate_questions,
)
from interview_scheduling import RECRUITER_PATH, application_context
from screening_consent import ai_allowed
from staff import require_recruiter

router = APIRouter(route_class=PrivatePreparationRoute, tags=["interview-preparation"])
CONSENT_PATH = "/api/me/applications/{application_id}/interview-ai-consent"
BOOKING_PATH = RECRUITER_PATH + "/{interview_id}"
BOOKING_SQL = """
    select i.id, i.application_id, i.plan_version_id, i.round_number, i.version as interview_version,
           i.starts_at, i.status, p.version as plan_version, r.title as round_title, r.kind as round_kind
    from hirewise.interviews i
    join hirewise.vacancy_interview_plan_versions p on p.id = i.plan_version_id
    join hirewise.vacancy_interview_rounds r on r.plan_version_id = i.plan_version_id
        and r.round_number = i.round_number
    where i.id = %s and i.application_id = %s
"""
FOLLOW_UP_DRAFT = """
    select revision, questions, source, model, consent_revision, updated_at, updated_by
    from hirewise.interview_follow_up_drafts where interview_id = %s and materials_version_id = %s
"""
FOLLOW_UP_VERSIONS = """
    select id, version, draft_revision, questions, source, model, consent_revision, approved_at, approved_by
    from hirewise.interview_follow_up_versions where interview_id = %s and materials_version_id = %s
"""
RELEASES = """
    select revision, materials_version_id, follow_up_version_id, booking_version, reason, released_by, released_at
    from hirewise.interview_material_releases where interview_id = %s order by revision desc
"""
SAVE_FOLLOW_UP = """
    insert into hirewise.interview_follow_up_drafts
        (interview_id, application_id, plan_version_id, round_number, materials_version_id,
         revision, questions, source, model, consent_revision, updated_by)
    values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    on conflict (interview_id, materials_version_id) do update
        set revision = excluded.revision, questions = excluded.questions, source = excluded.source,
            model = excluded.model, consent_revision = excluded.consent_revision,
            updated_by = excluded.updated_by, updated_at = clock_timestamp()
"""


def consent_state(connection, application_id):
    return one(connection, """
        select a.ai_consent, c.choice, c.notice_version, coalesce(c.revision, 0) as revision, c.recorded_at
        from hirewise.applications a
        left join lateral (
            select choice, notice_version, revision, recorded_at from hirewise.interview_ai_consent_events
            where application_id = a.id order by revision desc limit 1
        ) c on true
        where a.id = %s
    """, (application_id,))


def current_ai_consent(consent):
    return (
        ai_allowed(consent["ai_consent"]) and consent["choice"] == "accepted"
        and consent["notice_version"] == INTERVIEW_NOTICE
    )


def consent_response(consent):
    return Consent(
        choice=consent["choice"], notice_version=INTERVIEW_NOTICE, recorded_notice_version=consent["notice_version"],
        revision=consent["revision"], recorded_at=consent["recorded_at"],
        screening_ai_allowed=ai_allowed(consent["ai_consent"]),
    )


def own_application(connection, application_id, candidate_id, *, write=False):
    query = "select 1 from hirewise.applications where id = %s and candidate_id = %s"
    if connection.execute(query + (" for update" if write else " for share"), (application_id, candidate_id)).fetchone() is None:
        raise fail(404, "not_found", "Application not found.")


@router.get(CONSENT_PATH, response_model=Consent)
def get_interview_consent(application_id: UUID, candidate: Account = Depends(get_my_account)):
    with preparation_transaction() as connection:
        own_application(connection, application_id, candidate.id)
        return consent_response(consent_state(connection, application_id))


@router.put(CONSENT_PATH, response_model=Consent)
def save_interview_consent(application_id: UUID, request: ConsentRequest, candidate: Account = Depends(get_my_account)):
    with preparation_transaction() as connection:
        own_application(connection, application_id, candidate.id, write=True)
        consent = consent_state(connection, application_id)
        if consent["revision"] != request.expected_revision:
            raise fail(409, "stale_consent", "Your consent choice changed. Reload before continuing.")
        if (consent["choice"], consent["notice_version"]) != (request.choice, request.notice_version):
            connection.execute("""
                insert into hirewise.interview_ai_consent_events
                    (application_id, candidate_id, revision, purpose, notice_version, choice)
                values (%s, %s, %s, %s, %s, %s)
            """, (application_id, candidate.id, consent["revision"] + 1, INTERVIEW_PURPOSE, request.notice_version, request.choice))
        return consent_response(consent_state(connection, application_id))


def current_release(connection, interview_id):
    return one(connection, RELEASES + " limit 1", (interview_id,))


def interview_scope(booking):
    return booking["plan_version_id"], booking["round_number"]


def booking_context(connection, recruiter_id, vacancy_id, application_id, interview_id, *, write=False):
    application = application_context(connection, recruiter_id, vacancy_id, application_id, write=write, plan=write)
    booking = one(connection, BOOKING_SQL + (" for update of i" if write else " for share of i"), (interview_id, application_id))
    if booking is None:
        raise fail(404, "not_found", "Interview booking not found.")
    return booking, application[0], current_release(connection, interview_id)


def can_prepare(connection, booking, stage):
    if stage != "shortlisted" or booking["status"] == "cancelled":
        return False
    (eligible,) = connection.execute("""
        select %s > clock_timestamp() and not exists (
            select 1 from hirewise.interview_preparation_freezes where interview_id = %s
        )
    """, (booking["starts_at"], booking["id"])).fetchone()
    return eligible


def require_preparation(connection, booking, stage, release, expected_revision):
    if (release["revision"] if release else 0) != expected_revision:
        raise fail(409, "stale_preparation", "The preparation release changed. Reload before continuing.")
    if not can_prepare(connection, booking, stage):
        raise fail(409, "preparation_closed", "Preparation is closed for this booking.")


def round_workspace(connection, booking):
    return material_workspace(connection, {
        "plan_version_id": booking["plan_version_id"], "round_number": booking["round_number"],
        "title": booking["round_title"], "kind": booking["round_kind"],
    })


def available_material(connection, booking, release, version_id):
    if release and release["materials_version_id"] == version_id:
        return approved_material(connection, interview_scope(booking), version_id)
    workspace = round_workspace(connection, booking)
    current = workspace["latest_approval"]
    if workspace["status"] != "approved" or current["id"] != version_id:
        raise fail(409, "materials_require_approval", "Select the current approved materials for this round.")
    return current


def visible_follow_up(item, consent):
    if item is None:
        return None
    suppressed = item["source"] == "ollama" and (
        not current_ai_consent(consent) or item["consent_revision"] != consent["revision"]
    )
    return {**item, "questions": None if suppressed else item["questions"], "suppressed": suppressed}


def released_follow_ups(connection, interview_id, application_id, release):
    """Read the pinned follow-ups through the current consent gate."""
    if release is None or release["follow_up_version_id"] is None:
        return None
    item = one(connection, FOLLOW_UP_VERSIONS + " and id = %s", (
        interview_id, release["materials_version_id"], release["follow_up_version_id"],
    ))
    visible = visible_follow_up(item, consent_state(connection, application_id))
    if visible and not visible["suppressed"]:
        return {"version_id": visible["id"], "version": visible["version"], "questions": visible["questions"]}
    return None


@router.get(BOOKING_PATH + "/materials", response_model=BookingPreparation)
def booking_materials(vacancy_id: UUID, application_id: UUID, interview_id: UUID,
                      recruiter: Account = Depends(require_recruiter)):
    with preparation_transaction() as connection:
        booking, stage, release = booking_context(connection, recruiter.id, vacancy_id, application_id, interview_id)
        workspace = round_workspace(connection, booking)
        return {
            "booking": booking, "can_release": can_prepare(connection, booking, stage),
            "preparation_revision": release["revision"] if release else 0,
            "round_materials_status": workspace["status"],
            "available_materials": workspace["latest_approval"] if workspace["status"] == "approved" else None,
            "released_materials": approved_material(
                connection, interview_scope(booking), release["materials_version_id"],
            ) if release else None,
            "release": release,
            "released_follow_ups": released_follow_ups(connection, interview_id, application_id, release),
            "release_history": rows(connection, RELEASES, (interview_id,)),
        }


def follow_up_workspace(connection, interview_id, materials_version_id, consent):
    scope = (interview_id, materials_version_id)
    draft = one(connection, FOLLOW_UP_DRAFT, scope)
    versions = rows(connection, FOLLOW_UP_VERSIONS + " order by version desc", scope)
    latest = versions[0] if versions else None
    return {
        "draft": visible_follow_up(draft, consent), "latest_approval": visible_follow_up(latest, consent),
        "versions": [visible_follow_up(item, consent) for item in versions],
        "ai_allowed": current_ai_consent(consent),
    }


@router.get(BOOKING_PATH + "/follow-ups", response_model=FollowUpWorkspace)
def read_follow_ups(vacancy_id: UUID, application_id: UUID, interview_id: UUID, materials_version_id: UUID,
                    recruiter: Account = Depends(require_recruiter)):
    with preparation_transaction() as connection:
        booking, _, _ = booking_context(connection, recruiter.id, vacancy_id, application_id, interview_id)
        approved_material(connection, interview_scope(booking), materials_version_id)
        return follow_up_workspace(connection, interview_id, materials_version_id, consent_state(connection, application_id))


def follow_up_context(connection, recruiter_id, ids, request, *, write=False):
    booking, stage, release = booking_context(connection, recruiter_id, *ids, write=write)
    require_preparation(connection, booking, stage, release, request.expected_preparation_revision)
    materials = available_material(connection, booking, release, request.materials_version_id)
    consent = consent_state(connection, booking["application_id"])
    draft = one(connection, FOLLOW_UP_DRAFT, (booking["id"], materials["id"]))
    require_revision(draft, request.expected_revision)
    return booking, materials, consent, draft


def save_follow_up(connection, booking, materials, draft, questions, source, model, consent_revision, recruiter_id):
    try:
        validate_questions(questions, {UUID(criterion["id"]) for criterion in materials["criteria"]})
    except ValueError:
        raise fail(422, "invalid_questions", "Use distinct questions linked to criteria in the approved rubric.") from None
    data = [question.model_dump(mode="json") for question in questions]
    if draft and (data, source, model, consent_revision) == (
        draft["questions"], draft["source"], draft["model"], draft["consent_revision"],
    ):
        return
    connection.execute(SAVE_FOLLOW_UP, (
        booking["id"], booking["application_id"], *interview_scope(booking), materials["id"],
        draft["revision"] + 1 if draft else 1, Jsonb(data), source, model, consent_revision, recruiter_id,
    ))


def consent_required():
    return fail(409, "ai_consent_required", "Personalized AI requires both consent choices. Use manual follow-ups for this booking.")


def scoped_candidate_facts(request: GenerateFollowUps, booking, materials):
    evidence = request.candidate_evidence
    facts = []
    if evidence is not None:
        criterion_ids = {UUID(criterion["id"]) for criterion in materials["criteria"]}
        if (evidence.interview_id, evidence.application_id) != (booking["id"], booking["application_id"]) or any(
            fact.criterion_id not in criterion_ids for fact in evidence.facts
        ):
            raise fail(422, "invalid_candidate_evidence", "Use this booking, application and approved rubric for candidate evidence.")
        facts = evidence.facts
    # Legacy notes have no verified competency links, so they cannot support a past-action question.
    for text in request.job_related_facts or [fact.text for fact in facts]:
        if CONTACT_DETAIL.search(" ".join(text.split())):
            raise fail(422, "identifying_details", "Use job-related facts without contact details or links.")
    return facts


@router.put(BOOKING_PATH + "/follow-ups/draft", response_model=FollowUpWorkspace)
def edit_follow_ups(vacancy_id: UUID, application_id: UUID, interview_id: UUID, request: SaveFollowUps,
                    recruiter: Account = Depends(require_recruiter)):
    ids = vacancy_id, application_id, interview_id
    with preparation_transaction() as connection:
        booking, materials, consent, draft = follow_up_context(connection, recruiter.id, ids, request, write=True)
        source, model, consent_revision = "manual", None, None
        if draft and draft["source"] == "ollama":
            if request.start_manual:
                previous = {" ".join(item["text"].split()).casefold() for item in draft["questions"]}
                if any(" ".join(item.text.split()).casefold() in previous for item in request.questions):
                    raise fail(422, "fresh_manual_required", "Write new questions when starting a manual draft.")
            else:
                if visible_follow_up(draft, consent)["suppressed"]:
                    raise consent_required()
                source, model, consent_revision = "ollama", draft["model"], draft["consent_revision"]
        save_follow_up(connection, booking, materials, draft, request.questions, source, model, consent_revision, recruiter.id)
        return follow_up_workspace(connection, interview_id, materials["id"], consent)


@router.post(BOOKING_PATH + "/follow-ups/generate", response_model=FollowUpWorkspace)
def generate_booking_follow_ups(vacancy_id: UUID, application_id: UUID, interview_id: UUID, request: GenerateFollowUps,
                               recruiter: Account = Depends(require_recruiter)):
    ids = vacancy_id, application_id, interview_id
    with preparation_transaction() as connection:
        booking, materials, consent, _ = follow_up_context(connection, recruiter.id, ids, request)
        if not current_ai_consent(consent):
            raise consent_required()
        revision = consent["revision"]
        facts = scoped_candidate_facts(request, booking, materials)

    @contextmanager
    def dispatch_guard():
        with preparation_transaction() as connection:
            _, _, current_consent, _ = follow_up_context(connection, recruiter.id, ids, request)
            if not current_ai_consent(current_consent) or current_consent["revision"] != revision:
                raise consent_required()
            yield

    try:
        questions, model = generate_follow_ups(facts, materials["criteria"], booking["round_title"], dispatch_guard)
    except DraftUnavailable:
        raise generation_failed() from None
    with preparation_transaction() as connection:
        booking, materials, consent, draft = follow_up_context(connection, recruiter.id, ids, request, write=True)
        if not current_ai_consent(consent) or consent["revision"] != revision:
            raise consent_required()
        save_follow_up(connection, booking, materials, draft, questions, "ollama", model, revision, recruiter.id)
        return follow_up_workspace(connection, interview_id, materials["id"], consent)


@router.post(BOOKING_PATH + "/follow-ups/approve", response_model=FollowUpWorkspace)
def approve_follow_ups(vacancy_id: UUID, application_id: UUID, interview_id: UUID, request: FollowUpRequest,
                       recruiter: Account = Depends(require_recruiter)):
    with preparation_transaction() as connection:
        booking, materials, consent, draft = follow_up_context(
            connection, recruiter.id, (vacancy_id, application_id, interview_id), request, write=True,
        )
        if draft is None:
            raise fail(409, "draft_required", "Save a follow-up draft before approving it.")
        if visible_follow_up(draft, consent)["suppressed"]:
            raise consent_required()
        workspace = follow_up_workspace(connection, interview_id, materials["id"], consent)
        latest = workspace["latest_approval"]
        if not latest or latest["draft_revision"] != draft["revision"]:
            connection.execute("""
                insert into hirewise.interview_follow_up_versions
                    (interview_id, application_id, plan_version_id, round_number, materials_version_id,
                     version, draft_revision, questions, source, model, consent_revision, approved_by)
                values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                interview_id, application_id, *interview_scope(booking), materials["id"],
                latest["version"] + 1 if latest else 1, draft["revision"], Jsonb(draft["questions"]),
                draft["source"], draft["model"], draft["consent_revision"], recruiter.id,
            ))
        return follow_up_workspace(connection, interview_id, materials["id"], consent)


@router.post(BOOKING_PATH + "/materials/release", response_model=MaterialRelease)
def release_materials(vacancy_id: UUID, application_id: UUID, interview_id: UUID, request: ReleaseRequest,
                      recruiter: Account = Depends(require_recruiter)):
    with preparation_transaction() as connection:
        booking, stage, release = booking_context(
            connection, recruiter.id, vacancy_id, application_id, interview_id, write=True,
        )
        if booking["interview_version"] != request.expected_interview_version:
            raise fail(409, "stale_booking", "The interview booking changed. Reload before continuing.")
        require_preparation(connection, booking, stage, release, request.expected_preparation_revision)
        materials = available_material(connection, booking, release, request.materials_version_id)
        if release and (release["materials_version_id"], release["follow_up_version_id"]) == (
            materials["id"], request.follow_up_version_id,
        ):
            return release
        if release and not request.reason:
            raise fail(422, "replacement_reason_required", "Enter a reason for replacing the released materials.")
        if request.follow_up_version_id is not None:
            workspace = follow_up_workspace(connection, interview_id, materials["id"], consent_state(connection, application_id))
            approval, draft = workspace["latest_approval"], workspace["draft"]
            if not approval or approval["id"] != request.follow_up_version_id or approval["draft_revision"] != draft["revision"]:
                raise fail(409, "follow_ups_require_approval", "Select the current approved follow-ups for this booking.")
            if approval["suppressed"]:
                raise consent_required()
        connection.execute("""
            insert into hirewise.interview_material_releases
                (interview_id, application_id, plan_version_id, round_number, revision,
                 materials_version_id, follow_up_version_id, booking_version, reason, released_by)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (
            interview_id, application_id, *interview_scope(booking), request.expected_preparation_revision + 1,
            materials["id"], request.follow_up_version_id, booking["interview_version"],
            request.reason if release else None, recruiter.id,
        ))
        return current_release(connection, interview_id)
