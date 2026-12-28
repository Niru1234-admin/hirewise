begin;
set local lock_timeout = '5s';
set local statement_timeout = '60s';

alter table hirewise.cv_uploads
    add column verified_sha256 bytea,
    add column verified_page_count smallint,
    add constraint cv_upload_verification_pair check (
        (verified_sha256 is null and verified_page_count is null)
        or (verified_sha256 is not null and octet_length(verified_sha256) = 32
            and verified_page_count is not null and verified_page_count between 1 and 20
            and candidate_id is not null and storage_key = vacancy_id::text || '/' || id::text || '.pdf')
    );

create function hirewise.preserve_verified_cv_upload()
returns trigger language plpgsql set search_path = '' as $$
begin
    if (new.id, new.vacancy_id, new.candidate_id, new.storage_key,
        new.original_filename, new.size_bytes, new.verified_sha256, new.verified_page_count)
       is distinct from
       (old.id, old.vacancy_id, old.candidate_id, old.storage_key,
        old.original_filename, old.size_bytes, old.verified_sha256, old.verified_page_count) then
        raise exception 'Verified CV upload cannot be changed' using errcode = '23514';
    end if;
    return new;
end;
$$;

create trigger preserve_verified_cv_upload
    before update on hirewise.cv_uploads for each row when (old.verified_sha256 is not null)
    execute function hirewise.preserve_verified_cv_upload();

revoke all on function hirewise.preserve_verified_cv_upload()
    from public, anon, authenticated;

alter table hirewise.applications
    add column ai_consent text,
    add column ai_consent_at timestamptz,
    add column ai_notice_version text,
    add constraint application_ai_consent_complete check (
        (ai_consent is null and ai_consent_at is null and ai_notice_version is null)
        or (ai_consent is not null and ai_consent in ('accepted', 'declined')
            and ai_consent_at is not null
            and ai_notice_version is not null and length(ai_notice_version) between 1 and 80)
    );

create function hirewise.preserve_application_screening_snapshot()
returns trigger language plpgsql set search_path = '' as $$
begin
    if (new.vacancy_id, new.upload_id, new.candidate_id,
        new.ai_consent, new.ai_consent_at, new.ai_notice_version)
        is distinct from
       (old.vacancy_id, old.upload_id, old.candidate_id,
        old.ai_consent, old.ai_consent_at, old.ai_notice_version) then
        raise exception 'Application screening snapshot cannot be changed' using errcode = '23514';
    end if;
    return new;
end;
$$;

create trigger preserve_application_screening_snapshot
    before update of vacancy_id, upload_id, candidate_id, ai_consent, ai_consent_at, ai_notice_version
    on hirewise.applications for each row execute function hirewise.preserve_application_screening_snapshot();

revoke all on function hirewise.preserve_application_screening_snapshot()
    from public, anon, authenticated;

revoke all on hirewise.applications, hirewise.cv_uploads from public, anon, authenticated;

commit;
