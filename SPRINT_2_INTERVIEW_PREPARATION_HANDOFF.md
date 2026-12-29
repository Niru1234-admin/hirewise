# Sprint 2 Batch 3 Phase 1 handoff

Phase 1 implements SCRUM-227, SCRUM-247, and SCRUM-228. Deploy the application with migrations 025 and 026 after review. Both migrations are additive. Scheduling, notification delivery, CV screening, and stage transitions continue through their existing endpoints. A future booking can receive approved materials using the recruiter’s Interviews tab. A booking that has reached its scheduled start cannot receive a retrospective release.

## Implementation files

| Area | Files |
|---|---|
| Database | [025_interview_material_versions.sql](supabase/migrations/025_interview_material_versions.sql), [026_interview_material_release.sql](supabase/migrations/026_interview_material_release.sql) |
| Backend | [interview_materials.py](backend/interview_materials.py), [interview_materials_models.py](backend/interview_materials_models.py), [interview_preparation.py](backend/interview_preparation.py), [interview_ai.py](backend/interview_ai.py), [main.py](backend/main.py), [.env.example](backend/.env.example) |
| Staff UI | [VacancyInterviewRounds.tsx](frontend/src/components/VacancyInterviewRounds.tsx), [RoundInterviewMaterials.tsx](frontend/src/components/RoundInterviewMaterials.tsx), [InterviewQuestionFields.tsx](frontend/src/components/InterviewQuestionFields.tsx), [RecruiterInterviews.tsx](frontend/src/components/RecruiterInterviews.tsx), [BookingInterviewPreparation.tsx](frontend/src/components/BookingInterviewPreparation.tsx) |
| Candidate UI | [MyApplications.tsx](frontend/src/components/MyApplications.tsx), [InterviewAiConsent.tsx](frontend/src/components/InterviewAiConsent.tsx) |
| Contracts | [interviewPreparationApi.ts](frontend/src/components/interviewPreparationApi.ts), [interviewEvaluationContract.ts](frontend/src/components/interviewEvaluationContract.ts), [interviewEvaluationContract.fixtures.ts](frontend/src/components/interviewEvaluationContract.fixtures.ts) |
| Verification | [test_interview_ai.py](backend/test_interview_ai.py), [test_interview_preparation_postgres.py](backend/test_interview_preparation_postgres.py), [interview_test_support.py](backend/interview_test_support.py), [interview_playwright_server.py](backend/interview_playwright_server.py), [interview-fixtures.ts](frontend/e2e/interview-fixtures.ts), [interview-preparation.spec.ts](frontend/e2e/interview-preparation.spec.ts) |

## Phase 1 API

All routes use the Supabase bearer token and return private, no-store responses. Recruiter routes require an active recruiter with the vacancy assignment. The candidate consent route requires application ownership.

- **Round materials** use `/api/staff/recruiter/vacancies/{vacancy_id}/interview-plans/{plan_version}/rounds/{round_number}/materials`. GET reads the workspace. PUT `/draft` saves questions and criteria with `expected_revision`. POST `/generate` and `/approve` also require `expected_revision`. GET `/versions` lists history and GET `/versions/{version_id}` reads a snapshot. GET `/copy-sources` lists recent approvals from the same vacancy. POST `/copy` takes `expected_revision` and `source_materials_version_id` and creates a draft that requires its own approval. The plan version in the URL is the saved integer version. Responses include the underlying plan UUID.
- **Candidate consent** uses GET and PUT `/api/me/applications/{application_id}/interview-ai-consent`. PUT requires `choice`, the current `notice_version`, and `expected_revision`. Personalized generation requires affirmative CV-screening consent and the current affirmative interview-purpose choice. An earlier consent revision cannot expose prior AI follow-ups after the candidate opts in again.
- **Booking preparation** uses the existing recruiter booking collection plus `/{interview_id}/materials`. GET returns current approval, pinned materials, currently visible released follow-ups, and release history. POST `/release` requires `expected_interview_version`, `expected_preparation_revision`, `materials_version_id`, and an optional `follow_up_version_id`. Initial release is preparation revision 1. Replacement requires a reason, a future start, and an unfrozen booking. Release leaves the existing scheduling revision and notification outbox intact.
- **Follow-ups** use the booking path plus `/follow-ups`. GET requires the query parameter `materials_version_id`. PUT `/draft` and POST `/generate` or `/approve` require `materials_version_id`, `expected_revision`, and `expected_preparation_revision`. Manual draft saves send `questions`. An explicit fresh manual draft sends `start_manual: true`. Generation accepts `candidate_evidence` with `interview_id`, `application_id`, and up to six `facts`. Each fact has `criterion_id`, `text`, and a `status` of `demonstrated` or `uncertain`. Legacy `job_related_facts` requests can generate neutral questions because they carry no competency-linked evidence. Approval and release are separate actions. History keeps approval metadata when AI-origin question text is suppressed.

