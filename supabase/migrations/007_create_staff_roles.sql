begin;

create table hirewise.staff_roles (
    user_id uuid primary key references auth.users(id) on delete cascade,
    role text not null check (role in (
        'recruiter',
        'interviewer',
        'hiring_manager',
        'management',
        'admin'
    ))
);

alter table hirewise.staff_roles enable row level security;

revoke all on table hirewise.staff_roles from public, anon, authenticated;

commit;