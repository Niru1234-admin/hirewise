begin;

-- Existing profiles need recruiter verification before they feed matching.
-- Preserve the original profiles, score revisions and gap reviews.
alter table hirewise.application_cv_profiles
    add column skills_verified boolean not null default false;

commit;