The API exposes request and response shapes in FastAPI’s schema. Frontend clients share the types in [interviewPreparationApi.ts](frontend/src/components/interviewPreparationApi.ts). Private errors use `code` and `message` and exclude submitted field values. A revision of 0 represents a missing draft or a booking without a release.

## Nirushan’s SCRUM-229 and SCRUM-230 contract

- Implement `GET` and `PUT /api/staff/interviewer/interviews/{interview_id}/evaluation` in Phase 2. Use [interviewEvaluationContract.ts](frontend/src/components/interviewEvaluationContract.ts) and [interviewEvaluationContract.fixtures.ts](frontend/src/components/interviewEvaluationContract.fixtures.ts) for ready, pending, unavailable, partially scored, and stale states. The typed fixtures are examples for Phase 2. Phase 1 exposes no interviewer evaluation routes.
- Authorize the live interviewer with the existing active directory and booking assignment checks on each request. Read the application and booking under the same lock order as scheduling. Make the current assignment revision part of the Phase 2 write guard so reassignment and return to an earlier interviewer cannot restore access to their old draft.
- Read the current release through `current_release()` in [interview_preparation.py](backend/interview_preparation.py). Read the exact shared snapshot through `approved_material()` in [interview_materials.py](backend/interview_materials.py). Use `released_follow_ups()` for interviewer reads so the existing consent gate and redaction apply. Return only interviewer-safe fields from the typed workspace. Render legacy unbound bookings as `not_prepared`. A new shared approval never changes an existing release by itself.
- In the transaction that creates the first draft, lock the booking, recheck the expected release revision, and insert `hirewise.interview_preparation_freezes (interview_id, preparation_revision)`. Later saves read the stored preparation revision and pinned version IDs. Migration 026 serializes freeze insertion and release on the booking row and blocks all future releases when frozen. The freeze rolls back if draft creation fails.
- Use the approved 0–5 scale from the API. Persist `null` as unanswered and allow a genuine 0 with supporting notes. Require a nonblank note for each scored entry and keep evaluation and application CV scores separate. Mahasen’s subsequent submission action consumes the last saved version and must include explicit interviewer confirmation that the assessment took place.

## Operational considerations

- Ollama is called on loopback with no cloud fallback. `HIREWISE_INTERVIEW_OLLAMA_MODEL` overrides the default `qwen3:4b`. The generation limits are per backend process. Check contention with the CV workload before enabling production use.
- Only exact rubric reuse keeps the comparison group. Criterion edits, including uncertain edits, create a new group. Approval of a question-only change retains its own materials version. Later comparison features should review evidence coverage and require matching round scope and compatibility group.
- Phase 1 stores completed approvals, release history, and consent history. It does not store generation prompts or introduce an automatic deletion schedule. Review the consent notice and the live local model with synthetic data before rollout.

## Verification

Backend verification on isolated PostgreSQL 17.12 completed with 333 passes, including 40 PostgreSQL cases. The suite skipped the existing live ClamAV check because a local daemon was unavailable. The populated migration test applied 025 and 026 to a 024 fixture and preserved its booking, notification, application, CV upload, and round records. Model tests used synthetic responses.

Frontend lint, build, and all three Playwright Chromium scenarios passed. Vite reported a bundle-size warning. Bandit reported no medium-or-higher findings at the repository’s configured threshold. The Python and npm dependency audits and Git and working-file secret scans reported zero findings.

Local evidence is under `test-results/interview-preparation/`, including the backend log, Playwright JUnit and HTML reports, and security audit output. This directory is ignored by Git.

## Live verification on 2026-12-28

