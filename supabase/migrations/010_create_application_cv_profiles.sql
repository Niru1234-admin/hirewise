begin;

create table hirewise.application_cv_profiles (
    application_id uuid primary key
        references hirewise.applications (id) on delete cascade,
    upload_id uuid not null
        references hirewise.cv_uploads (id),
    status text not null check (status in ('parsed', 'needs_review')),
    profile jsonb,
    review_reason text,
    saved_at timestamptz not null default now(),
    check (
        (
            status = 'parsed'
            and profile is not null
            and jsonb_typeof(profile) = 'object'
            and review_reason is null
        )
        or (
            status = 'needs_review'
            and profile is null
            and review_reason is not null
            and review_reason in (
                'unreadable_pdf', 'no_text', 'limits_exceeded',
                'instruction_like_text', 'unverified_details', 'no_details'
            )
        )
    )
);

alter table hirewise.application_cv_profiles enable row level security;

revoke all on table hirewise.application_cv_profiles
    from public, anon, authenticated;

commit;