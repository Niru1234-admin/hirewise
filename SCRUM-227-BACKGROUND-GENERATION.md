# SCRUM-227 shared draft generation

## Implementation plan

1. Start shared generation with a revision and request ID. Run a single job under the API lifespan and return a receipt immediately. The browser polls the receipt while manual preparation stays available.
2. Keep the existing interview model slot, structured request, reply cap and content validation. Measure cold and warm CPU generation against synthetic vacancies and use those measurements and the existing token ceiling to bound the worker.
3. Authorize every start and status read. Before saving, lock the vacancy and recheck the active recruiter assignment, saved round, description, draft revision and latest approval. Use the existing draft transaction and keep approval and release as separate actions.
4. Retain only a bounded number of recent job receipts in memory. Cancel inference at shutdown. After a restart, reload the saved workspace before retrying any missing job. A transaction that already completed remains visible.
5. Verify unit, isolated PostgreSQL/API, browser and live CPU behavior, including duplicate submissions, access changes, timeouts and version races.

## API and recovery

- Start with `POST <materials path>/generate` and send `job_id` (a client-generated UUID) and `expected_revision`. The response is HTTP 202 with a receipt containing `id`, `status`, `draft_revision` and `error`. Matching requests with the same ID replay the retained receipt. While a job is running, another request from the same recruiter for the same round and revision receives the active receipt. A competing job returns HTTP 409 with `generation_busy`.
- Poll `GET <materials path>/generate/{id}` for `running`, `succeeded` or `failed`. A successful receipt points to the saved draft revision. A failed receipt contains a safe error code and a short recovery message. All reads require the recruiter role, current vacancy assignment and original job ownership. Responses are private and use `no-store`.
- Open the saved draft to review a successful result. The editor keeps unsaved work until the recruiter chooses to reload it. Manual editing and saving remain available during inference. A new save or approval invalidates a job that started from an older workspace. Prior approved versions and booking releases remain available.
- Use one API worker for this local deployment. The worker holds one active job, shares the existing interview model slot with follow-up generation, and keeps at most 64 receipts for up to 15 minutes after completion. There is no job table. Shutdown cancels inference. The last save runs as a single transaction. After a restart or expired receipt, reload materials to see any committed draft, then retry if needed. The browser keeps the receipt ID in the current tab across refreshes and pauses polling after repeated connection failures.

## CPU deadline

The shared generation worker has a 360-second wall-clock inference deadline. Connect and write timeouts are 3 and 5 seconds. Candidate-specific follow-up generation keeps its existing time limits. The shared request keeps the 8,192-token context, 3,048-token output ceiling, 65,536-byte response cap, structured schema and both validators. The job retains no generated content in its status cache.

The CPU-only benchmark used Ollama 0.40.25 and `qwen3:4b` on an Intel Core Ultra 7 255H. Cold runs unloaded the model first. Warm runs used the same request with the model resident.

| Synthetic payload | Cold | Warm | Outcome |
| --- | ---: | ---: | --- |
| V1 Technical, exact SCRUM-227-01 request | 105.00 s | 100.75 s | Both passed validation with five questions and five criteria |
| Systems reliability practical | 121.52 s | 134.55 s | Both returned within budget and were rejected by the existing generation checks |

The slowest observed CPU decode rate in the preceding controlled trial was 11.11 tokens/s. The full 3,048-token ceiling would take about 274 seconds at that rate. The 360-second deadline leaves about 86 seconds for model load, prompt processing and variation at that observed rate. These are single-host results. Model output can still fail validation, and performance on slower CPUs remains unmeasured. The live trials kept the established memory cutoff of 600 MiB available or 96% utilization.

## Verification scope

The tests use disposable loopback PostgreSQL, synthetic identities and vacancies, and a local CPU-only Ollama instance. Schedule, consent, evaluation, notification and screening regressions run through the existing suites. The browser case exercises receipt polling through the real API with a controlled synthetic model, retries after a timeout, preserves local manual work, and opens a draft awaiting separate approval. The opt-in live case runs the original V1 payload through the background API and checks the saved draft, the empty approval history and the existing booking release state.

| Check | Result |
| --- | --- |
| Backend and PostgreSQL regression suite | 365 passed with live ClamAV and Tesseract. The opt-in Ollama case ran separately. |
| Live CPU API case | Passed in 109.76 seconds. Saved one draft with five questions and five criteria. Minimum available RAM was 8,109 MiB. |
| Chromium via installed Chrome | All six tests passed. Captured the timeout and the successful result with unsaved manual edits still visible. |
| Frontend | Lint and production build passed. |
| Git | Working-tree diff check passed. Changes were left unstaged at the reviewed PR base, `108a1f5`. |

The test database applied only the existing migrations to disposable synthetic databases. Live email remained disabled.
