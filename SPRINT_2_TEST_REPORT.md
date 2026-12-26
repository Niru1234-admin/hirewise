
# Sprint 2 interview scheduling test report

- **Branch** `feature/sprint-02-interview-scheduling`
- **Base** `659d84c` from fetched `origin/main`, including the Sprint 1 redesign and SCRUM-263
- **Verification date** 26 December 2026

## Results

| Check | Local result | Evidence |
| --- | --- | --- |
| Python unittest and FastAPI | 300 passed with zero skips, including both existing real OCR regressions and 17 scheduling integration tests. | [Unittest log](test-results/unittest.log) |
| Concurrent booking stress | 60 repeated races passed after resolving an intermittent GiST deadlock. The three booking race cases ran 20 times each. Every race produced one successful booking and one 409 conflict. | [Repeated race log](test-results/booking-race-repeat.log) |
| PostgreSQL migrations | All 22 migrations applied to fresh disposable PostgreSQL 17.12 databases. Verified `btree_gist` 1.7, competing writes, rollback, and direct client-role permissions. | [Database fixture](backend/interview_test_support.py), [migration 022](supabase/migrations/022_create_interview_scheduling.sql) |
| Browser acceptance | The retained Playwright report shows one passing lifecycle scenario with six story screenshots. The original local verification recorded runs on pinned Chromium and Microsoft Edge. The retained artifacts cover one run. The API and database were real, with synthetic Supabase authentication. | [HTML report](frontend/playwright-report/index.html), [JUnit report](frontend/test-results/junit.xml) |
| Frontend lint and build | Both passed after a clean lockfile install. Vite reported the existing bundle-size warning. | [Lint output](test-results/frontend-lint.log), [Build output](test-results/frontend-build.log) |
| npm dependency audit | Passed with zero known advisories after updating `minimatch` and its lockfile dependencies. | [npm audit output](test-results/security/npm-dependencies.json) |
| Python dependency audit | Failed because Pillow 13.0.0 is still affected by CVE-2026-137940. The `pypdf` finding was resolved by upgrading to 7.4.2 locally and raising the minimum to 7.2. | [pip-audit output](test-results/security/python-dependencies.json) |
| Python source scan | Bandit passed at the configured medium-or-higher severity and confidence threshold. Replaced the flagged recruiter SQL interpolation with Psycopg SQL composition and bound application parameters. | [Bandit output](test-results/security/python-source.json) |
| Git secret scan | Gitleaks 8.30.1 scanned 107 commits and the feature patch with zero leaks. | [Redacted Git scan](test-results/security/git-history-secrets.json), [Redacted feature scan](test-results/security/feature-diff-secrets.json) |

## Story acceptance tests

The PostgreSQL tests use FastAPI TestClient and the real migration schema. Each Playwright step attaches a screenshot named for its test case ID in the HTML report.

Generated logs, screenshots, and audit JSON stay in the local ignored directories. GitHub Actions uploads the results of hosted runs as `hirewise-test-evidence` and `hirewise-security-evidence` for 14 days.

| Jira story | Test case IDs | Verified behavior | Result |
| --- | --- | --- | --- |
| SCRUM-222 | `test_scrum_222_candidate_ownership_and_publication`, `SCRUM-222-E2E` | The owner sees the invitation, date, time and meeting details after publication. An unauthenticated requester and another candidate are denied. | Passed |
| SCRUM-223 | `test_scrum_223_role_assignment_stage_active_interviewer_and_plan`, `test_scrum_223_concurrent_interviewer_overlap`, `test_scrum_223_concurrent_candidate_overlap_across_vacancies`, `test_scrum_223_concurrent_same_round_has_one_winner`, `test_scrum_223_candidate_overlap_across_vacancies_and_adjacent_intervals`, `SCRUM-223-E2E` | An assigned recruiter schedules a shortlisted account-linked candidate from the current round plan with an active interviewer. Stale plan versions and conflicting bookings are rejected. Adjacent time slots are allowed. | Passed |
| SCRUM-224 | `test_scrum_224_invitation_retry_and_immutable_notice`, `test_scrum_224_worker_claim_is_exclusive`, `SCRUM-224-E2E` | Publishing exposes an invitation in the portal and atomically adds an email with the arrangements. Retries reuse the event key and concurrent workers claim the event once. | Passed with fake email delivery |
| SCRUM-225 | `test_scrum_225_reschedule_versions_conflict_and_reassignment`, `test_scrum_225_unsent_booking_can_move_without_publishing`, `SCRUM-225-E2E` | Rescheduling checks the current version and the replacement slot. A conflict preserves the prior booking. Candidate details and interviewer assignments reflect a successful change. Published interviews queue an update. | Passed |
| SCRUM-226 | `test_scrum_226_cancellation_frees_slot_and_preserves_event_order`, `test_scrum_226_unpublished_cancellation_and_terminal_delivery_failure`, `SCRUM-226-E2E` | Cancellation releases the slot, preserves the reason and audit event, redacts meeting details from read views and queues a cancellation for an invited candidate. | Passed |
| SCRUM-257 | `test_scrum_257_only_active_assigned_interviewers_see_details`, `SCRUM-257-E2E` | Active interviewers see their own assigned interviews, candidate name, time, meeting arrangements and status. Reassignment changes which workspace can read the booking. | Passed |

