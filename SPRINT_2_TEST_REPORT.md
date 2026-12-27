
# Sprint 2 interview scheduling test report

- **Branch** `feature/sprint-02-interview-scheduling`
- **Base** `659d84c` from fetched `origin/main`, including the Sprint 1 redesign and SCRUM-263
- **Verification dates** 26 and 27 December 2026
- **PR #43 head under review** `d1fd0fe` plus the local CI fixes

## Results

| Check | Local result | Evidence |
| --- | --- | --- |
| Python unittest and FastAPI | 309 passed with zero skips, including the PostgreSQL and real OCR regressions. | [Unittest log](test-results/unittest.log) |
| PostgreSQL integration and migrations | All 25 passed on disposable PostgreSQL 17.12, with all 22 migrations applied and `btree_gist` 1.7 available. Verified booking races, rollback, and direct client-role permissions. | [Integration log](test-results/postgresql-integration.log), [Database fixture](backend/interview_test_support.py) |
| Concurrent booking and terminal-stage stress | The 26 December run recorded 100 passes across five scenarios. The 27 December integration run exercised the same five race scenarios. | [Integration log](test-results/postgresql-integration.log) |
| Scanned-PDF OCR | All 11 document tests passed, including three cases using real Tesseract for an image-only scan, mixed-page provenance, and sparse native text. | [OCR log](test-results/ocr-regression.log), [OCR comparison log](test-results/ocr-parity.log) |
| Browser acceptance | One pinned Chromium lifecycle scenario passed with eight screenshots, including terminal email failure and automatic cancellation on withdrawal after a vacancy plan edit. The API and database were real, with synthetic Supabase authentication and fake email delivery. | [HTML report](frontend/playwright-report/index.html), [JUnit report](frontend/test-results/junit.xml) |
| Frontend lint and build | Both passed after a clean lockfile install. Vite reported the existing bundle-size warning. | [Lint output](test-results/frontend-lint.log), [Build output](test-results/frontend-build.log) |
| npm dependency audit | Zero known advisories at the configured low-or-higher threshold. | [npm audit output](test-results/security/npm-dependencies.json) |
| Python dependency audit | Baseline exit 1 with one advisory in 27 packages. Updated exit 0 with 26 packages and zero known advisories. | [Baseline audit](test-results/security/python-dependencies-before.json), [Updated audit](test-results/security/python-dependencies.json) |
| Python source scan | Bandit 1.9.4 exited 0 with zero findings at the configured medium-or-higher severity and confidence thresholds. | [Bandit output](test-results/security/python-source.json) |
| Git secret scan | Gitleaks 8.30.1 found zero leaks in 95 commits and the current text patch. | [Redacted history scan](test-results/security/git-secrets.json), [Redacted patch scan](test-results/security/feature-diff-secrets.json) |
| Workflow validation | actionlint 1.7.12 passed. The pinned PostgreSQL container reached healthy status, and the workflow's exact readiness step succeeded through the dynamic host port. | [actionlint output](test-results/actionlint.log), [Container verification](test-results/postgresql-service.log) |

## PR #43 verification

