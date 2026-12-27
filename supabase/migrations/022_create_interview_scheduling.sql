begin;
set local lock_timeout = '5s';
set local statement_timeout = '60s';

create schema if not exists extensions;
create extension if not exists btree_gist with schema extensions;

alter table hirewise.vacancy_interview_plan_versions
    add constraint vacancy_interview_plan_identity_unique unique (id, vacancy_id);
alter table hirewise.applications
    add column interview_plan_version_id uuid,
    add constraint applications_interview_plan_fk foreign key (interview_plan_version_id, vacancy_id)
        references hirewise.vacancy_interview_plan_versions(id, vacancy_id),
    add constraint applications_interview_identity_unique
        unique (id, vacancy_id, candidate_id, interview_plan_version_id);

create table hirewise.interviews (
    id uuid primary key default gen_random_uuid(),
    application_id uuid not null,
    vacancy_id uuid not null,
    candidate_id uuid not null,
    plan_version_id uuid not null,
    round_number integer not null,
    interviewer_id uuid not null references auth.users(id),
    starts_at timestamptz not null,
    ends_at timestamptz not null,
    meeting_url text check (char_length(meeting_url) between 1 and 2048),
    location text check (char_length(btrim(location)) between 1 and 400),
    status text not null default 'scheduled',
    version integer not null default 1 check (version > 0),
    invited_at timestamptz,
    cancelled_at timestamptz,
    cancellation_reason text check (char_length(btrim(cancellation_reason)) between 1 and 500),
    foreign key (application_id, vacancy_id, candidate_id, plan_version_id)
        references hirewise.applications(id, vacancy_id, candidate_id, interview_plan_version_id),
    foreign key (plan_version_id, round_number)
        references hirewise.vacancy_interview_rounds(plan_version_id, round_number),
    check (ends_at - starts_at between interval '1 minute' and interval '8 hours'),
    check ((meeting_url is null) <> (location is null)),
    check (
        (status = 'scheduled' and invited_at is null and cancelled_at is null and cancellation_reason is null)
        or (status = 'invited' and invited_at is not null and cancelled_at is null and cancellation_reason is null)
        or (status = 'cancelled' and cancelled_at is not null and cancellation_reason is not null)
    ),
    constraint interviews_interviewer_no_overlap exclude using gist (
        interviewer_id with =, tstzrange(starts_at, ends_at, '[)') with &&
    ) where (status <> 'cancelled'),
    constraint interviews_candidate_no_overlap exclude using gist (
        candidate_id with =, tstzrange(starts_at, ends_at, '[)') with &&
    ) where (status <> 'cancelled')
);

create unique index interviews_active_application_round
    on hirewise.interviews (application_id, round_number) where status <> 'cancelled';
create index interviews_by_application on hirewise.interviews (application_id, starts_at);
create index interviews_by_interviewer on hirewise.interviews (interviewer_id, starts_at);

create table hirewise.interview_audit (
    interview_id uuid not null references hirewise.interviews(id),
    version integer not null check (version > 0),
    action text not null check (action in ('scheduled', 'invited', 'rescheduled', 'cancelled')),
    actor_id uuid not null references auth.users(id),
    occurred_at timestamptz not null default now(),
    primary key (interview_id, version)
);

create table hirewise.interview_notification_outbox (
    id uuid primary key default gen_random_uuid(),
    interview_id uuid not null,
    version integer not null,
    kind text not null check (kind in ('invite', 'reschedule', 'cancel')),
    recipient text not null check (char_length(recipient) between 1 and 254),
    subject text not null,
    message text not null,
    state text not null default 'pending' check (state in ('pending', 'sent', 'failed')),
    attempts integer not null default 0 check (attempts between 0 and 6),
    created_at timestamptz not null default now(),
    available_at timestamptz not null default now(),
    sent_at timestamptz,
    check ((state = 'sent') = (sent_at is not null)),
    foreign key (interview_id, version) references hirewise.interview_audit(interview_id, version),
    unique (interview_id, version)
);

create index interview_notification_ready
    on hirewise.interview_notification_outbox (available_at, id) where state = 'pending';

alter table hirewise.interviews enable row level security;
alter table hirewise.interview_audit enable row level security;
alter table hirewise.interview_notification_outbox enable row level security;
revoke all on table hirewise.interviews, hirewise.interview_audit,
    hirewise.interview_notification_outbox from public, anon, authenticated;

commit;
