begin;

alter table hirewise.cv_uploads
    add column consumed_at timestamptz;

create table hirewise.applications (
    id uuid primary key default gen_random_uuid(),
    vacancy_id uuid not null references hirewise.vacancies(id),
    upload_id uuid not null references hirewise.cv_uploads(id),
    first_name text not null check (char_length(first_name) between 1 and 100),
    last_name text not null check (char_length(last_name) between 1 and 100),
    email text not null check (char_length(email) between 1 and 254),
    normalized_email text generated always as (lower(btrim(email))) stored,
    phone_number text check (char_length(phone_number) <= 40),
    cover_letter text check (char_length(cover_letter) <= 4000),
    linkedin_url text check (char_length(linkedin_url) <= 500),
    status text not null default 'submitted',
    submitted_at timestamptz not null default now(),
    constraint applications_vacancy_email_unique
        unique (vacancy_id, normalized_email),
    constraint applications_upload_unique unique (upload_id)
);

alter table hirewise.applications enable row level security;

commit;