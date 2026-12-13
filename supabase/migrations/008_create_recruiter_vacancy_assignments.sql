begin;

create table hirewise.recruiter_vacancy_assignments (
    recruiter_id uuid not null
        references hirewise.staff_roles(user_id) on delete cascade,
    vacancy_id uuid not null
        references hirewise.vacancies(id) on delete cascade,
    primary key (recruiter_id, vacancy_id)
);

alter table hirewise.recruiter_vacancy_assignments enable row level security;

revoke all on table hirewise.recruiter_vacancy_assignments
    from public, anon, authenticated;

commit;