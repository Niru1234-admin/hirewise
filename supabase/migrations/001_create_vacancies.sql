begin;

create schema if not exists hirewise;

create table hirewise.vacancies (
    id uuid primary key default gen_random_uuid(),
    title text not null check (length(trim(title)) > 0),
    description text not null check (length(trim(description)) > 0),
    status text not null default 'draft'
        check (status in ('draft', 'published', 'closed')),
    closes_at timestamptz not null
);

alter table hirewise.vacancies enable row level security;

create index vacancies_published_deadline_idx
    on hirewise.vacancies (closes_at, id)
    where status = 'published';

create view hirewise.open_vacancies as
select id, title, description, closes_at as deadline
from hirewise.vacancies
where status = 'published'
  and closes_at > current_timestamp;

commit;