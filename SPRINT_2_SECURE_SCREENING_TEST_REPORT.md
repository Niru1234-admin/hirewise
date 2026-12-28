# Sprint 2 secure screening test and rollout report

- **Branch** feature/sprint-02-secure-screening
- **Base** 762ab28, merged PR #43
- **Verification date** 27 December 2026

## Initial batch verification

| Check | Actual result | Evidence |
| --- | --- | --- |
| Backend | 321 passed, zero skipped. The total includes 25 existing scheduling and lifecycle PostgreSQL tests, seven new secure-screening PostgreSQL tests and five new scanner/document tests. | [Full unittest log](test-results/secure-screening/unittest.log) |
| PostgreSQL | 32 integration cases passed against disposable PostgreSQL 17.12 with migrations 001?024. New cases cover consent, account and vacancy scope, manual stage progression, verification and replacement, weight revisions, and database integrity. | [Integration tests](backend/test_secure_screening_postgres.py), [Fixture](backend/interview_test_support.py) |
| Scanner and OCR | ClamAV 1.5.5 returned a clean verdict for a synthetic PDF and detected the standard harmless EICAR test file. Tesseract 5.5.3 and PDFium passed three existing real OCR cases and the new OCR subprocess case. | [Scanner tests](backend/test_cv_file_security.py), [Full unittest log](test-results/secure-screening/unittest.log) |
| Chromium | Two scenarios passed, one for secure screening and one for the existing interview lifecycle. The reports contain five secure-screening screenshots and eight scheduling screenshots. | [Browser log](test-results/secure-screening/playwright.log), [HTML report](test-results/secure-screening/playwright/html/index.html), [JUnit](test-results/secure-screening/playwright/junit.xml) |
| Frontend | ESLint and the production build passed. Vite emitted the existing large-chunk warning. | [Lint](test-results/secure-screening/frontend-lint.log), [Build](test-results/secure-screening/frontend-build.log) |
| Dependency audits | Python and npm both exited zero. The npm check retained the low-or-higher threshold. | [Python audit](test-results/secure-screening/python-dependencies.json), [npm audit](test-results/secure-screening/npm-dependencies.json) |
| Source and secrets | Bandit exited zero at the existing medium-or-higher severity and confidence thresholds. Gitleaks 8.30.1 reported zero findings on 96 commits and the feature change set. | [Bandit](test-results/secure-screening/python-source.json), [Gitleaks history](test-results/secure-screening/git-secrets.json), [Gitleaks change set](test-results/secure-screening/feature-diff-secrets.json) |
| Workflow | actionlint 1.7.12 passed. Verification retains its existing jobs, pinned actions, thresholds and artifact uploads. The tests job adds the pinned ClamAV service and uses its dynamic port for the clean/EICAR test. | [Workflow](.github/workflows/verification.yml), [actionlint](test-results/secure-screening/actionlint.log) |

Local verification used Python 3.12.10, Node 26.13.1 and Playwright's pinned Chromium on Windows. Backend integration and browser tests used synthetic identities, a private storage fixture and disposable databases. The browser fixture emulated the local scanner protocol. The backend suite also exercised the actual ClamAV daemon independently. Candidate extraction tests used synthetic model replies, and the scheduling scenario used a fake email provider. Hosted Actions and deployed Supabase behavior await the reviewed rollout.

## Story acceptance and evidence

The executable Python method names below can be run individually with unittest. Each browser ID identifies a step and a screenshot attachment in the HTML report.

