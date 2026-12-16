begin;

create table hirewise.vacancy_criteria_drafts (
    id uuid primary key default gen_random_uuid(),
    vacancy_id uuid not null references hirewise.vacancies(id) on delete cascade,
    description_sha256 text not null check (description_sha256 ~ '^[a-f0-9]{64}$'),
    criteria jsonb not null check (
        case when jsonb_typeof(criteria) = 'array'
            then jsonb_array_length(criteria) between 1 and 16
            else false
        end
    ),
    created_by uuid not null,
    created_at timestamptz not null default now(),
    unique (vacancy_id, description_sha256)
);

alter table hirewise.vacancy_criteria_drafts enable row level security;

revoke all on table hirewise.vacancy_criteria_drafts
    from public, anon, authenticated;

commit;