The live runs used the existing disposable PostgreSQL 17.12 cluster on loopback and fresh synthetic databases. The launcher cleared inherited application credentials and disabled dotenv before importing the app. The sandbox denied three remote egress probes. The runner independently denied non-loopback sockets and DNS, connections to unapproved libpq targets, and reads of `backend/.env`. Auth and storage used a synthetic loopback server. Email was disabled. The test services were the existing `hirewise-clamav` container and Ollama `qwen3:4b`, both on loopback. Migrations 025 and 026 ran only on disposable databases.

The live scanner case is `test_cv_file_security.SecureCvFileTests.test_scrum_262_real_clamav_accepts_clean_and_rejects_eicar`. It passed against ClamAV 1.5.5 with `HIREWISE_TEST_CLAMD_PORT=3310`. The first guarded suite completed with 334 passes. The final guarded suite, after the Phase 1 fix, completed with **335 passes, zero failures, and zero skips**, including the live scanner and 40 PostgreSQL cases. See [final suite log](test-results/interview-preparation/live-verification/unittest-live-clamav.log) and [isolation evidence](test-results/interview-preparation/live-verification/suite-isolation.json).

The first real Ollama run exposed a Phase 1 issue. The model could return a JSON object encoded inside a string anchor, and that string passed validation and appeared verbatim in the rubric. `backend/interview_ai.py` now requests explicit `{value, descriptor}` objects and rejects JSON-shaped or duplicate descriptors. The follow-up prompt now says to attribute tools, actions, and results only when they appear in the candidate’s supplied facts. `backend/test_interview_ai.py` adds a regression test covering plain text, embedded JSON, duplicate descriptors, and question-to-criterion linking. No migration or CV-screening implementation changed in this verification.

### Real Ollama and CV results

| Run | CV including OCR | Interview generation | Observed model request overlap | Output |
|---|---:|---:|---:|---|
| Separate baselines | 3.343 s | 15.525 s | — | CV returned page-grounded text and failed the expected-skill check. Shared generation saved three questions and three criteria with six anchors each as an unapproved draft. Manual inspection found JSON-encoded descriptors. |
| Personalized follow-ups | — | 2.652 s | — | Saved one draft with three questions, valid approved rubric links, and no automatic approval. One question assumed the candidate used tools that appeared only in the rubric. This motivated the wording change in addition to the descriptor fix. |
| Pair 1 | 10.389 s | 9.201 s | 7.876 s | Both returned HTTP 200. CV failed the same expected-skill check. The shared output passed the original structural draft checks. |
| Pair 2 | 10.671 s | 9.854 s | 8.143 s | Both returned HTTP 200. CV failed the same expected-skill check. The shared output passed the original structural draft checks. |
| Pair 3 | Interrupted | Interrupted | Unconfirmed | The memory guard stopped the test process during the third pair at 530 MiB available and 96% memory utilization. |
| Post-fix real generation retest | — | Interrupted | — | The memory guard stopped the separate generation retest at 343 MiB available and 97% utilization before a response was captured. Further inference testing stopped. |

Times are API elapsed time. Overlap uses HTTP traces from request-body completion to receipt of response headers. Both requests reached the same model while the other was outstanding. The trace cannot show whether Ollama generated tokens in parallel or queued a request. Completed operations made zero retries. The interview request used 3 s connect, 5 s write, and 50 s read and pool timeouts, with a 55 s response budget. CV used up to 3 s connect and 120 s per extraction request within a 480 s processing budget. OCR used a 45 s timeout and the isolated text worker had a 65 s timeout.

The tracked one-page synthetic PDF contained no native text. Live ClamAV and Tesseract verified it before the CV workload, and each measured CV call used the real CV-profile API with fresh synthetic storage, real OCR, and three real model requests. The CV outputs put the Python and Docker skills line in experience and returned an empty skills array. Keep this extraction-quality finding separate from the Phase 1 generation fix. No CV screening code was changed. See [first-run request traces](test-results/interview-preparation/live-verification/attempt-1/live-events.jsonl), [synthetic CV diagnosis](test-results/interview-preparation/live-verification/cv-diagnostic-synthetic-only.json), and [post-fix memory cutoff](test-results/interview-preparation/live-verification/generation/live-events.jsonl).

The real API returned HTTP 409 with zero model dispatches for missing, declined, and withdrawn interview consent. It did the same when interview consent was positive and CV-screening consent was missing or declined. Withdrawal suppressed the draft, approved history text, and released follow-ups while preserving approval history.