| Story | Expected | Observed locally | Executable cases and evidence |
| --- | --- | --- | --- |
| SCRUM-258 | Require a fresh, explicit choice before submitting. Store the choice, notice version and time per application. Declined and historical rows bypass AI processing. | Both choices submitted. Missing choice and stale notice returned 422. An exact retry returned 200 and a changed choice returned 409. Declined and historical applications could access manual screening. Direct profile, scoring and evidence requests reached the consent gates, and the AI extraction mock recorded no calls for either application. | **test_scrum_258_submission_consent_and_direct_ai_routes** ? **SCRUM-258-E2E** |
| SCRUM-259 | Assigned recruiters can create criteria without AI, record evidence against an approved version and move the application through the existing human stage flow. | Manual criteria creation and approval worked with the model idle. An unassigned recruiter received 404 and a candidate received 403. Incomplete, stale and conflicting reviews were rejected. The existing stage API recorded screening, shortlist and rejection reasons. A legacy application accepted a manual review and remained unscored and unranked. Chromium exercised the manual review and shortlist. | **test_scrum_259_manual_evidence_audit_and_stage_progression**, **test_scrum_259_can_create_and_approve_criteria_without_ai** ? **SCRUM-259-E2E** |
| SCRUM-262 | Require a clean local scanner verdict before PDF parsing and storage. Reject malformed, active, oversized or unverified input. Preserve OCR and protect extraction against CV instructions. | Unsupported, oversized, malformed, active and over-page-limit fixtures returned the expected denial. A detection and a scanner outage reached no storage writes. Missing, truncated and error verdicts failed closed. Clean/EICAR results came from real ClamAV. The OCR worker extracted the text from the synthetic scan. Existing prompt-injection and evidence-verification regressions passed. | **test_scrum_262_scanner_failure_and_unsafe_uploads_never_reach_storage**, [five CV file security tests](backend/test_cv_file_security.py), [existing CV processing tests](backend/test_cv_processing_v2.py) ? **SCRUM-262-E2E** |
| SCRUM-260 | Save weights to hundredths of a percent and require a new approval after editing. Sum only verified supported criteria, scope versions to the vacancy, and flag previous results. | Python at 70.25% and SQL at 29.75%, with Python alone verified, produced 70.25%. Editing the weights to 25.00% and 75.00% blocked calculation until approval and then produced 25.00%. Prior versions remained auditable. Negative, fractional-basis-point, nonfinite, boolean, missing and incorrectly totaled inputs were rejected. The other vacancy's approval, interview schedule and human stages were unchanged. | **test_scrum_260_known_contributions_versions_and_vacancy_isolation**, **test_screening_tables_and_weights_enforce_database_integrity** ? **SCRUM-260-E2E** |
| SCRUM-256 | Preview private verified pages, replace before submitting, attach the final selection and protect submitted snapshots. | Preview returned a private PNG to the owner. Signed-out, cross-account and consumed-upload requests were denied. The replacement bytes were the submitted CV, and the earlier upload stayed unconsumed. SQL snapshot mutation and storage-byte substitution were rejected. Chromium exercised selection, preview invalidation, replacement and submission. | **test_scrum_256_preview_ownership_and_only_replacement_is_attached** ? **SCRUM-256-E2E** |

## Security findings and limitations

