begin;

create table hirewise.vacancy_criteria_versions (
    id uuid primary key default gen_random_uuid(),
    vacancy_id uuid not null references hirewise.vacancies(id) on delete cascade,
    version integer not null check (version > 0),
    draft_id uuid not null,
    draft_revision integer not null check (draft_revision > 0),
    criteria jsonb not null check (
        case when jsonb_typeof(criteria) = 'array'
            then jsonb_array_length(criteria) between 1 and 16
            else false
        end
    ),
    approved_by uuid not null,
    approved_at timestamptz not null default now(),
    unique (vacancy_id, version)
);

alter table hirewise.vacancy_criteria_versions enable row level security;

revoke all on table hirewise.vacancy_criteria_versions
    from public, anon, authenticated;

commit;