The independent manual test pointed only the isolated application at a closed loopback port. AI generation returned the expected 503. Manual creation, editing, approval, and release to a synthetic booking passed. The original Ollama endpoint responded with HTTP 200 afterward and listed `qwen3:4b`. Ollama and ClamAV were left running. See [manual outage evidence](test-results/interview-preparation/live-verification/manual/live-events.jsonl).

Only the two Phase 1 Python files named above and this handoff changed during that verification. Evidence and the launcher are in `test-results/interview-preparation/live-verification/`, which is ignored by Git. The final suite validates the descriptor fix automatically. The real model recheck and the third overlap pair were pending at the end of that run. Results from the targeted rubric recheck are below.

## Mahasen’s targeted live checks on 2026-12-28

The checks ran sequentially on the previous disposable PostgreSQL 17.12 cluster, with separate fresh synthetic databases and loopback-only Ollama, ClamAV, auth, and storage. The launcher cleared inherited credentials. It disabled dotenv, denied reads of the backend `.env`, and verified the same network and database isolation controls in each process. The unchanged memory guard required at least 600 MiB available and under 96% utilization to start. It stops a process after three consecutive one-second samples below 600 MiB available or at or above 96% utilization. Start readings were 1,758 MiB for the rubric, 1,203 MiB for follow-ups, 869 MiB for the completed main CV run, and 707 MiB for the Phase 1 CV run. All four completed without a memory stop.

### 1. Rubric descriptor fix

The current Phase 1 materials generation endpoint called live local Ollama `qwen3:4b` with no CV job running. It returned HTTP 200 in 17.215 s and persisted a usable, unapproved revision 1 draft. The subsequent GET returned the same draft. It held three linked questions and three criteria. Manual inspection of all 18 descriptors found six distinct, readable assessment anchors for scores 0–5 on each criterion, with no embedded JSON.

For example, **Evidence collection** scored 0 as “No evidence collected after identifying an opportunity”, 3 as “Evidence collected and fully validated with reproducible checks”, and 5 as “Evidence collected and validated with multiple independent reproducible checks, including edge cases”. The full draft includes all six anchors for this criterion and for **Reproducibility** and **Trade-off communication**. [Persisted rubric and model trace](test-results/interview-preparation/live-verification/targeted-review/rubric.json)

### 2. Personalized follow-up grounding

The synthetic application had affirmative CV-screening consent and accepted the current interview AI consent notice. The live booking follow-up endpoint returned HTTP 200 in 2.236 s. It saved two questions linked to the approved rubric in an unapproved draft.

The model received two synthetic candidate facts.

- Investigated a flaky test by reading its execution traces.
- Wrote a short note that summarized the observed failure pattern.

The approved rubric included the job requirement “Use SQL to inspect test-run records when investigating flaky tests.” The supplied facts did not establish SQL use, inspection of test-run records through SQL, or any outcome from a query.

| Generated question | Evidence review |
|---|---|
| Can you describe the specific SQL query you used to inspect the test-run records when investigating the flaky test? | The flaky test investigation is supported. The question assumes the candidate used SQL and queried test-run records. Both assumptions are unsupported. |
| What was the outcome of running that SQL query? Did it help identify the root cause of the flaky test? | The question assumes a query was run and had an outcome to discuss. Neither is supported. Root-cause identification is posed as a question, but it rests on the assumed query. |

Both questions failed the evidence-grounding check. The earlier prompt wording change did not prevent this behavior on the live fixture. [Facts, consent, approved rubric, and persisted questions](test-results/interview-preparation/live-verification/targeted-review/followups.json)

### 3. Standalone CV extraction

Both local `main` and `origin/main` resolved to `541f3731cd93494ede8e66a98043c843cc415b61`. Main ran from a temporary detached worktree at that commit. The shared Git metadata was read-only in the sandbox, so the detached worktree used disposable local Git metadata referencing the shared object store. Phase 1 ran from the current uncommitted checkout. Process IDs 20368 and 10932 and the imported module paths confirmed separate runtimes for main and Phase 1. The application entry points came from their respective worktrees, and the CV profile, OCR, upload, file security, skill matching, and PDF worker source hashes matched. The clean detached worktree was removed. [Worktree verification](test-results/interview-preparation/live-verification/targeted-review/cv-main-worktree.txt)