| OWASP Top 10:2025 risk | Finding, control and evidence |
| --- | --- |
| A01 Broken Access Control | Previously, authorization to review a vacancy also authorized AI operations on its applicant CVs. Application-specific consent now gates those operations, recruiter access still uses assigned vacancy scope, and upload previews require a matching candidate and vacancy. Migrations explicitly revoke client-role privileges on private screening data. Verified by SCRUM-258, SCRUM-259 and SCRUM-256 API and PostgreSQL tests. |
| A02 Security Misconfiguration | Scanner access is fixed to a local Unix socket or TCP loopback. The CV bucket and runtime secret are server-side. The production bucket policies, scanner installation and ingress settings are rollout checks. |
| A03 Software Supply Chain Failures | Both dependency audits passed at their existing thresholds. CI uses a pinned ClamAV image with bundled signatures for reproducible tests. Production requires a maintained engine, signature updates and the established package review process. |
| A04 Cryptographic Failures | Each new upload stores a SHA-256 digest of the scanned bytes. The server compares it on later reads and uses a random object name. Production storage TLS, database TLS, server key isolation and at-rest controls depend on the deployment configuration. The tampered-object test passed. |
| A05 Injection | The parser rejects PDF actions, embedded content and external streams. The existing instruction-pattern and evidence checks still guard the local model, which receives CV text as untrusted input and returns source-checked quotes. Pattern detection is incomplete, and recruiters still verify substantive evidence. |
| A06 Insecure Design | Candidates choose either workflow for each submission. Manual reviews use active approved criteria and retain human stage decisions. The list defaults to submission order. Optional coverage ranks apply to applicants with current scores. Interview scheduling reads its own plan and stage data. |
| A07 Authentication Failures | The existing Supabase bearer lookup and staff role checks protect the new routes. Tests exercise unauthorized and wrong-owner requests with synthetic authentication. |
| A08 Software or Data Integrity Failures | Immutable submitted upload pointers and consent, verified-upload metadata protection, before-read integrity checks, append-only review history through the API and versioned criteria avoid silently reusing stale evidence. PostgreSQL rejects inconsistent percentage totals and cross-vacancy manual review references. |
| A09 Security Logging and Alerting Failures | Scanner and document failures log outcome classes. Raw scanner and PDF subprocess diagnostics stay out of the API logs. Configure operational alerts for scanner errors, signature age and storage reconciliation. |
| A10 Mishandling of Exceptional Conditions | Bounded multipart bytes and time, page and stream limits, raster limits, process budgets and scanner failure responses restrict resource use. Linux workers have CPU and address-space limits. The Windows test host exercised subprocess wall time limits, and production process isolation and load verification remain rollout checks. |

Review scope covers the changed screening surfaces. A locally scanned PDF can still contain novel malicious content. The validation policy deliberately rejects PDFs with interactive forms and actions, including links encoded as actions. Exporting a flat PDF is the supported recovery. Uploaded files selected for preview but omitted from submission expire through the existing cleanup function. Historical submissions retain their original references and are scanned when read. The migration makes no claim about a historical file's original digest.

