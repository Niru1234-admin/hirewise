begin;

alter table hirewise.vacancies
    add column ever_published boolean not null default false;

update hirewise.vacancies
set ever_published = true
where status = 'published';

create function hirewise.track_vacancy_publication()
returns trigger
language plpgsql
as $$
begin
    if tg_op = 'INSERT' then
        new.ever_published := new.status = 'published';
    else
        new.ever_published :=
            old.ever_published
            or old.status = 'published'
            or new.status = 'published';
    end if;

    return new;
end;
$$;

create trigger track_vacancy_publication
before insert or update on hirewise.vacancies
for each row
execute function hirewise.track_vacancy_publication();

create view hirewise.public_vacancy_details as
select
    id,
    title,
    description,
    closes_at as deadline,
    case
        when status = 'published' and closes_at > current_timestamp
            then 'open'
        else 'closed'
    end as status
from hirewise.vacancies
where ever_published
  and status in ('published', 'closed');

commit;