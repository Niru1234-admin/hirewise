begin;

create table hirewise.application_cv_matches (
    application_id uuid not null
        references hirewise.applications(id) on delete cascade,
    cv_revision uuid not null,
    criteria_version_id uuid not null
        references hirewise.vacancy_criteria_versions(id) on delete cascade,
    scorer_version text not null,
    result jsonb not null check (jsonb_typeof(result) = 'object'),
    created_at timestamptz not null default now(),
    primary key (application_id, cv_revision, criteria_version_id, scorer_version)
);

alter table hirewise.application_cv_matches enable row level security;

revoke all on table hirewise.application_cv_matches
    from public, anon, authenticated;

commit;