Candidate-specific AI integrates through the CV profile, match score, evidence and rank paths. Vacancy-only criteria drafting is independent of candidate consent. The current code has no candidate-specific background worker, personalised interview prompt generator or AI summary endpoint. Future candidate-specific workers and endpoints must read the stored application choice within their authorized scope and use the same positive-consent requirement before sending candidate data to a model. [OWASP Top 10:2025](https://top10.owasp.org/2025/0x00_2025-Introduction/), [OWASP File Upload Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html), [ClamD protocol](https://docs.clamav.net/manual/Usage/ClamdProtocol.html)

Earlier runs caught an invalid multipart context manager, synthetic emails rejected by normal validation, outdated mock row shapes, and a browser assertion that selected a hidden option. The final runs incorporated the fixes and retained the existing gates. The original scheduling report and its evidence paths remain available.

## Rollout after approval

1. Confirm the intended project, migration history through 022, a restorable backup and an approved maintenance window. Test the release on a separate synthetic-data staging project. The new constraints and indexes lock existing tables while being added. Each migration has a five-second lock timeout and a 60-second statement timeout.
2. Provision an updated local clamd daemon with current signatures and automated updates. Set **one** of **HIREWISE_CLAMD_SOCKET** or **HIREWISE_CLAMD_PORT** for the API. Prefer the Unix socket with filesystem access limited to the API identity. For TCP, bind the daemon to loopback in the API's network namespace. Configure **StreamMaxLength** above 5 MiB, **MaxFileSize** at least 5 MiB, **MaxScanSize** to cover the accepted documents, and **AlertExceedsMax yes** so scanner limit events produce a rejection. Verify startup using a synthetic clean PDF and the in-memory EICAR test. Apply the ingress request cap of 5 MiB plus 16 KiB to the CV upload endpoint and enforce bounded connection time and concurrency at the ingress. Run the API and its parser processes under a restricted OS identity with process, CPU and memory limits. Keep Tesseract with English language data available. [ClamAV configuration](https://docs.clamav.net/manual/Usage/Configuration.html), [ClamAV scanning](https://docs.clamav.net/manual/Usage/Scanning.html)
3. Verify that **candidate-cvs** is private, allows PDF uploads up to 5 MiB and has no bearer-client policy granting browser access to CV objects. Use the existing backend storage credential from secret storage. Rehearse the migration and runtime role permissions, including the approved private-table writes. If the runtime role differs from the migration owner, provision the necessary private-table privileges and EXECUTE on **hirewise.valid_screening_weights(jsonb)** for that role only. The audit trigger needs INSERT on **hirewise.vacancy_criteria_edit_history**.
4. Use the project's approved migration tool, from the repository root. With Supabase CLI, check the linked project, run the list and dry-run commands, confirm only 023 and 024 are pending, then run the push. For a SQL-managed project, use the approved libpq service and TLS settings to execute 023 and then 024, stopping if either fails. Record both migrations in the release ledger using the chosen migration process. If a file fails, confirm its transaction rolled back before addressing the error and retrying. [Supabase CLI migration push](https://supabase.com/docs/reference/cli/supabase-db-push)
   Supabase CLI

   ```
   supabase migration list --linked
   supabase db push --linked --dry-run
   supabase db push --linked
   ```

   SQL-managed release

   ```
   psql -X -v ON_ERROR_STOP=1 --dbname="service=hirewise-shared-migration" --file=supabase/migrations/023_secure_application_screening.sql
   psql -X -v ON_ERROR_STOP=1 --dbname="service=hirewise-shared-migration" --file=supabase/migrations/024_weighted_and_manual_screening.sql
   ```

5. After migration, verify the consent/verification columns, snapshot guards, criteria integrity constraints, private review tables, grants and RLS. Install the backend requirements and deploy the API and frontend together. The submission API now requires the explicit choice, notice version **2026-12-27-v1**, and a verified upload. Have candidates reload any open application forms after deployment. Historical unconsumed uploads will need a fresh upload. Existing approved criteria without explicit weights keep their original scorer until the next approval, which allocates initial weights using the existing priority ratios if the recruiter has not entered them.
6. Run the staging smoke checklist and verify eligibility for release before exposing the intake. Run **purge_expired_uploads()** from **backend/cv_uploads.py** on the existing maintenance schedule using the same approved environment. For a storage object orphaned by an ambiguous database or storage response, reconcile against **hirewise.cv_uploads** before any cleanup. If a release fails, pause affected intake and preserve the migrations and recorded snapshots while restoring a corrected application build. Keep live email delivery disabled for this verification.

The ordered migration files are [023 secure application screening](supabase/migrations/023_secure_application_screening.sql) and [024 weighted and manual screening](supabase/migrations/024_weighted_and_manual_screening.sql). Both ran only in disposable test databases.

## Essential staging smoke checks

- Use synthetic authorized accounts to confirm a verified PDF preview and submission through the deployed TLS host, including a narrow mobile viewport. In the same environment, confirm another synthetic account and a direct browser storage request cannot retrieve the private upload.
- Verify the deployed scanner socket permissions and signature freshness. Exercise a clean scan and a temporary staging-only scanner outage, then confirm recovery and the candidate-facing error.
- Run one consented synthetic extraction through staging's actual local Ollama and one declined application through manual screening. Confirm the scheduled interview and its outbox remain usable with live delivery disabled.

## Reproduction

Use a loopback database named **hirewise_sprint2_test** and point **INTERVIEW_TEST_DATABASE_URL** to it. The test helper creates and drops a separate database per integration fixture and applies all migrations there. Put Tesseract on PATH, set **HIREWISE_TEST_CLAMD_PORT** to a disposable local scanner and run **python -m unittest discover -v** from **backend**. Set **PYTHON_DOTENV_DISABLED=1** so the API cannot load workstation settings while testing. From **frontend**, run **npm run lint**, **npm run build**, and **npm run test:e2e**. Use **HIREWISE_E2E_EVIDENCE_DIR** to keep browser artifacts under **test-results/secure-screening/playwright**. Audit invocations and CI artifact retention are defined in [security-checks.sh](scripts/security-checks.sh) and the [verification workflow](.github/workflows/verification.yml).

## Final pre-commit review

| Review area | Finding and resolution |
| --- | --- |
| Existing application flows | The base commit already required an account for both upload and submission. The older guest records remain readable to assigned staff and eligible for manual screening. The review restored validation of PDFs sent without a per-part MIME header and idempotent acknowledgement of a completed account-linked legacy submission. Acknowledgement leaves the legacy consent fields empty. |
| AI consent | Direct tests exercised profile read, extraction, explicit retry and correction, match score read and calculation, evidence read and update, and applicant ranking for both declined and missing consent. The file reader and model were never called for the blocked profile operations, and the scoring function was never called for the blocked scoring operations. Legacy AI evidence seeded before migration stayed in the database while the guest application entered manual screening. |
| Scanner failures | Bounded multipart buffering now keeps unverified files out of application temporary storage. The scanner reads one complete response through connection close and rejects incomplete, oversized or extra response data. An actual stopped daemon returned HTTP 503 before PDF parsing or storage. Unsafe PDFs that passed the malware scan were rejected by isolated structural validation before storage, rendering or OCR. |
| Migration preservation | A database populated at 022 was upgraded through 023 and 024. Existing columns matched before and after for guest and account-linked applications, their uploads, stage history, criteria drafts and approvals, CV profiles and match history, and interview plans, rounds, bookings, audit and notification outbox. The candidate could replay an existing submission without acquiring consent. |
| Human decisions | Saving a manual review left the application stage unchanged until a recruiter submitted an explicit stage transition with a reason. Reweighting and recalculating the CV score left the application stages and booked interview unchanged. The current system has no automated final hiring decision path. |
| CI scanner | Validated the pinned image, bundled signatures, TCP port, dynamic host-port mapping and exact health command using Docker and actionlint. The backend workflow now fails early if the mapped scanner port is missing, so a workflow misconfiguration cannot silently skip the real scanner test. [GitHub Actions service containers](https://docs.github.com/en/actions/tutorials/use-containerized-services/use-docker-service-containers), [ClamAV Docker documentation](https://docs.clamav.net/manual/Installing/Docker.html) |

The final pre-commit run passed **325 backend tests with zero skips**, including 33 disposable PostgreSQL integration cases, and **two Chromium scenarios**. The actual scanner-outage check passed separately, as did Bandit, actionlint and the redacted change-set secret scan. [Backend log](test-results/secure-screening/pre-commit/backend.log), [Browser log](test-results/secure-screening/pre-commit/playwright.log), [Browser report](test-results/secure-screening/pre-commit/playwright/html/index.html), [Scanner outage](test-results/secure-screening/pre-commit/scanner-outage.log), [CI scanner health and actionlint](test-results/secure-screening/pre-commit/clamav-workflow.log), [Bandit](test-results/secure-screening/pre-commit/python-source.json), [Gitleaks](test-results/secure-screening/pre-commit/gitleaks.json)

Hosted GitHub Actions and deployed Supabase authentication, storage policies, scanner configuration and Ollama remain staging checks. Candidates need to reload a pre-release application form and re-upload any unsubmitted legacy CV that lacks a verification record. The populated upgrade used only synthetic records and disposable PostgreSQL.

## Changed files

52 files changed in this batch.

- [.github/workflows/verification.yml](.github/workflows/verification.yml)
- [SPRINT_2_SECURE_SCREENING_TEST_REPORT.md](SPRINT_2_SECURE_SCREENING_TEST_REPORT.md)
- [backend/.env.example](backend/.env.example)
- [backend/applicant_filters.py](backend/applicant_filters.py)
- [backend/applications.py](backend/applications.py)
- [backend/cv_file_security.py](backend/cv_file_security.py)
- [backend/cv_match_evidence.py](backend/cv_match_evidence.py)
- [backend/cv_match_ranking.py](backend/cv_match_ranking.py)
- [backend/cv_match_scores.py](backend/cv_match_scores.py)
- [backend/cv_match_scoring.py](backend/cv_match_scoring.py)
- [backend/cv_pdf_worker.py](backend/cv_pdf_worker.py)
- [backend/cv_profiles.py](backend/cv_profiles.py)
- [backend/cv_uploads.py](backend/cv_uploads.py)
- [backend/interview_playwright_server.py](backend/interview_playwright_server.py)
- [backend/interview_test_support.py](backend/interview_test_support.py)
- [backend/main.py](backend/main.py)
- [backend/manual_screening.py](backend/manual_screening.py)
- [backend/requirements.txt](backend/requirements.txt)
- [backend/screening_consent.py](backend/screening_consent.py)
- [backend/screening_test_support.py](backend/screening_test_support.py)
- [backend/staff.py](backend/staff.py)
- [backend/test_applicant_filters.py](backend/test_applicant_filters.py)
- [backend/test_application_vacancy_guard.py](backend/test_application_vacancy_guard.py)
- [backend/test_application_withdrawals.py](backend/test_application_withdrawals.py)
- [backend/test_applications.py](backend/test_applications.py)
- [backend/test_criteria_approvals.py](backend/test_criteria_approvals.py)
- [backend/test_cv_file_security.py](backend/test_cv_file_security.py)
- [backend/test_cv_match_evidence.py](backend/test_cv_match_evidence.py)
- [backend/test_cv_match_ranking.py](backend/test_cv_match_ranking.py)
- [backend/test_cv_match_scores.py](backend/test_cv_match_scores.py)
- [backend/test_cv_profiles.py](backend/test_cv_profiles.py)
- [backend/test_cv_uploads.py](backend/test_cv_uploads.py)
- [backend/test_recruiter_applicants.py](backend/test_recruiter_applicants.py)
- [backend/test_secure_screening_postgres.py](backend/test_secure_screening_postgres.py)
- [backend/vacancy_criteria.py](backend/vacancy_criteria.py)
- [frontend/e2e/interview-fixtures.ts](frontend/e2e/interview-fixtures.ts)
- [frontend/e2e/secure-screening.spec.ts](frontend/e2e/secure-screening.spec.ts)
- [frontend/playwright.config.ts](frontend/playwright.config.ts)
- [frontend/src/components/ApplicantMatchScore.tsx](frontend/src/components/ApplicantMatchScore.tsx)
- [frontend/src/components/ApplicationForm.tsx](frontend/src/components/ApplicationForm.tsx)
- [frontend/src/components/CVMatchEvidence.tsx](frontend/src/components/CVMatchEvidence.tsx)
- [frontend/src/components/CvMatchScore.tsx](frontend/src/components/CvMatchScore.tsx)
- [frontend/src/components/CvUploadPreview.tsx](frontend/src/components/CvUploadPreview.tsx)
- [frontend/src/components/ManualScreening.tsx](frontend/src/components/ManualScreening.tsx)
- [frontend/src/components/RecruiterApplicants.tsx](frontend/src/components/RecruiterApplicants.tsx)
- [frontend/src/components/VacancyCriteriaDraft.tsx](frontend/src/components/VacancyCriteriaDraft.tsx)
- [frontend/src/components/VacancyCriteriaEditor.tsx](frontend/src/components/VacancyCriteriaEditor.tsx)
- [frontend/src/components/aiTransparencyContent.ts](frontend/src/components/aiTransparencyContent.ts)
- [frontend/src/components/candidate-pages.css](frontend/src/components/candidate-pages.css)
- [frontend/src/components/staff-portal.css](frontend/src/components/staff-portal.css)
- [supabase/migrations/023_secure_application_screening.sql](supabase/migrations/023_secure_application_screening.sql)
- [supabase/migrations/024_weighted_and_manual_screening.sql](supabase/migrations/024_weighted_and_manual_screening.sql)
