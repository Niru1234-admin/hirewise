begin;
set local lock_timeout = '5s';
set local statement_timeout = '60s';

alter table hirewise.interviews
    add constraint interviews_preparation_scope_unique unique (id, application_id, plan_version_id, round_number);

create table hirewise.interview_follow_up_drafts (
    interview_id uuid not null,
    application_id uuid not null,
    plan_version_id uuid not null,
    round_number integer not null,
    materials_version_id uuid not null,
    revision integer not null check (revision > 0),
    questions jsonb not null check (jsonb_typeof(questions) = 'array'),
    source text not null check (source in ('manual', 'ollama')),
    model text,
    consent_revision integer,
    updated_by uuid not null references auth.users(id),
    updated_at timestamptz not null default clock_timestamp(),
    primary key (interview_id, materials_version_id),
    foreign key (interview_id, application_id, plan_version_id, round_number)
        references hirewise.interviews(id, application_id, plan_version_id, round_number),
    foreign key (materials_version_id, plan_version_id, round_number)
        references hirewise.interview_material_versions(id, plan_version_id, round_number),
    foreign key (application_id, consent_revision)
        references hirewise.interview_ai_consent_events(application_id, revision),
    check ((source = 'ollama' and model is not null and consent_revision is not null)
        or (source = 'manual' and model is null and consent_revision is null))
);

create table hirewise.interview_follow_up_versions (
    id uuid primary key default gen_random_uuid(),
    interview_id uuid not null,
    application_id uuid not null,
    plan_version_id uuid not null,
    round_number integer not null,
    materials_version_id uuid not null,
    version integer not null check (version > 0),
    draft_revision integer not null check (draft_revision > 0),
    questions jsonb not null check (jsonb_typeof(questions) = 'array'),
    source text not null check (source in ('manual', 'ollama')),
    model text,
    consent_revision integer,
    approved_by uuid not null references auth.users(id),
    approved_at timestamptz not null default clock_timestamp(),
    unique (id, interview_id, materials_version_id),
    unique (interview_id, materials_version_id, version),
    unique (interview_id, materials_version_id, draft_revision),
    foreign key (interview_id, materials_version_id)
        references hirewise.interview_follow_up_drafts(interview_id, materials_version_id),
    foreign key (interview_id, application_id, plan_version_id, round_number)
        references hirewise.interviews(id, application_id, plan_version_id, round_number),
    foreign key (materials_version_id, plan_version_id, round_number)
        references hirewise.interview_material_versions(id, plan_version_id, round_number),
    foreign key (application_id, consent_revision)
        references hirewise.interview_ai_consent_events(application_id, revision),
    check ((source = 'ollama' and model is not null and consent_revision is not null)
        or (source = 'manual' and model is null and consent_revision is null))
);

create table hirewise.interview_material_releases (
    interview_id uuid not null,
    application_id uuid not null,
    plan_version_id uuid not null,
    round_number integer not null,
    revision integer not null check (revision > 0),
    materials_version_id uuid not null,
    follow_up_version_id uuid,
    booking_version integer not null check (booking_version > 0),
    reason text,
    released_by uuid not null references auth.users(id),
    released_at timestamptz not null default clock_timestamp(),
    primary key (interview_id, revision),
    foreign key (interview_id, application_id, plan_version_id, round_number)
        references hirewise.interviews(id, application_id, plan_version_id, round_number),
    foreign key (materials_version_id, plan_version_id, round_number)
        references hirewise.interview_material_versions(id, plan_version_id, round_number),
    foreign key (follow_up_version_id, interview_id, materials_version_id)
        references hirewise.interview_follow_up_versions(id, interview_id, materials_version_id),
    check ((revision = 1 and reason is null)
        or (revision > 1 and reason is not null and char_length(btrim(reason)) between 1 and 500))
);

-- The next batch inserts this marker in the same transaction as the first evaluation draft.
create table hirewise.interview_preparation_freezes (
    interview_id uuid primary key,
    preparation_revision integer not null,
    frozen_at timestamptz not null default clock_timestamp(),
    foreign key (interview_id, preparation_revision)
        references hirewise.interview_material_releases(interview_id, revision)
);

create function hirewise.guard_interview_preparation()
returns trigger language plpgsql set search_path = pg_catalog as $$
declare
    booked hirewise.interviews%rowtype;
    current_revision integer;
begin
    select * into booked from hirewise.interviews where id = new.interview_id for update;
    select coalesce(max(revision), 0) into current_revision
        from hirewise.interview_material_releases where interview_id = new.interview_id;

    if tg_table_name = 'interview_preparation_freezes' then
        if new.preparation_revision <> current_revision then
            raise exception 'Interview preparation revision has changed' using errcode = '23514';
        end if;
        return new;
    end if;

    if booked.status = 'cancelled' or booked.starts_at <= clock_timestamp()
        or booked.version <> new.booking_version or new.revision <> current_revision + 1
        or exists (select 1 from hirewise.interview_preparation_freezes where interview_id = new.interview_id) then
        raise exception 'Interview preparation cannot be released'
            using errcode = '23514', constraint = 'interview_release_state';
    end if;
    return new;
end;
$$;

create trigger guard_interview_material_release before insert on hirewise.interview_material_releases
    for each row execute function hirewise.guard_interview_preparation();
create trigger guard_interview_preparation_freeze before insert on hirewise.interview_preparation_freezes
    for each row execute function hirewise.guard_interview_preparation();
create trigger immutable_interview_follow_up before update or delete on hirewise.interview_follow_up_versions
    for each row execute function hirewise.reject_interview_history_mutation();
create trigger immutable_interview_release before update or delete on hirewise.interview_material_releases
    for each row execute function hirewise.reject_interview_history_mutation();
create trigger immutable_interview_freeze before update or delete on hirewise.interview_preparation_freezes
    for each row execute function hirewise.reject_interview_history_mutation();

alter table hirewise.interview_follow_up_drafts enable row level security;
alter table hirewise.interview_follow_up_versions enable row level security;
alter table hirewise.interview_material_releases enable row level security;
alter table hirewise.interview_preparation_freezes enable row level security;
revoke all on table hirewise.interview_follow_up_drafts, hirewise.interview_follow_up_versions,
    hirewise.interview_material_releases, hirewise.interview_preparation_freezes from public, anon, authenticated;
revoke all on function hirewise.guard_interview_preparation() from public, anon, authenticated;

commit;
