begin;

alter table hirewise.vacancy_criteria_drafts
    add column edited_criteria jsonb,
    add column revision integer not null default 1 check (revision >= 1),
    add column edited_by uuid,
    add column edited_at timestamptz,
    add constraint vacancy_criteria_drafts_edit_size check (
        case
            when edited_criteria is null then true
            when jsonb_typeof(edited_criteria) = 'array'
                then jsonb_array_length(edited_criteria) between 1 and 16
            else false
        end
    ),
    add constraint vacancy_criteria_drafts_edit_metadata check (
        (edited_criteria is null and revision = 1 and edited_by is null and edited_at is null)
        or (edited_criteria is not null and revision > 1 and edited_by is not null
            and edited_at is not null)
    );

commit;
