begin;
set local lock_timeout = '5s';
set local statement_timeout = '60s';

create table hirewise.interview_assignment_versions (
    interview_id uuid not null references hirewise.interviews(id),
    revision integer not null check (revision > 0),
    interviewer_id uuid not null references auth.users(id),
    recorded_at timestamptz not null default clock_timestamp(),
    primary key (interview_id, revision)
);

-- The current assignment is the baseline for bookings created before this migration.
insert into hirewise.interview_assignment_versions (interview_id, revision, interviewer_id)
    select id, 1, interviewer_id from hirewise.interviews;

create function hirewise.record_interview_assignment()
returns trigger language plpgsql set search_path = pg_catalog as $$
begin
    if tg_op = 'UPDATE' and old.interviewer_id is not distinct from new.interviewer_id then
        return new;
    end if;

    -- Assignment changes are already serialized by the updated booking row.
    insert into hirewise.interview_assignment_versions (interview_id, revision, interviewer_id)
        select new.id, coalesce(max(revision), 0) + 1, new.interviewer_id
        from hirewise.interview_assignment_versions where interview_id = new.id;
    return new;
end;
$$;

create trigger record_interview_assignment after insert or update of interviewer_id on hirewise.interviews
    for each row execute function hirewise.record_interview_assignment();

alter table hirewise.interview_preparation_freezes
    add constraint interview_preparation_freeze_revision_unique unique (interview_id, preparation_revision);

create table hirewise.interview_evaluation_drafts (
    id uuid primary key default gen_random_uuid(),
    interview_id uuid not null,
    assignment_revision integer not null,
    preparation_revision integer not null,
    unique (interview_id, assignment_revision),
    foreign key (interview_id, assignment_revision)
        references hirewise.interview_assignment_versions(interview_id, revision),
    foreign key (interview_id, preparation_revision)
        references hirewise.interview_preparation_freezes(interview_id, preparation_revision)
);

create table hirewise.interview_evaluation_revisions (
    evaluation_id uuid not null references hirewise.interview_evaluation_drafts(id),
    revision integer not null check (revision > 0),
    updated_at timestamptz not null default clock_timestamp(),
    primary key (evaluation_id, revision)
);

create table hirewise.interview_evaluation_entries (
    evaluation_id uuid not null,
    revision integer not null,
    criterion_id uuid not null,
    score smallint check (score between 0 and 5),
    notes text not null check (char_length(notes) <= 2000),
    primary key (evaluation_id, revision, criterion_id),
    foreign key (evaluation_id, revision)
        references hirewise.interview_evaluation_revisions(evaluation_id, revision),
    check (score is null or notes ~ '[^[:space:]]')
);

create trigger immutable_interview_assignment before update or delete on hirewise.interview_assignment_versions
    for each row execute function hirewise.reject_interview_history_mutation();
create trigger immutable_interview_evaluation_draft before update or delete on hirewise.interview_evaluation_drafts
    for each row execute function hirewise.reject_interview_history_mutation();
create trigger immutable_interview_evaluation_revision before update or delete on hirewise.interview_evaluation_revisions
    for each row execute function hirewise.reject_interview_history_mutation();
create trigger immutable_interview_evaluation_entry before update or delete on hirewise.interview_evaluation_entries
    for each row execute function hirewise.reject_interview_history_mutation();

alter table hirewise.interview_assignment_versions enable row level security;
alter table hirewise.interview_evaluation_drafts enable row level security;
alter table hirewise.interview_evaluation_revisions enable row level security;
alter table hirewise.interview_evaluation_entries enable row level security;
revoke all on table hirewise.interview_assignment_versions, hirewise.interview_evaluation_drafts,
    hirewise.interview_evaluation_revisions, hirewise.interview_evaluation_entries from public, anon, authenticated;
revoke all on function hirewise.record_interview_assignment() from public, anon, authenticated;

commit;
