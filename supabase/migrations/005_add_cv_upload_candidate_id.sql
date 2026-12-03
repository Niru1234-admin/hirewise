begin;

alter table hirewise.cv_uploads
    add column candidate_id uuid references auth.users(id),
    alter column guest_session_hash drop not null;

alter table hirewise.cv_uploads
    add constraint cv_uploads_has_owner
    check (candidate_id is not null or guest_session_hash is not null);

commit;