begin;

create table hirewise.staff_account_audit (
    id bigint generated always as identity primary key,
    actor_id uuid not null,
    target_user_id uuid not null,
    action text not null,
    previous_role text,
    new_role text,
    changed_at timestamptz not null default now(),
    check (
        (action = 'created' and previous_role is null and new_role is not null)
        or (action = 'updated' and previous_role is not null and new_role is not null)
        or (action = 'deactivated' and previous_role is not null and new_role is null)
    )
);

alter table hirewise.staff_account_audit enable row level security;
revoke all on table hirewise.staff_account_audit from public, anon, authenticated;

commit;
