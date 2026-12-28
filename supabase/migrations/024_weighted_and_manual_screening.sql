begin;
set local lock_timeout = '5s';
set local statement_timeout = '60s';

-- Legacy configurations contain no explicit weights. Weighted revisions must
-- carry a complete 10,000-basis-point allocation.
create function hirewise.valid_screening_weights(criteria jsonb)
returns boolean language sql immutable strict set search_path = '' as $$
    select case when jsonb_typeof(criteria) <> 'array' then false else (
        select case
            when count(*) filter (where coalesce(item->'weight_bps', 'null'::jsonb) <> 'null'::jsonb) = 0
                then true
            else bool_and(coalesce(item->>'weight_bps' ~ '^(0|[1-9][0-9]{0,3}|10000)$', false)
                     and jsonb_typeof(item->'weight_bps') = 'number')
                and sum(case when item->>'weight_bps' ~ '^(0|[1-9][0-9]{0,3}|10000)$'
                    then (item->>'weight_bps')::integer end) = 10000
        end
        from jsonb_array_elements(criteria) as item
    ) end;
$$;

alter table hirewise.vacancy_criteria_drafts
    add constraint vacancy_draft_weights_valid check (hirewise.valid_screening_weights(criteria)),
    add constraint vacancy_edited_weights_valid check (hirewise.valid_screening_weights(edited_criteria));

alter table hirewise.vacancy_criteria_versions
    add constraint vacancy_approved_weights_valid check (hirewise.valid_screening_weights(criteria)),
    add constraint vacancy_criteria_version_scope unique (vacancy_id, id);

alter table hirewise.applications
    add constraint application_screening_scope unique (vacancy_id, id);

create table hirewise.application_manual_screening_reviews (
    id uuid primary key default gen_random_uuid(),
    vacancy_id uuid not null,
    application_id uuid not null,
    criteria_version_id uuid not null,
    evidence jsonb not null check (
        case when jsonb_typeof(evidence) = 'array'
            then jsonb_array_length(evidence) between 1 and 16 else false end
    ),
    notes text not null check (length(btrim(notes)) between 1 and 4000),
    reviewed_by uuid not null,
    reviewed_at timestamptz not null default clock_timestamp(),
    foreign key (vacancy_id, application_id)
        references hirewise.applications(vacancy_id, id),
    foreign key (vacancy_id, criteria_version_id)
        references hirewise.vacancy_criteria_versions(vacancy_id, id)
);

create index application_manual_screening_history
    on hirewise.application_manual_screening_reviews (application_id, reviewed_at desc, id desc);

alter table hirewise.application_manual_screening_reviews enable row level security;
revoke all on hirewise.application_manual_screening_reviews from public, anon, authenticated;
revoke all on function hirewise.valid_screening_weights(jsonb) from public, anon, authenticated;


create table hirewise.vacancy_criteria_edit_history (
    draft_id uuid not null references hirewise.vacancy_criteria_drafts(id) on delete cascade,
    revision integer not null check (revision > 1),
    criteria jsonb not null check (hirewise.valid_screening_weights(criteria)),
    edited_by uuid not null,
    edited_at timestamptz not null,
    primary key (draft_id, revision)
);

create function hirewise.audit_screening_criteria_edit()
returns trigger language plpgsql set search_path = '' as $$
begin
    insert into hirewise.vacancy_criteria_edit_history (draft_id, revision, criteria, edited_by, edited_at)
    values (new.id, new.revision, new.edited_criteria, new.edited_by, new.edited_at);
    return new;
end;
$$;

create trigger audit_screening_criteria_edit
    after update of revision on hirewise.vacancy_criteria_drafts
    for each row when (old.revision is distinct from new.revision)
    execute function hirewise.audit_screening_criteria_edit();

alter table hirewise.vacancy_criteria_edit_history enable row level security;
revoke all on hirewise.vacancy_criteria_edit_history from public, anon, authenticated;
revoke all on function hirewise.audit_screening_criteria_edit() from public, anon, authenticated;

commit;
