# Sprint 2 interview evaluation handoff

SCRUM-229 and SCRUM-230 add interviewer access to released materials and draft scoring. The changes build on Phase 1 commit `989c53b9bda8182a39e4a7c4097646ee16b4e8f0` and the pinned release and consent contracts in the [Phase 1 handoff](SPRINT_2_INTERVIEW_PREPARATION_HANDOFF.md).

Sections 3–5 of *HireWiseAI Sprint 2 Batch 3 — revised technical plan* align with the Phase 1 handoff, the pinned release, and the typed evaluation fixtures for SCRUM-229 and SCRUM-230. The plan specifies the saved evaluation fields for PUT. The client uses the workspace envelope, with the saved draft under `evaluation`. [SCRUM-229](https://nirushansivaraja.atlassian.net/browse/SCRUM-229), [SCRUM-230](https://nirushansivaraja.atlassian.net/browse/SCRUM-230)

## Changed files

| Area | Files |
|---|---|
| Migration | [027_interview_evaluation_drafts.sql](supabase/migrations/027_interview_evaluation_drafts.sql) |
| Backend | [interview_evaluation.py](backend/interview_evaluation.py), [interview_evaluation_models.py](backend/interview_evaluation_models.py), [main.py](backend/main.py) |
| Interviewer UI | [InterviewDetails.tsx](frontend/src/components/InterviewDetails.tsx), [InterviewEvaluation.tsx](frontend/src/components/InterviewEvaluation.tsx), [interviewEvaluationContract.ts](frontend/src/components/interviewEvaluationContract.ts), [interviewPreparationApi.ts](frontend/src/components/interviewPreparationApi.ts) |
| Tests and fixtures | [test_interview_evaluation_postgres.py](backend/test_interview_evaluation_postgres.py), [test_interview_preparation_postgres.py](backend/test_interview_preparation_postgres.py), [interview_playwright_server.py](backend/interview_playwright_server.py), [interview-fixtures.ts](frontend/e2e/interview-fixtures.ts), [interview-evaluation.spec.ts](frontend/e2e/interview-evaluation.spec.ts) |

## Migration 027

- `hirewise.interview_assignment_versions` gives existing bookings a revision-1 assignment. Its trigger records a new assignment revision when the interviewer changes. Rescheduling with the same interviewer retains the assignment revision.
- `hirewise.interview_evaluation_drafts` binds one draft identity to an interview assignment and a frozen preparation revision. `interview_evaluation_revisions` and `interview_evaluation_entries` retain each complete saved version. A saved entry has a criterion ID, nullable score, and supporting notes. Numeric scores require nonblank notes.
- The new tables use RLS, revoked client grants, and immutable history triggers. The freeze reference uses a composite key on the existing 026 freeze table. Migrations 025 and 026 retain their original files.
- The first successful save locks the booking, verifies its current release, and inserts the 026 freeze and evaluation records in a single transaction. Concurrent saves serialize on the booking. A release replacement can win before the first draft starts, requiring the stale scorer to reload. Once a draft commits, the existing freeze guard blocks replacement.

## Interviewer API

`GET /api/staff/interviewer/interviews/{interview_id}/evaluation` and `PUT` on the same path use bearer authentication and private, no-store responses. The backend checks the active staff role and current assignment in the transaction. Requests outside that scope return HTTP 404.

- `ready` exposes the exact released materials, rubric, and currently permitted released follow-ups. The approved rubric anchors support scores 0–5. Scheduled bookings can show the materials. Invited bookings can save draft scores.
- `not_prepared` returns null materials and the schedule shows “Materials pending”. A cancelled booking or an application outside the shortlisted stage is `unavailable` and returns null materials, follow-ups, and evaluation.
- The response identifies the interview, assignment, and preparation revisions. The current assignment's `evaluation` is null until the first save. A later assignment receives its own draft even when the same interviewer is assigned again.
- PUT requires `expected_interview_version`, `expected_assignment_revision`, `expected_preparation_revision`, `expected_evaluation_revision`, and `materials_version_id`. Evaluation revision 0 creates the draft. Every save requires exactly one entry per released criterion. Scores are strict integers 0–5 or null. Notes are limited to 2,000 characters. Every numeric score, including 0, requires nonblank notes. An unanswered entry may have notes. The successful response returns the workspace with the saved draft's ID, revision, state, pinned material and rubric IDs, and entries under `evaluation`.
- Stale versions and unavailable save transitions return HTTP 409. Invalid entries return HTTP 422. Missing notes include a criterion-specific issue. After a stale save the UI rechecks the workspace and preserves edited entries only for the same assignment and released materials. Other criteria refresh from the saved version. Loss of access clears the editor and removes the old booking from the visible schedule.
- The workspace contract retains the submission fields for SCRUM-231. These routes return `state: "draft"`, null submission metadata, and `can_submit: false`.

## SCRUM-231 handoff

- Use the same application, booking, and active interviewer lock order. Recheck the current assignment, interview version, frozen preparation, and exact saved evaluation revision in the submission transaction. Use the saved entries from that version, including integer zero, and treat null as unanswered.
- The saved draft's `(interview_id, preparation_revision)` identifies the immutable 026 release. Read the rubric and material versions through that release. Reapply the existing consent gate for the pinned follow-ups. The interviewer response intentionally omits a suppressed follow-up version ID, while the frozen release retains its reference for history.
- The draft revision tables are append-only. Submission should reference the exact saved version and record its own metadata. SCRUM-231 owns the assessment-held confirmation and the final submission decision.

The Phase 1 [CV extraction issue](SPRINT_2_INTERVIEW_PREPARATION_HANDOFF.md#pre-existing-cv-extraction-issue) and [capacity limit](SPRINT_2_INTERVIEW_PREPARATION_HANDOFF.md#unresolved-capacity-limit) remain separate.

## Verification on 2026-12-29

The isolated runners verified loopback PostgreSQL 17.12 and ClamAV 1.5.5 before testing. They cleared shared credentials, denied the backend environment file and non-loopback connections, and kept the existing memory safeguard enabled. Test migrations ran only in disposable databases. The regression runs used synthetic data and made zero live Ollama inference requests. [Backend isolation](test-results/interview-preparation/plan-verification/backend-isolation.json), [browser isolation](test-results/interview-preparation/phase2-verification/playwright-isolation.json)

The fresh plan verification reran the complete backend suite, Bandit, and the secret scan of the proposed files. The frontend and dependency audit results are from the initial Phase 2 verification. The application, migration, frontend tests, and dependency manifests retained the versions used for those runs.

| Check | Result |
|---|---|
| Complete backend suite | 351 passed, including 55 PostgreSQL tests and the live ClamAV test on `127.0.0.1:3310`. Zero failures, errors, or skips. [Test log](test-results/interview-preparation/plan-verification/backend-unittest.log), [summary](test-results/interview-preparation/plan-verification/backend-summary.json) |
| Database and API cases | Passed the populated 024→025→026→027 upgrade, RLS and direct grants, scoped access, reassignment and return, cancellation, active-role checks, consent withdrawal, score and entry validation, stale writes, rollback, and concurrent first saves and release replacement. Acceptance coverage explicitly checks an invited booking before release, access attempts by recruiters and the candidate, preservation of the winning revision after a stale write, and mandatory notes for each score from 0 through 5. |
| Frontend lint, TypeScript, and production build | Passed. The production bundle included the evaluation form. [Build log](test-results/interview-preparation/phase2-verification/build.log) |
| Complete configured Chromium suite | Four passed, with zero failures or skips. The evaluation scenario verified keyboard use, zero and unanswered after reload, stale edits, and access loss. [Playwright report and screenshots](test-results/interview-preparation/phase2-verification/playwright/html/index.html), [JUnit results](test-results/interview-preparation/phase2-verification/playwright/junit.xml) |
| Bandit | Zero findings at the configured threshold. [Configured result](test-results/interview-preparation/plan-verification/bandit.json), [full findings](test-results/interview-preparation/plan-verification/bandit-all.json) |
| Dependency audits | Zero advisories for 26 Python dependencies and 251 npm dependencies. [Python](test-results/interview-preparation/phase2-verification/python-audit.json), [npm](test-results/interview-preparation/phase2-verification/npm-audit.json) |
| Secret scans | Gitleaks found zero findings across 112 history commits and in the proposed Phase 2 paths. [History scan](test-results/interview-preparation/phase2-verification/secrets-history.json), [proposed paths scan](test-results/interview-preparation/plan-verification/secrets-proposed.json) |

The first combined browser run exposed shared fixture state in the synthetic email outbox, and the memory guard stopped the runner at 367 MiB available and 97% utilization. The final run reset synthetic fixtures between scenarios and used the production Vite preview. It completed without a memory stop. [Initial browser log](test-results/interview-preparation/phase2-verification/playwright-initial.log), [initial memory trace](test-results/interview-preparation/phase2-verification/playwright-initial-memory.jsonl)

The final verification emitted Starlette's TestClient deprecation warning, Vite's chunk-size warning for the 758.30 kB main bundle, an npm upgrade notice, and Git's Windows line-ending notices. The full Bandit report recorded 12 low-severity findings and eight medium-severity, low-confidence findings in unchanged files. These were below the project's configured failure threshold.

The branch remains at the approved Phase 1 commit with the Phase 2 changes unstaged. [Final Git status](test-results/interview-preparation/plan-verification/final-status.txt)