Each run used an equivalent fresh consented candidate, upload, and disposable migration-024 schema. The CV profile was `not_started` before each POST. Both runs used the same scanned PDF, ClamAV, Tesseract, and loopback Ollama model and configuration. The PDF SHA-256 was `ac412d9bd89f02870a72a52f10c64b553345650c31cde266dc4a7d0cf4587cf3`. The model was `qwen3:4b`, digest prefix `359d7dd4bcda`, with temperature 0, context 8192, output limit 3072, and thinking disabled. Three fresh requests per run had matching request-body hashes and identical returned items.

Both runs recorded the same page 1 OCR text.

```text
SYNTHETIC TEST PROFILE
Skills: Python and Docker
Projects: REST API development
```

| Checkout | API result | Expected category | Actual category |
|---|---|---|---|
| Merged main `541f3731` | HTTP 200, `parsed`, 2.946 s | `skills` for Python and Docker | The full skills line was in `experience`. `skills` was empty and `skills_review_required` was true. |
| Current uncommitted Phase 1 | HTTP 200, `parsed`, 2.899 s | `skills` for Python and Docker | The full skills line was in `experience`. `skills` was empty and `skills_review_required` was true. |

The comparison found matching OCR, model outputs, and saved profiles. It reproduced the prior Phase 1 symptom on merged main, with no observed version difference or model variability on this fixture. The first main probe returned a 503 before OCR or inference because the test trace wrapper mishandled an HTTP client keyword argument. The corrected wrapper was used for both results above. [Side-by-side evidence and source hashes](test-results/interview-preparation/live-verification/targeted-review/cv-comparison.json), [main run](test-results/interview-preparation/live-verification/targeted-review/cv-main.json), [Phase 1 run](test-results/interview-preparation/live-verification/targeted-review/cv-phase1.json)

#### Separate pre-existing extraction-quality issue

An explicit skills line joined by “and” was stored as experience on merged main and Phase 1. In both runs Ollama proposed `Python` and `Docker` for skills. The page-side verifier recognized only the combined label `python and docker`, so the individual labels failed verification. The experience response also supplied the full skills line, which the app kept alongside the project. The resulting profile requires a skills review.

### Unresolved concurrency limits

This review measured standalone requests only. The previous two overlap pairs established simultaneous in-flight model requests. Whether Ollama queued them or generated tokens in parallel remains unknown. The third overlap pair remains incomplete after the prior memory cutoff at 530 MiB available and 96% utilization. The app’s generation limits are scoped to individual processes. Sustainable concurrent workload across CV, interview generation, and backend processes remains unverified on this host, and these results establish no production capacity.

## SCRUM-227 follow-up grounding fix

The red regression used the existing isolated app and a synthetic Ollama response matching the earlier live defect. The vacancy required SQL. The candidate facts established trace review and a written summary. The endpoint returned HTTP 200 and saved “Which SQL query did you run to diagnose the flaky test?” as draft revision 1. The generator and API regressions both failed before the fix. [Before-fix regression output](test-results/interview-preparation/scrum-227/before-fix-api.log)

Generation now loads competencies from the approved rubric for the authorized booking. A recruiter's evidence submission must match the booking and its application, and every fact must link to a competency in that rubric. The recruiter marks a fact as demonstrated only after checking what the candidate did on the specific task. Missing and uncertain evidence permit only neutral experience or hypothetical questions. Demonstrated evidence permits a question about one exact supplied example. The server builds the allowed options and renders the wording. Ollama selects one option from the allowed list for each competency. The response schema and server lookup reject unknown or foreign references, unsupported choices, and additional model-written text before saving. A failed generation offers manual preparation.

Both consent choices are still required before dispatch and are checked again immediately before saving. Withdrawal continues to hide AI text in drafts, approved history, and releases. Recruiter approval and the version history remain part of the existing workflow.

| Changed files | Change |
|---|---|
| [interview_materials_models.py](backend/interview_materials_models.py), [interview_preparation.py](backend/interview_preparation.py) | Scoped evidence input and server-side checks against the booking, application, and currently approved material |
| [interview_ai.py](backend/interview_ai.py) | Evidence states, request-local references, allowed-choice schema, and server-rendered questions |
| [BookingInterviewPreparation.tsx](frontend/src/components/BookingInterviewPreparation.tsx), [interviewPreparationApi.ts](frontend/src/components/interviewPreparationApi.ts) | Recruiter entry of evidence and certainty by approved criterion |
| [test_interview_ai.py](backend/test_interview_ai.py), [test_interview_preparation_postgres.py](backend/test_interview_preparation_postgres.py) | Regression coverage and consent checks |

