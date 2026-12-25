begin;

create table hirewise.vacancy_interview_plan_versions (
    id uuid primary key default gen_random_uuid(),
    vacancy_id uuid not null references hirewise.vacancies(id) on delete cascade,
    version integer not null check (version > 0),
    created_by uuid not null references auth.users(id) on delete restrict,
    created_at timestamptz not null default now(),
    unique (vacancy_id, version)
);

create table hirewise.vacancy_interview_rounds (
    id uuid primary key default gen_random_uuid(),
    plan_version_id uuid not null
        references hirewise.vacancy_interview_plan_versions(id) on delete cascade,
    round_number integer not null check (round_number > 0),
    title text not null check (char_length(btrim(title)) between 1 and 200),
    kind text not null check (kind in ('interview', 'practical_assessment')),
    required boolean not null,
    unique (plan_version_id, round_number)
);

alter table hirewise.vacancy_interview_plan_versions enable row level security;
alter table hirewise.vacancy_interview_rounds enable row level security;

revoke all on table hirewise.vacancy_interview_plan_versions,
    hirewise.vacancy_interview_rounds from public, anon, authenticated;

commit;
