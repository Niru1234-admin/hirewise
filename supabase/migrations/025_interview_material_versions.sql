begin;
set local lock_timeout = '5s';
set local statement_timeout = '60s';

create table hirewise.interview_material_drafts (
    plan_version_id uuid not null,
    round_number integer not null,
    revision integer not null check (revision > 0),
    questions jsonb not null check (jsonb_typeof(questions) = 'array'),
    criteria jsonb not null check (jsonb_typeof(criteria) = 'array'),
    source text not null check (source in ('manual', 'ollama')),
    model text,
    copied_from_materials_version_id uuid,
    updated_by uuid not null references auth.users(id),
    updated_at timestamptz not null default clock_timestamp(),
    primary key (plan_version_id, round_number),
    foreign key (plan_version_id, round_number)
        references hirewise.vacancy_interview_rounds(plan_version_id, round_number),
    check ((source = 'ollama') = (model is not null))
);

create table hirewise.interview_rubric_versions (
    id uuid primary key default gen_random_uuid(),
    plan_version_id uuid not null,
    round_number integer not null,
    version integer not null check (version > 0),
    previous_rubric_version_id uuid,
    compatibility_group_id uuid not null default gen_random_uuid(),
    compatibility_reason text not null check (compatibility_reason in ('initial', 'criteria_changed')),
    criteria jsonb not null check (jsonb_typeof(criteria) = 'array'),
    scale_id text not null check (scale_id = 'interview-0-5-v1'),
    approved_by uuid not null references auth.users(id),
    approved_at timestamptz not null default clock_timestamp(),
    unique (id, plan_version_id, round_number),
    unique (plan_version_id, round_number, version),
    unique (compatibility_group_id),
    foreign key (plan_version_id, round_number)
        references hirewise.interview_material_drafts(plan_version_id, round_number),
    foreign key (previous_rubric_version_id, plan_version_id, round_number)
        references hirewise.interview_rubric_versions(id, plan_version_id, round_number),
    check (
        (version = 1 and previous_rubric_version_id is null and compatibility_reason = 'initial')
        or (version > 1 and previous_rubric_version_id is not null and compatibility_reason = 'criteria_changed')
    )
);

create table hirewise.interview_material_versions (
    id uuid primary key default gen_random_uuid(),
    plan_version_id uuid not null,
    round_number integer not null,
    version integer not null check (version > 0),
    draft_revision integer not null check (draft_revision > 0),
    rubric_version_id uuid not null,
    questions jsonb not null check (jsonb_typeof(questions) = 'array'),
    source text not null check (source in ('manual', 'ollama')),
    model text,
    copied_from_materials_version_id uuid references hirewise.interview_material_versions(id),
    approved_by uuid not null references auth.users(id),
    approved_at timestamptz not null default clock_timestamp(),
    unique (id, plan_version_id, round_number),
    unique (plan_version_id, round_number, version),
    unique (plan_version_id, round_number, draft_revision),
    foreign key (rubric_version_id, plan_version_id, round_number)
        references hirewise.interview_rubric_versions(id, plan_version_id, round_number),
    check ((source = 'ollama') = (model is not null))
);

alter table hirewise.interview_material_drafts
    add foreign key (copied_from_materials_version_id) references hirewise.interview_material_versions(id);

alter table hirewise.applications
    add constraint applications_interview_consent_owner_unique unique (id, candidate_id);

create table hirewise.interview_ai_consent_events (
    application_id uuid not null,
    candidate_id uuid not null,
    revision integer not null check (revision > 0),
    purpose text not null check (purpose = 'personalized_interview_preparation'),
    notice_version text not null check (char_length(btrim(notice_version)) between 1 and 80),
    choice text not null check (choice in ('accepted', 'declined')),
    recorded_at timestamptz not null default clock_timestamp(),
    primary key (application_id, revision),
    foreign key (application_id, candidate_id) references hirewise.applications(id, candidate_id)
);

create function hirewise.reject_interview_history_mutation()
returns trigger language plpgsql set search_path = pg_catalog as $$
begin
    raise exception 'Interview preparation history is immutable' using errcode = '23514';
end;
$$;

create trigger immutable_interview_rubric before update or delete on hirewise.interview_rubric_versions
    for each row execute function hirewise.reject_interview_history_mutation();
create trigger immutable_interview_materials before update or delete on hirewise.interview_material_versions
    for each row execute function hirewise.reject_interview_history_mutation();
create trigger immutable_interview_consent before update or delete on hirewise.interview_ai_consent_events
    for each row execute function hirewise.reject_interview_history_mutation();

alter table hirewise.interview_material_drafts enable row level security;
alter table hirewise.interview_rubric_versions enable row level security;
alter table hirewise.interview_material_versions enable row level security;
alter table hirewise.interview_ai_consent_events enable row level security;
revoke all on table hirewise.interview_material_drafts, hirewise.interview_rubric_versions,
    hirewise.interview_material_versions, hirewise.interview_ai_consent_events from public, anon, authenticated;
revoke all on function hirewise.reject_interview_history_mutation() from public, anon, authenticated;

commit;
