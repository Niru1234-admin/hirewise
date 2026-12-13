begin;

create table hirewise.application_stage_history (
    id bigint generated always as identity primary key,
    application_id uuid not null
        references hirewise.applications(id) on delete cascade,
    changed_by uuid not null,
    previous_status text not null,
    new_status text not null,
    reason text not null
        check (char_length(btrim(reason)) between 1 and 500),
    changed_at timestamptz not null default now()
);

create index application_stage_history_application_id_idx
    on hirewise.application_stage_history (application_id);

alter table hirewise.application_stage_history enable row level security;

revoke all on table hirewise.application_stage_history
    from public, anon, authenticated;

commit;