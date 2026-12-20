-- US-009 revision 2: adapted after inspecting the live development FK.
-- Retain recruitment assignments while staff membership is revoked.
-- Run once, only after team review, with other editors paused.
begin;
set local lock_timeout = '5s';
set local statement_timeout = '60s';

lock table hirewise.staff_roles, hirewise.recruiter_vacancy_assignments
  in access exclusive mode;

-- Confirm precisely the known, validated recruiter_id -> user_id FK, and no
-- other dependent FKs. Stop on schema drift (including custom DELETE triggers).
do $$
declare
  role_col smallint;
  recruiter_col smallint;
begin
  select attnum into strict role_col from pg_attribute
    where attrelid='hirewise.staff_roles'::regclass and attname='user_id' and not attisdropped;
  select attnum into strict recruiter_col from pg_attribute
    where attrelid='hirewise.recruiter_vacancy_assignments'::regclass and attname='recruiter_id' and not attisdropped;

  if (select count(*) from pg_constraint
      where contype='f' and confrelid='hirewise.staff_roles'::regclass) <> 1
     or not exists (select 1 from pg_constraint
      where contype='f'
        and conname='recruiter_vacancy_assignments_recruiter_id_fkey'
        and conrelid='hirewise.recruiter_vacancy_assignments'::regclass
        and confrelid='hirewise.staff_roles'::regclass
        and conkey=array[recruiter_col] and confkey=array[role_col]
        and convalidated and confdeltype='c' and confupdtype='a'
        and confmatchtype='s' and not condeferrable) then
    raise exception 'US-009: expected exactly the known validated CASCADE FK (default update, immediate/simple); inspect actual schema';
  end if;
  if exists (select 1 from pg_trigger where tgrelid='hirewise.staff_roles'::regclass
      and not tgisinternal and tgenabled<>'D' and (tgtype::integer & 8)<>0) then
    raise exception 'US-009: existing staff_roles DELETE trigger requires review';
  end if;
  if has_table_privilege('anon', 'hirewise.staff_roles', 'INSERT,UPDATE,DELETE,TRUNCATE')
     or has_table_privilege('authenticated', 'hirewise.staff_roles', 'INSERT,UPDATE,DELETE,TRUNCATE') then
    raise exception 'US-009: client staff_roles write privileges require security review';
  end if;
  if not (select relrowsecurity from pg_class where oid='hirewise.staff_roles'::regclass) then
    raise exception 'US-009: staff_roles RLS must remain enabled';
  end if;
  if exists (select 1 from hirewise.staff_roles s left join auth.users u on u.id=s.user_id
      where u.id is null or u.email is null or btrim(u.email)='') then
    raise exception 'US-009: an existing staff identity has no verified database email reference';
  end if;
end $$;

create table hirewise.staff_account_directory (
  user_id uuid primary key references auth.users(id) on delete cascade,
  display_name text not null default '' check (length(display_name) <= 120),
  last_role text not null check (last_role in ('recruiter','interviewer','hiring_manager','management','admin')),
  revision integer not null default 1 check (revision > 0),
  updated_at timestamptz not null default now(),
  updated_by uuid references auth.users(id) on delete set null,
  deactivated_at timestamptz
);
alter table hirewise.staff_account_directory enable row level security;
revoke all on table hirewise.staff_account_directory from public, anon, authenticated;

-- Existing Auth identities and role memberships are untouched.
insert into hirewise.staff_account_directory (user_id, last_role)
select user_id, role from hirewise.staff_roles;

-- Require all existing assignments to refer to an existing Auth identity.
-- Add and fully validate the new constraint BEFORE dropping the old one.
-- No CASCADE drop, no assignment deletes or modifications are performed.
do $$
declare
  before_count bigint;
  after_count bigint;
begin
  select count(*) into before_count from hirewise.recruiter_vacancy_assignments;
  alter table hirewise.recruiter_vacancy_assignments
    add constraint recruiter_vacancy_assignments_recruiter_identity_fkey
    foreign key (recruiter_id) references auth.users(id)
    on delete restrict on update no action;
  alter table hirewise.recruiter_vacancy_assignments
    drop constraint recruiter_vacancy_assignments_recruiter_id_fkey;
  alter table hirewise.recruiter_vacancy_assignments
    rename constraint recruiter_vacancy_assignments_recruiter_identity_fkey
    to recruiter_vacancy_assignments_recruiter_id_fkey;
  select count(*) into after_count from hirewise.recruiter_vacancy_assignments;
  if before_count <> after_count then
    raise exception 'US-009: assignment count changed, migration rolled back';
  end if;
end $$;

-- Durable identity alone must not permit new assignments to inactive staff.
-- Enforce current recruiter membership on new/changed assignments, not on
-- historical assignments. Lock the active role against concurrent revocation.
create function hirewise.us009_require_active_recruiter()
returns trigger
language plpgsql
security invoker
set search_path = pg_catalog, hirewise
as $$
begin
  if tg_op='UPDATE' then
    if new.recruiter_id is not distinct from old.recruiter_id then
      return new;
    end if;
  end if;
  perform 1 from hirewise.staff_roles
    where user_id=new.recruiter_id and role='recruiter' for share;
  if not found then
    raise exception 'Recruiter must have an active recruiter role' using errcode='23514';
  end if;
  return new;
end $$;
revoke all on function hirewise.us009_require_active_recruiter() from public, anon, authenticated;
create trigger us009_require_active_recruiter
before insert or update of recruiter_id on hirewise.recruiter_vacancy_assignments
for each row execute function hirewise.us009_require_active_recruiter();

commit;