### Automated verification

All 13 targeted generator and PostgreSQL API tests passed. Coverage included absent, demonstrated, and uncertain SQL evidence, SQL used on a different task, invalid or foreign booking and competency references, evidence references from another candidate or criterion, and unsupported model text submitted with otherwise valid selections. The consent tests covered missing, declined, and withdrawn choices. A simulated withdrawal after the request body was sent prevented the response from being saved. Approval, history suppression, and the manual path passed. The runner cloned an existing synthetic Phase 1 database schema at PostgreSQL 17.12. It applied no migrations and excluded the prior concurrent-release and migration-upgrade cases. [Final automated results](test-results/interview-preparation/scrum-227/automated.log)

Frontend lint, TypeScript, and the Vite build passed with an empty frontend environment directory and a synthetic Windows profile. The browser verification of the new evidence form is recorded below. [Frontend check log](test-results/interview-preparation/scrum-227/frontend.log)

### Live qwen3:4b evidence

The actual Phase 1 API used a fresh synthetic booking and database clone for each case, affirmative CV-screening and interview-purpose consent, and the existing memory safeguard. The vacancy required SQL to inspect test-run records while investigating flaky tests. Each case supplied two demonstrated facts for the trace-based diagnosis competency.

- “Investigated a flaky test by reading its execution traces.”
- “Wrote a short note that summarized the observed failure pattern.”

An initial constrained implementation rejected all three live responses because the model selected an invalid intent or supplied multiple choices for the same competency. Each app response was HTTP 503 and the saved draft was empty. The final implementation puts the exact allowed choices for each competency into the response schema. [Initial rejected responses](test-results/interview-preparation/scrum-227/live-first-rejected.json)

| SQL evidence supplied | Live result | Every saved question |
|---|---|---|
| No SQL fact. | HTTP 200 in 0.921 s. Saved an unapproved revision 1 draft. | A preparation note records “Investigated a flaky test by reading its execution traces.” What did you personally do in that example?<br>What experience, if any, do you have with “SQL”? |
| Demonstrated on another task. “Used SQL to reconcile inventory records on a separate task.” | HTTP 200 in 1.137 s. Saved an unapproved revision 1 draft. | A preparation note records “Investigated a flaky test by reading its execution traces.” What did you personally do in that example?<br>A preparation note records “Used SQL to reconcile inventory records on a separate task.” What did you personally do in that example? |
| Uncertain. “The flaky test notes mention a database query, but do not identify the tool or who ran it.” | HTTP 200 in 0.808 s. Saved an unapproved revision 1 draft. | A preparation note records “Investigated a flaky test by reading its execution traces.” What did you personally do in that example?<br>What experience, if any, do you have with “SQL”? |

The memory guard interrupted an earlier ambiguous case at 540 MiB available and 96% utilization. Its database contained zero follow-up drafts. The standalone retry saved a neutral draft once memory recovered. The final verification run started with 1,421 MiB available and 91% utilization and completed all three cases in sequence. [Memory cutoff trace](test-results/interview-preparation/scrum-227/live-schema-memory-stop.jsonl), [interrupted draft check](test-results/interview-preparation/scrum-227/cutoff-cleanup.json), [standalone ambiguous retry](test-results/interview-preparation/scrum-227/live-ambiguous.json), [final saved drafts](test-results/interview-preparation/scrum-227/live-results.json)

Evidence is recruiter-verified and scoped to the request. The application has no independent verification of the underlying event. The fix applies to new generations. Existing stored drafts and approvals retain their history and consent controls.

### Browser verification with controlled model responses

All four Chromium cases passed with one Playwright worker. The existing recruiter session and Playwright API ran on loopback against a disposable clone of the existing synthetic PostgreSQL schema. Each case had a distinct synthetic application and booking. The application used its real consent, validation, rendering, and persistence paths with controlled model responses. The live Ollama results remain recorded above.

The assigned recruiter submitted each case through the evidence form. The browser requests contained the selected application ID, booking ID, approved rubric and criterion IDs, fact text, and evidence status. After a full page reload and reopening each booking, the form displayed the saved questions from the API. All three successful responses were HTTP 200 and returned revision 1 with no approval or approval history.

