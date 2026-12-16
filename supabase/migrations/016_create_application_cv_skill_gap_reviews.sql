begin;

create table hirewise.application_cv_skill_gap_reviews (
    application_id uuid not null,
    cv_revision uuid not null,
    criteria_version_id uuid not null,
    scorer_version text not null,
    criterion text not null check (char_length(trim(criterion)) between 1 and 80),
    basis text not null check (basis in ('candidate_confirmation', 'skills_assessment')),
    confirmed_by uuid not null,
    confirmed_at timestamptz not null default now(),
    primary key (application_id, cv_revision, criteria_version_id, scorer_version, criterion),
    foreign key (application_id, cv_revision, criteria_version_id, scorer_version)
        references hirewise.application_cv_matches (
            application_id, cv_revision, criteria_version_id, scorer_version
        ) on delete cascade
);

alter table hirewise.application_cv_skill_gap_reviews enable row level security;

revoke all on table hirewise.application_cv_skill_gap_reviews
    from public, anon, authenticated;

commit;
