begin;

alter table hirewise.applications
    add column candidate_id uuid references auth.users(id),
    add constraint applications_vacancy_candidate_unique
        unique (vacancy_id, candidate_id);

create unique index applications_guest_vacancy_email_unique
    on hirewise.applications (vacancy_id, normalized_email)
    where candidate_id is null;

alter table hirewise.applications
    drop constraint applications_vacancy_email_unique;

commit;