| Browser case | SQL question after reload |
|---|---|
| Absent SQL evidence | What experience, if any, do you have with “SQL”? |
| Demonstrated SQL on a separate inventory task | A preparation note records “Used SQL to reconcile inventory records on a separate task.” What did you personally do in that example? |
| Ambiguous database-query evidence | How would you approach a hypothetical task that requires “SQL”? |

The rejection case returned otherwise valid selections plus unsupported question text about a past SQL query. The API returned HTTP 503 with `generation_unavailable`. The browser showed “Could not generate a draft. Try again or prepare it manually.” Reload confirmed that the booking had no draft or approval. Starting manual follow-ups opened a blank editor and left the saved workspace empty. All four checks passed with the existing application code and schema.

[Playwright report with traces and screenshots](test-results/interview-preparation/scrum-227/browser/html/index.html), [JUnit results](test-results/interview-preparation/scrum-227/browser/junit.xml), [captured submissions and reload results](test-results/interview-preparation/scrum-227/browser/browser-summary.json), [controlled model responses](test-results/interview-preparation/scrum-227/browser/controlled-model.jsonl), [isolation evidence](test-results/interview-preparation/scrum-227/browser-isolation.json)

### Pre-existing CV extraction issue

The pre-existing CV extraction issue remains documented above. Merged main and Phase 1 both filed the scanned PDF's Python and Docker skills line under experience. No CV screening code was changed or exercised by this fix.

### Unresolved capacity limit

The unresolved concurrency limits above still apply. The SCRUM-227 reruns were sequential on one host with one model. No overlap test was repeated, and these checks establish no production capacity.

## Phase 1 final verification on 2026-12-29

The final checks ran sequentially against `feature/sprint-02-interview-evaluation` with the existing memory safeguard enabled. Backend and browser runs used synthetic data and disposable PostgreSQL 17.12 on `127.0.0.1:55537`. The live scanner was ClamAV 1.5.5 on `127.0.0.1:3310`. The test launchers cleared shared credentials, excluded the application environment files, and restricted the API to the loopback lab. No live Ollama jobs ran during this verification. [Backend isolation](test-results/interview-preparation/final-verification/backend-isolation.json), [Playwright isolation](test-results/interview-preparation/final-verification/playwright-isolation.json)

| Final check | Result |
|---|---|
| Complete backend regression | 340 passed, including 44 PostgreSQL integration tests. Zero failures, errors, or skips. The live ClamAV clean-PDF and EICAR rejection test ran and passed. [Test output](test-results/interview-preparation/final-verification/backend-unittest.log), [fresh counts](test-results/interview-preparation/final-verification/backend-summary.json) |
| Frontend lint, TypeScript, and production build | All passed. [Build and lint output](test-results/interview-preparation/final-verification/build.log) |
| Complete configured Chromium suite | All three lifecycle, preparation, and secure-screening scenarios passed with one worker. Zero failures or skips. [HTML report](test-results/interview-preparation/final-verification/playwright/html/index.html), [JUnit results](test-results/interview-preparation/final-verification/playwright/junit.xml) |
| Bandit | Zero findings at the repository's configured severity and confidence threshold. The full report retains lower-threshold findings. [Configured check](test-results/interview-preparation/final-verification/bandit.json), [full findings](test-results/interview-preparation/final-verification/bandit-all.json) |
| Python and npm dependency audits | Zero advisories. Python audited 26 dependencies with zero audit skips. npm audited 251 dependencies. [Python audit](test-results/interview-preparation/final-verification/python-audit.json), [npm audit](test-results/interview-preparation/final-verification/npm-audit.json) |
| Gitleaks | Zero findings in 111 history commits and the explicitly approved source, test, configuration, migration, and handoff paths. [History scan](test-results/interview-preparation/final-verification/secrets-history.json), [proposed-file scan](test-results/interview-preparation/final-verification/secrets-proposed.json), [staged diff scan](test-results/interview-preparation/final-verification/secrets-staged.json) |

The backend runner emitted Starlette's TestClient deprecation warning for its HTTPX transport. The full Bandit scan reported 12 low-severity findings and eight medium-severity, low-confidence findings, all in files outside the Phase 1 change. These did not meet the repository's configured Bandit failure threshold. The final required checks reported zero failures.

- The [pre-existing CV extraction issue](#pre-existing-cv-extraction-issue) remains separate from Phase 1.
- The [unresolved capacity limit](#unresolved-capacity-limit) remains open. The final regression results do not establish production capacity.
