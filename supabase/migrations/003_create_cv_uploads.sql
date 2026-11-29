begin;

create table hirewise.cv_uploads (
    id uuid primary key,
    vacancy_id uuid not null references hirewise.vacancies(id),
    guest_session_hash text not null,
    storage_key text not null unique,
    original_filename text not null,
    size_bytes integer not null
        check (size_bytes between 1 and 5242880),
    uploaded_at timestamptz not null default now(),
    expires_at timestamptz not null default (now() + interval '24 hours')
);

alter table hirewise.cv_uploads enable row level security;

create index cv_uploads_expiry_idx
    on hirewise.cv_uploads (expires_at);

commit;