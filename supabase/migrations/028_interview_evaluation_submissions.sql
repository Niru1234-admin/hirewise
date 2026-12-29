begin;
set local lock_timeout = '5s';
set local statement_timeout = '60s';

-- This row is also the submission audit event. The frozen release points to
-- the exact immutable materials, rubric and follow-up versions.
create table hirewise.interview_evaluation_submissions (
    interview_id uuid primary key,
    assignment_revision integer not null,
    preparation_revision integer not null,
    interview_version integer not null check (interview_version > 0),
    evaluation_id uuid not null unique,
    evaluation_revision integer not null,
    assessment_confirmed boolean not null check (assessment_confirmed),
    submitted_by uuid not null references auth.users(id),
    submitted_at timestamptz not null default clock_timestamp(),
    foreign key (evaluation_id, evaluation_revision)
        references hirewise.interview_evaluation_revisions(evaluation_id, revision),
    foreign key (interview_id, assignment_revision)
        references hirewise.interview_assignment_versions(interview_id, revision),
    foreign key (interview_id, preparation_revision)
        references hirewise.interview_preparation_freezes(interview_id, preparation_revision)
);

create function hirewise.guard_interview_evaluation_submission()
returns trigger language plpgsql set search_path = pg_catalog as $$
declare
    booked hirewise.interviews%rowtype;
    draft hirewise.interview_evaluation_drafts%rowtype;
    application_stage text;
    pinned_criteria jsonb;
    entry_count integer;
    scored_count integer;
begin
    select a.status into application_stage from hirewise.applications a
        join hirewise.interviews i on i.application_id = a.id
        where i.id = new.interview_id for share of a;
    select * into booked from hirewise.interviews where id = new.interview_id for update;
    select * into draft from hirewise.interview_evaluation_drafts where id = new.evaluation_id;

    if booked.id is null or booked.status <> 'invited' or booked.starts_at > clock_timestamp()
        or booked.version <> new.interview_version or booked.interviewer_id <> new.submitted_by
        or application_stage is distinct from 'shortlisted'
        or new.assignment_revision is distinct from (
            select revision from hirewise.interview_assignment_versions
            where interview_id = booked.id order by revision desc limit 1
        )
        or new.submitted_by is distinct from (
            select interviewer_id from hirewise.interview_assignment_versions
            where interview_id = booked.id and revision = new.assignment_revision
        )
        or draft.interview_id is distinct from new.interview_id
        or draft.assignment_revision is distinct from new.assignment_revision
        or draft.preparation_revision is distinct from new.preparation_revision
        or new.evaluation_revision is distinct from (
            select max(revision) from hirewise.interview_evaluation_revisions where evaluation_id = draft.id
        ) then
        raise exception 'Interview evaluation revisions or booking status have changed' using errcode = '23514';
    end if;

    perform 1 from hirewise.staff_roles role
        join hirewise.staff_account_directory directory using (user_id)
        where role.user_id = new.submitted_by and role.role = 'interviewer'
            and directory.deactivated_at is null for share of role, directory;
    if not found then
        raise exception 'Interview submission requires an active interviewer' using errcode = '23514';
    end if;

    select r.criteria into pinned_criteria
        from hirewise.interview_material_releases l
        join hirewise.interview_material_versions m on m.id = l.materials_version_id
        join hirewise.interview_rubric_versions r on r.id = m.rubric_version_id
        where l.interview_id = booked.id and l.revision = new.preparation_revision;

    select count(*), count(*) filter (where e.score is not null and e.notes ~ '[^[:space:]]'
            and exists (select 1 from jsonb_array_elements(pinned_criteria) as criterion
                        where (criterion->>'id')::uuid = e.criterion_id))
        into entry_count, scored_count
        from hirewise.interview_evaluation_entries e
        where e.evaluation_id = draft.id and e.revision = new.evaluation_revision;

    if coalesce(jsonb_array_length(pinned_criteria), 0) = 0
        or entry_count <> jsonb_array_length(pinned_criteria) or scored_count <> entry_count then
        raise exception 'Every released criterion requires a score and supporting notes' using errcode = '23514';
    end if;

    new.submitted_at := clock_timestamp();
    return new;
end;
$$;

create function hirewise.guard_finalized_evaluation_inserts()
returns trigger language plpgsql set search_path = pg_catalog as $$
begin
    -- Serialize entry and revision inserts with submission, including through the backend role.
    perform 1 from hirewise.interviews i
        join hirewise.interview_evaluation_drafts d on d.interview_id = i.id
        where d.id = new.evaluation_id for update of i;
    if exists (select 1 from hirewise.interview_evaluation_submissions where evaluation_id = new.evaluation_id) then
        raise exception 'Submitted interview evaluations are immutable' using errcode = '23514';
    end if;
    return new;
end;
$$;

create trigger guard_interview_evaluation_submission before insert on hirewise.interview_evaluation_submissions
    for each row execute function hirewise.guard_interview_evaluation_submission();
create trigger immutable_interview_evaluation_submission before update or delete on hirewise.interview_evaluation_submissions
    for each row execute function hirewise.reject_interview_history_mutation();
create trigger protect_submitted_evaluation_revisions before insert on hirewise.interview_evaluation_revisions
    for each row execute function hirewise.guard_finalized_evaluation_inserts();
create trigger protect_submitted_evaluation_entries before insert on hirewise.interview_evaluation_entries
    for each row execute function hirewise.guard_finalized_evaluation_inserts();

alter table hirewise.interview_evaluation_submissions enable row level security;
revoke all on table hirewise.interview_evaluation_submissions from public, anon, authenticated;
revoke all on function hirewise.guard_interview_evaluation_submission(),
    hirewise.guard_finalized_evaluation_inserts() from public, anon, authenticated;

commit;