The tests job failed during **Initialize containers**. The runner passed the single-quoted, multiword health command through Docker service options, and Docker parsed `-U` as a CLI flag and exited 125. The workflow now uses GitHub's documented `--health-cmd pg_isready` syntax. Before tests, Psycopg connects through the dynamically published loopback port to `hirewise_sprint2_test`, executes `SELECT 1`, and exports the connection after success. Docker Desktop 29.9.3 initialized the exact pinned image and reported it healthy. Docker Hub's CDN lookup failed locally, so the test used the same verified digest from Docker Official Images on ECR Public. [Failed tests job](https://github.com/Niru1234-admin/hirewise/actions/runs/52052919398/job/160947962802), [GitHub PostgreSQL service documentation](https://docs.github.com/en/actions/tutorials/use-containerized-services/create-postgresql-service-containers)

The security job failed because `pip-audit` resolved Pillow 13.0.0 and reported one vulnerability, CVE-2026-137940 (GHSA-rr9w-vmjp-9cg9). The advisory covers a process crash in ImageMath integer division and modulo. The Pillow advisory names 13.1.0 as the patched version, while the GitHub Advisory Database lists no published fix. Pillow's GitHub Releases and PyPI both listed 13.0.0 as the latest stable release on 27 December 2026. [Failed security job](https://github.com/Niru1234-admin/hirewise/actions/runs/52052919398/job/160947962859), [Pillow advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9), [GitHub Advisory Database](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9), [Pillow releases](https://github.com/python-pillow/Pillow/releases/latest), [Pillow on PyPI](https://pypi.org/project/Pillow/)

Pillow was a direct requirement for PDFium's optional `to_pil()` adapter and for synthetic scan generation in tests. The resolved dependency metadata showed no mandatory transitive Pillow requirements. pypdf declares it for its optional `image` and `full` extras, which the project does not install. The OCR routing uses only pypdf's image count. The sparse-text regression exercises that path in a clean Python 3.12.10 environment without PIL.

| File | Change |
| --- | --- |
| `.github/workflows/verification.yml` | Use the single-token service health check and require a successful query to the disposable database before tests. The pinned image, dynamically assigned port, fixture migrations, and test jobs are preserved. |
| `backend/requirements.txt` | Remove `Pillow>=11,<14`, which resolved to `pillow==13.0.0`. All other resolved runtime package versions matched between the two audit runs. |
| `backend/cv_documents.py` | Encode the existing PDFium RGB raster to lossless PNG with `struct` and `zlib` before piping it to Tesseract. The PDF validation, raster limits, subprocess timeout, overall deadline, and child environment allowlist still apply. |
| `backend/test_cv_processing_v2.py` and `backend/test_fixtures/synthetic_scanned_cv.pdf` | Reuse a PDF made by the previous synthetic fixture generator and exercise OCR on a scan with a sparse native text layer. |
| `SPRINT_2_TEST_REPORT.md` | Record the CI failures, changes, and verification evidence. |

The PNGs decoded to identical RGB pixels on the scan, an odd-width color page, and a large page near the raster cap. Seven paired OCR runs returned identical text. Median time on the synthetic scan was 0.516 seconds before and 0.469 seconds after. The expired-deadline check also passed. Standard-library PNG encoding kept the existing compressed handoff to Tesseract. [OCR comparison log](test-results/ocr-parity.log)

The checks found no remaining advisories in the audited dependencies, and the Python audit gate still enforces failures. Local verification used Windows with Python 3.12.10, Node 26.13.1, and Tesseract 5.5.3, plus the pinned Linux PostgreSQL image and Playwright's pinned Chromium. The hosted Ubuntu jobs, which use Node 24, await the next PR run after review. The existing Vite large-chunk warning still appears. Automated coverage is sufficient for this patch. Staging checks for real Supabase authentication and email delivery remain rollout checks. Local tests used disposable databases, synthetic accounts, and fake email delivery.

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

| Review requirement | Regression evidence | Result |
| --- | --- | --- |
| Plan pinning | `test_application_keeps_first_plan_after_vacancy_edits_and_cancellation` saves a new plan through the recruiter API and checks the old application and an unbooked application. `test_unsuccessful_first_booking_does_not_pin_plan` forces a slot conflict before a plan edit. The browser test books the second round after the vacancy removes its current rounds. | Passed |
| Terminal stages | `test_withdrawal_cancels_future_interviews` and `test_rejection_cancels_future_interviews` check past history, slot reuse, stage replays and cancellation events. `test_cancellation_outbox_failure_rolls_back_both_terminal_transitions` forces a failure. The withdrawal and rejection race tests check application-row serialization. The browser test checks refreshed candidate and recruiter views. | Passed |
| Retries and terminal failure | The invitation test simulates provider acceptance with a lost acknowledgement and checks a single delivery using the same ID. Reschedule and cancellation replay checks verify that event counts stay stable. `test_worker_stops_at_attempt_limit_or_event_expiry` covers both retry limits. Recruiter API and browser assertions cover failure visibility after subsequent changes. | Passed with fake email delivery |

## API and lifecycle decisions

The implementation follows the existing API prefixes and the SCRUM-263 version model.

| Endpoint | Contract |
| --- | --- |
| `GET /api/staff/recruiter/vacancies/{vacancy_id}/applicants/{application_id}/interviews` | Lists interviews with their latest email status and any failed email kinds. Returns the application's pinned plan and rounds, or the vacancy's current plan before the first booking, along with eligibility and active interviewer options. |
| `POST` to the same collection | Creates a `scheduled` booking with `plan_version`, `round_number`, `interviewer_id`, `starts_at`, `ends_at`, and exactly one of `meeting_url` or `location`. Returns 201 and interview version 1. |
| `POST` to `/{interview_id}/invite`, `/reschedule`, or `/cancel` under that collection | Each change requires `expected_version`. Rescheduling also requires the replacement arrangements. Cancellation requires a reason. A stale version, invalid transition, or slot conflict returns 409. |
| `GET /api/me/applications/{application_id}/interviews` | Returns the signed-in owner’s published invitations and their later cancellation status. |
| `GET /api/staff/interviewer/interviews` | Returns bookings assigned to the signed-in active interviewer. |

- The first committed booking pins the application's plan version in the same transaction. Subsequent bookings and the workspace use that version, including after the original booking is cancelled. Vacancy plan edits create separate versions. The database foreign key binds every interview and its retained booking history to the application's pin. A candidate can hold one active booking per application and round. Candidate and interviewer calendar constraints both use half-open intervals across vacancies. Writes lock the participating calendars in a consistent order to serialize concurrent conflicts.
- The editor accepts UTC, email includes UTC, and read views display the browser’s local time zone. Bookings require an offset-bearing timestamp, a future start, and a duration from one minute to eight hours.
- `scheduled` is an internal booking. An invitation switches it to `invited` and publishes it even while email is pending. Rescheduling preserves the interview status and round binding. Withdrawal and rejection cancel every future active booking, release its calendar reservations, and preserve the audit and interview history. Only published bookings queue a cancellation email. Rejection uses a standard candidate-facing cancellation reason and keeps the recruiter's reason in stage history. If the linked account no longer has an email, cancellation uses the recipient captured on the preceding notice. Stage changes and booking mutations serialize on the application row, and the stage, history, cancellations, audits and outbox rows commit together.
- A repeated booking request conflicts while an active booking exists for that round. A cancelled round can be booked again from the pinned plan. Exact invite, reschedule and cancel replays with the original version return 409 after a successful commit. Withdrawal replays return 200 and stale rejection replays return 409. Each committed change creates at most one notification event for its interview version. After an ambiguous response, reload the record to confirm the result.

## Running the notification worker

The API writes the outbox alongside each published change. It never starts a delivery worker. Candidates can read invitations in the portal as soon as the transaction commits. Recruiters can use **Reload interviews** to see the latest email state and any terminal failures, including failures from earlier versions.

- **Development and CI.** Use the disposable database and synthetic accounts in the reproduction instructions. Leave the live worker off and omit the Resend credentials. The portal works with pending emails. Use the integration tests or the Playwright fixture to process events with a fake provider when exercising delivery state. Keep fake delivery confined to the disposable database.
- **Live.** After migration and deployment approval, run a supervised recurring job independently of FastAPI. From `backend`, invoke `python -m interview_notifications --send-live --limit 20` with the same environment's `DATABASE_URL`, a verified `INTERVIEW_EMAIL_FROM`, and a sending-only `RESEND_API_KEY` from secret storage. The batch exits after the configured limit or when no eligible rows remain. Configure the interval and batch limit for the expected volume. Monitor queue age, terminal failures and nonzero worker exits. The staging inbox procedure below covers approval and verification for a real provider smoke test.
- **Retries.** Workers claim a single eligible row at a time and serialize delivery by interview version. Temporary failures back off from 30 seconds up to six total attempts. Every attempt uses the existing event ID as the provider idempotency key, including a retry after an ambiguous provider response or a failed database commit. The 23-hour event deadline stays within the provider's 24-hour key lifetime. A permanent error, exhausted attempt budget or expired event is terminal. The recruiter has no manual retry action for terminal rows. A `sent` row records provider acceptance. [Resend idempotency documentation](https://resend.com/docs/dashboard/emails/idempotency-keys)

## Security and unresolved issues

| OWASP Top 10:2025 | Control and evidence |
| --- | --- |
| A01 Broken Access Control | Verified bearer authentication, vacancy assignment, application ownership, and active interviewer scope. `test_sec_01_role_privileges_and_rls` checks RLS and privilege revocation for both Supabase client roles. `test_sec_04_mutations_cannot_cross_application_scope` verifies nested record scope. |
| A02 Security Misconfiguration | The three scheduling tables enable RLS and revoke client-role access, including inherited default table grants. Test services use loopback, synthetic config and database names reserved for tests. |
| A03 Software Supply Chain Failures | GitHub Actions and the PostgreSQL image are pinned by digest or commit. CI installs from the npm lockfile, verifies the Gitleaks archive hash and runs reusable dependency and source scans. The Python audit gate remains active. The updated scan found zero known advisories. |
| A04 Cryptographic Failures | New online meeting links require HTTPS and the optional email provider uses a fixed HTTPS endpoint. Existing Supabase bearer verification is reused. Production transport and secret configuration were outside the isolated verification. |
| A05 Injection | SQL inputs are bound, state and input sizes are validated, and text is rendered as text. The backend accepts direct HTTPS joins from Google Meet, Zoom and Microsoft Teams without fetching or resolving the submitted URL. `test_sec_02_input_validation_and_safe_error_responses` exercises rejected inputs. |
| A06 Insecure Design | PostgreSQL owns the uniqueness and overlap constraints. Version checks, transaction-scoped authorization, and consistently ordered calendar locks cover booking races and stale changes. |
| A07 Authentication Failures | Missing and invalid bearer credentials fail closed. Recruiter and interviewer membership is checked against server-side records. The browser fixture uses isolated contexts for each role. |
| A08 Software or Data Integrity Failures | State, audit and notification writes share a transaction. `test_sec_03_outbox_failure_rolls_back_state_and_audit` verifies failure atomicity. |
| A09 Security Logging and Alerting Failures | Successful changes record actor, version, action and time. Denials and worker results use metadata-only logs. Failed notifications are visible to the recruiter. Production alert routing was unverified. |
| A10 Mishandling of Exceptional Conditions | Database failures return a generic 503, invalid payloads a generic 422, and booking conflicts a 409. Private responses use `Cache-Control: private, no-store`. The worker applies bounded timeouts and retries. |

[OWASP Top 10:2025](https://top10.owasp.org/2025/)

- **Hosted verification and live delivery.** The verification workflow runs on pull requests, pushes to `main`, and manual dispatch once it is on the default branch. The PR fixes were validated locally and await hosted checks. The browser and integration tests used fake delivery. The inbox procedure below covers a separately approved staging smoke test.

## Migration 022 rollout

Migration 022 adds three private tables, two unique keys on existing tables, and a nullable application plan pin that references a plan version for the same vacancy. Existing applications, including guest applications, start with a null pin. There is no backfill or deletion. The foreign keys bind each interview to the application, candidate, vacancy, pinned plan version and round. Active interviews are unique per application and round. GiST exclusion constraints prevent interviewer and candidate overlaps and allow adjacent slots. New references restrict hard deletes of records linked to an interview or its audit history.

The three new tables have RLS enabled with no client policies, and `PUBLIC`, `anon`, and `authenticated` lose any default table grants. The FastAPI and worker database roles need the appropriate table privileges and an RLS access path, such as table ownership or the project's configured server-side role. Keep runtime credentials server-side. The read-only shared project check confirmed the 021 parent tables and their keys, ownership and schema privileges for the configured role, `REFERENCES` on `auth.users.id`, and `btree_gist` 1.7 available but uninstalled. All three 022 tables were absent. [Supabase database roles](https://supabase.com/docs/guides/database/postgres/roles), [PostgreSQL btree_gist](https://www.postgresql.org/docs/17/btree-gist.html)

1. After approval, confirm the intended Supabase project and the schema and migration history through 021. Confirm the migration role can alter both parent tables, create in `hirewise`, use `auth`, reference `auth.users`, and install `btree_gist` in `extensions` if needed. Confirm the runtime privileges for the API and worker roles. Rehearse with the same roles and extensions on staging, and confirm a current backup and a low-traffic window. Both parent-table indexes build under an exclusive lock.
2. If the project's established rollout uses Supabase CLI, run `supabase migration list --linked` and `supabase db push --linked --dry-run`, confirm that only 022 is pending, then use `supabase db push --linked`. For a project that tracks SQL files outside Supabase CLI, configure the `hirewise-shared-migration` libpq service with the approved direct connection and TLS settings, use a password prompt or the team's protected password file, run the command below, and record 022 in the project's release log. Use one rollout path. [Supabase CLI migration commands](https://supabase.com/docs/reference/cli/supabase-db-push), [Supabase connection guidance](https://supabase.com/docs/guides/database/connecting-to-postgres)

   ```powershell
   psql -X -v ON_ERROR_STOP=1 --dbname="service=hirewise-shared-migration" --file=supabase/migrations/022_create_interview_scheduling.sql
   ```

3. The file owns its transaction and sets a 5-second lock timeout and a 60-second statement timeout. On error, confirm the transaction rolled back, identify the lock or privilege issue, and retry in the maintenance window. After success, confirm all three tables, the application plan column and foreign key, both composite unique constraints, both exclusion constraints, and the partial unique index exist. Check RLS and that `anon` and `authenticated` have no effective table privileges. Verify the API can set the application pin and that the worker can claim and update the outbox under its configured role. Deploy the API and frontend after the migration, then smoke-test with synthetic accounts.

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
