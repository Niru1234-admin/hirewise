begin;

alter table hirewise.application_cv_profiles
    add column recruiter_profile jsonb,
    add column revision uuid not null default gen_random_uuid(),
    add constraint application_cv_profiles_recruiter_profile_check
        check (
            recruiter_profile is null
            or (status = 'parsed' and jsonb_typeof(recruiter_profile) = 'object')
        );

commit;