## API and lifecycle decisions

The Jira summaries supplied the story requirements. No prior Sprint 2 API or state-transition specification was available, so the implementation follows the existing API prefixes and the SCRUM-263 version model.

| Endpoint | Contract |
| --- | --- |
| `GET /api/staff/recruiter/vacancies/{vacancy_id}/applicants/{application_id}/interviews` | Lists interviews and returns the current plan version, rounds, eligibility and active interviewer options. |
| `POST` to the same collection | Creates a `scheduled` booking with `plan_version`, `round_number`, `interviewer_id`, `starts_at`, `ends_at`, and exactly one of `meeting_url` or `location`. Returns 201 and interview version 1. |
| `POST` to `/{interview_id}/invite`, `/reschedule`, or `/cancel` under that collection | Each change requires `expected_version`. Rescheduling also requires the replacement arrangements. Cancellation requires a reason. A stale version, invalid transition, or slot conflict returns 409. |
| `GET /api/me/applications/{application_id}/interviews` | Returns the signed-in owner’s published invitations and their later cancellation status. |
| `GET /api/staff/interviewer/interviews` | Returns bookings assigned to the signed-in active interviewer. |

- Scheduling binds the booking to the selected immutable round plan version. A candidate can hold one active booking per application and round ordinal across plan revisions. Candidate and interviewer calendar constraints both use half-open intervals across vacancies. Writes lock the participating calendars in a consistent order to serialize concurrent conflicts.
- The editor accepts UTC, email includes UTC, and read views display the browser’s local time zone. Bookings require an offset-bearing timestamp, a future start, and a duration from one minute to eight hours.
- `scheduled` is an internal booking. An invitation switches it to `invited` and publishes it even while email is pending. Rescheduling preserves the interview status and its round binding. Cancellation is terminal. Changes before publication do not create candidate notifications. Existing application stage transitions are independent of interview cancellation, which remains available to the recruiter.
- The worker claims one event at a time, preserves event order per interview, retries temporary failures up to six attempts and records terminal failure. It uses the outbox event ID as the provider idempotency key. The 23-hour event deadline keeps retries within the provider’s documented 24-hour key lifetime. A `sent` event means the provider accepted the message. Live delivery requires an explicit operator invocation with `--send-live` and configured provider credentials. [Resend idempotency documentation](https://resend.com/changelog/idempotency-keys)

## Security and unresolved issues

| OWASP Top 10:2025 | Control and evidence |
| --- | --- |
| A01 Broken Access Control | Verified bearer authentication, vacancy assignment, application ownership, and active interviewer scope. `test_sec_01_role_privileges_and_rls` checks RLS and privilege revocation for both Supabase client roles. `test_sec_04_mutations_cannot_cross_application_scope` verifies nested record scope. |
| A02 Security Misconfiguration | The three scheduling tables enable RLS and revoke client-role access, including inherited default table grants. Test services use loopback, synthetic config and database names reserved for tests. |
| A03 Software Supply Chain Failures | GitHub Actions and the PostgreSQL image are pinned by digest or commit. CI installs from the npm lockfile, verifies the Gitleaks archive hash and runs reusable dependency and source scans. The Python audit gate remains active for the open Pillow advisory. |
| A04 Cryptographic Failures | New online meeting links require HTTPS and the optional email provider uses a fixed HTTPS endpoint. Existing Supabase bearer verification is reused. Production transport and secret configuration were outside the isolated verification. |
| A05 Injection | SQL inputs are bound, state and input sizes are validated, and text is rendered as text. The backend accepts direct HTTPS joins from Google Meet, Zoom and Microsoft Teams without fetching or resolving the submitted URL. `test_sec_02_input_validation_and_safe_error_responses` exercises rejected inputs. |
| A06 Insecure Design | PostgreSQL owns the uniqueness and overlap constraints. Version checks, transaction-scoped authorization, and consistently ordered calendar locks cover booking races and stale changes. |
| A07 Authentication Failures | Missing and invalid bearer credentials fail closed. Recruiter and interviewer membership is checked against server-side records. The browser fixture uses isolated contexts for each role. |
| A08 Software or Data Integrity Failures | State, audit and notification writes share a transaction. `test_sec_03_outbox_failure_rolls_back_state_and_audit` verifies failure atomicity. |
| A09 Security Logging and Alerting Failures | Successful changes record actor, version, action and time. Denials and worker results use metadata-only logs. Failed notifications are visible to the recruiter. Production alert routing was unverified. |
| A10 Mishandling of Exceptional Conditions | Database failures return a generic 503, invalid payloads a generic 422, and booking conflicts a 409. Private responses use `Cache-Control: private, no-store`. The worker applies bounded timeouts and retries. |

[OWASP Top 10:2025](https://top10.owasp.org/2025/)

- **Open dependency advisory.** GHSA-rr9w-vmjp-9cg9 covers a process crash in signed-integer ImageMath division and modulo. Repository searches found no `ImageMath` imports or calls, and the scanned CV path uses PDFium to render bounded PDF pages, Pillow to convert and encode them, and Tesseract to read the results. The affected operations are absent from that path. Removing Pillow would break scanned CV processing and the existing OCR regressions. GitHub lists no patched distribution and PyPI lists 13.0.0 as the latest release. [GitHub advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9), [Pillow on PyPI](https://pypi.org/project/Pillow/)
- **Temporary mitigation and upgrade.** Keep the existing PDF-only input validation and OCR size and time limits. Keep ImageMath and TIFF input out of the CV pipeline. When a patched stable wheel is available, raise the minimum in `backend/requirements.txt` to the first verified fixed version, install it with CI's Python version, run `python -m pip_audit -r backend/requirements.txt`, and rerun both real OCR regressions and the backend suite before updating the deployment. The audit remains a failing CI gate while it reports the advisory.
- **Hosted checks and live delivery.** Actionlint passes after moving the dynamically assigned PostgreSQL port into a step-level expression. The verification workflow runs on pull requests, pushes to `main`, and manual dispatch once the workflow is available on the default branch. A feature-branch push alone does not start it. Hosted CI and real Supabase authentication still need verification. Recorded delivery tests used the fake provider. Use the isolated inbox procedure below for real delivery.

## Migration 022 rollout

Migration 022 adds three private tables and two unique keys on existing tables. The unique keys start with existing primary keys, so existing rows, including guest applications with a null `candidate_id`, continue to satisfy them. There is no backfill or deletion. The foreign keys bind each interview to the application, candidate, vacancy, plan version, and round. Active interviews are unique per application and round. GiST exclusion constraints prevent interviewer and candidate overlaps and allow adjacent slots. New references restrict hard deletes of records linked to an interview or its audit history.

The three new tables have RLS enabled with no client policies, and `PUBLIC`, `anon`, and `authenticated` lose any default table grants. The FastAPI and worker database roles need the appropriate table privileges and an RLS access path, such as table ownership or the project's configured server-side role. Keep runtime credentials server-side. The read-only shared project check confirmed the 021 parent tables and their keys, ownership and schema privileges for the configured role, `REFERENCES` on `auth.users.id`, and `btree_gist` 1.7 available but uninstalled. All three 022 tables were absent. [Supabase database roles](https://supabase.com/docs/guides/database/postgres/roles), [PostgreSQL btree_gist](https://www.postgresql.org/docs/17/btree-gist.html)

1. After approval, confirm the intended Supabase project and the schema and migration history through 021. Confirm the migration role can alter both parent tables, create in `hirewise`, use `auth`, reference `auth.users`, and install `btree_gist` in `extensions` if needed. Confirm the runtime privileges for the API and worker roles. Rehearse with the same roles and extensions on staging, and confirm a current backup and a low-traffic window. Both parent-table indexes build under an exclusive lock.
2. If the project's established rollout uses Supabase CLI, run `supabase migration list --linked` and `supabase db push --linked --dry-run`, confirm that only 022 is pending, then use `supabase db push --linked`. For a project that tracks SQL files outside Supabase CLI, configure the `hirewise-shared-migration` libpq service with the approved direct connection and TLS settings, use a password prompt or the team's protected password file, run the command below, and record 022 in the project's release log. Use one rollout path. [Supabase CLI migration commands](https://supabase.com/docs/reference/cli/supabase-db-push), [Supabase connection guidance](https://supabase.com/docs/guides/database/connecting-to-postgres)

   ```powershell
   psql -X -v ON_ERROR_STOP=1 --dbname="service=hirewise-shared-migration" --file=supabase/migrations/022_create_interview_scheduling.sql
   ```

3. The file owns its transaction and sets a 5-second lock timeout and a 60-second statement timeout. On error, confirm the transaction rolled back, identify the lock or privilege issue, and retry in the maintenance window. After success, confirm all three tables, both composite unique constraints, both exclusion constraints, and the partial unique index exist. Check RLS and that `anon` and `authenticated` have no effective table privileges. Verify the API can read the new tables and that the worker can claim and update the outbox under its configured role. Deploy the API and frontend after the migration, then smoke-test with synthetic accounts.

   ```sql
   select c.relname, c.relrowsecurity,
          has_table_privilege('anon', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') as anon_has_access,
          has_table_privilege('authenticated', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') as authenticated_has_access
   from pg_class c
   join pg_namespace n on n.oid = c.relnamespace
   where n.nspname = 'hirewise'
     and c.relname in ('interviews', 'interview_audit', 'interview_notification_outbox');
   ```

   Expect three rows with RLS enabled and both access columns false.

4. If the application rollout needs to be reverted after 022 commits, stop the worker and roll back the application first, leaving the additive schema in place to preserve bookings, audit events, and queued notifications. Migration 022 was exercised on disposable PostgreSQL and remains unapplied to the shared database.

## Real notification delivery to a team inbox

1. Use a separate staging Supabase project or disposable database populated only with synthetic records. On staging, confirm migration 022 is present and the API and worker target the same isolated database. Disable any recurring delivery worker while testing.
2. In Resend, verify a team-owned sending domain or subdomain. Create a **Sending access** key scoped to it. Inject `DATABASE_URL` for the isolated staging database, `INTERVIEW_EMAIL_FROM` for a sender on the verified domain, and `RESEND_API_KEY` from the team secret manager into a dedicated worker shell. [Resend domain verification](https://resend.com/docs/dashboard/domains/introduction), [Resend API key permissions](https://resend.com/docs/dashboard/api-keys/permissions)
3. Use a synthetic candidate account whose Supabase Auth email is the team-controlled inbox. Create a synthetic application and shortlist it. Use an assigned recruiter, an active test interviewer, and a vacancy with a saved round plan. Schedule a future slot with a synthetic in-person location and choose **Send invitation**. The worker reads the recipient saved from the linked Auth account, and `--limit 1` applies to the whole outbox. Before each invocation, use staging SQL Editor or the exact worker database connection to inspect all pending events. Confirm there is exactly one row, with the expected interview ID, event kind and test inbox address. Stop if any other row appears.

   ```sql
   select interview_id, version, kind, recipient, available_at
   from hirewise.interview_notification_outbox
   where state = 'pending'
   order by available_at, id;
   ```

4. From `backend`, run `python -m interview_notifications --send-live --limit 1` with the installed backend environment. Confirm the outbox row shows `state = 'sent'`, `attempts = 1`, and a non-null `sent_at`. Check Resend's delivery event and receipt in the team inbox. Verify the invitation subject, UTC time, and synthetic arrangements. Run the command again against the empty queue and confirm there is no duplicate.
5. Reschedule the same interview, then cancel it. Precheck and run the worker separately for each event. Verify one update with the new UTC time and one cancellation with the synthetic reason and without the meeting arrangements. Record event IDs, outcomes, and timestamps. Remove the temporary key and discard the isolated test data afterward.

## Reproduction

- Use a disposable PostgreSQL database named `hirewise_sprint2_test` on loopback and set `INTERVIEW_TEST_DATABASE_URL` to its DSN. The fixtures create separate databases, run the migrations, seed synthetic accounts and clean up after use.
- Install `backend/requirements.txt` and run `python -m unittest discover -v` from `backend`. Put Tesseract on `PATH` for the existing OCR regressions.
- From `frontend`, run `npm ci --ignore-scripts`, `npx playwright install chromium` and `npm run test:e2e`. Set `PLAYWRIGHT_PYTHON` if the backend virtual environment uses a different Python executable. The Playwright configuration starts both local servers.
- Install `backend/requirements-security.txt` and Gitleaks, then run the subcommands in [scripts/security-checks.sh](scripts/security-checks.sh). The workflow collects screenshots, JUnit results and JSON security reports as artifacts.
