import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import psycopg
from psycopg.types.json import Jsonb

import account
import interview_ai as ai
import interview_materials as materials
from interview_materials_models import INTERVIEW_NOTICE, Question, SharedContent
import interview_preparation as preparation
import interview_scheduling as scheduling
import staff
from interview_test_support import SchedulingFixture, isolated_database

DSN = os.getenv("INTERVIEW_TEST_DATABASE_URL")


def content():
    criterion, question = str(uuid4()), str(uuid4())
    return {
        "questions": [{"id": question, "text": "How did you isolate a recurring defect?", "criterion_ids": [criterion]}],
        "criteria": [{
            "id": criterion, "label": "Fault diagnosis", "description": "Explains evidence used to isolate faults.",
            "anchors": [{"value": value, "descriptor": f"Observable evidence at level {value}."} for value in range(6)],
        }],
    }


@skipUnless(DSN, "A disposable loopback PostgreSQL connection is required")
class InterviewPreparationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        db = isolated_database(DSN)
        cls.dsn = db.__enter__()
        cls.addClassCleanup(db.__exit__, None, None, None)

    def connect(self):
        return psycopg.connect(self.dsn, connect_timeout=5)

    def setUp(self):
        with self.connect() as connection:
            connection.execute("truncate auth.users, hirewise.vacancies cascade")
            self.fixture = SchedulingFixture(connection, engineering_consent="accepted")
        app = FastAPI()
        for router in (materials.router, preparation.router, scheduling.router):
            app.include_router(router)
        self.app = app
        patches = self.enterContext(ExitStack())
        for module in (staff, materials, scheduling):
            patches.enter_context(patch.object(module, "db_connection", self.connect))
        patches.enter_context(patch.object(account.httpx, "get", side_effect=self.fixture.fake_auth))
        patches.enter_context(patch.dict(os.environ, {
            "SUPABASE_URL": "http://127.0.0.1:1", "SUPABASE_PUBLISHABLE_KEY": "synthetic",
        }))
        self.clients = self.enterContext(ExitStack())
        self.client = self.clients.enter_context(TestClient(self.app))
        self.round_path = self.materials_path()
        self.bookings = self.fixture.recruiter_path()

    def materials_path(self, vacancy="engineering", round_number=1):
        return f"/api/staff/recruiter/vacancies/{self.fixture.vacancies[vacancy]}/interview-plans/1/rounds/{round_number}/materials"

    def request(self, method, path, data=None, *, actor="recruiter", status=200):
        response = self.client.request(
            method, path, headers={"Authorization": f"Bearer {actor}"} if actor else {}, json=data,
        )
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        return response.json()

    def book(self, vacancy="engineering", *, minute=0, actor="candidate"):
        base = self.fixture.recruiter_path(vacancy, actor)
        booking = self.request("POST", base, self.fixture.booking(minutes=minute, plan_version=1, round_number=1), status=201)
        return booking, f"{base}/{booking['id']}"

    def approve(self, draft, revision=0, path=None):
        path = path or self.round_path
        saved = self.request("PUT", path + "/draft", {"expected_revision": revision, **draft})
        return self.request("POST", path + "/approve", {"expected_revision": saved["draft"]["revision"]})

    def consent(self, choice, revision, vacancy="engineering", *, actor="candidate"):
        path = self.fixture.candidate_path(vacancy, actor).removesuffix("/interviews") + "/interview-ai-consent"
        return self.request("PUT", path, {
            "choice": choice, "expected_revision": revision, "notice_version": INTERVIEW_NOTICE,
        }, actor=actor)

    def release(self, path, booking, materials_id, revision=0, *, status=200, **fields):
        return self.request("POST", path + "/materials/release", {
            "expected_interview_version": booking["version"], "expected_preparation_revision": revision,
            "materials_version_id": materials_id, **fields,
        }, status=status)

    def ollama_reply(self, propose):
        client = httpx.Client

        def handler(request):
            payload = json.loads(request.content)
            context = json.loads(payload["messages"][1]["content"])
            return httpx.Response(200, json={
                "done": True, "message": {"content": json.dumps(propose(context))},
            })

        return patch.object(ai.httpx, "Client", side_effect=lambda **settings: client(
            transport=httpx.MockTransport(handler), **settings,
        ))

    def test_follow_up_does_not_save_unsupported_sql_claim(self):
        _, path = self.book()
        rubric = content()
        rubric["criteria"][0].update(label="SQL", description="Use SQL to inspect test-run records.")
        approved = self.approve(rubric)
        self.consent("accepted", 0)

        with self.ollama_reply(lambda _: {"questions": [
            {"text": "Which SQL query did you run to diagnose the flaky test?", "criterion_numbers": [1]},
        ]}):
            response = self.request("POST", path + "/follow-ups/generate", {
                "expected_revision": 0, "expected_preparation_revision": 0, "materials_version_id": approved["id"],
                "job_related_facts": ["Investigated a flaky test by reading its execution traces.",
                                      "Wrote a short note that summarized the observed failure pattern."],
            }, status=503)
        self.assertEqual(response["code"], "generation_unavailable")
        self.assertIsNone(self.request("GET", path + "/follow-ups?materials_version_id=" + approved["id"])["draft"])

    def follow_up_fixture(self):
        rubric = content()
        diagnosis = rubric["criteria"][0]
        sql = {**diagnosis, "id": str(uuid4()), "label": "SQL",
               "description": "Use SQL to inspect test-run records when investigating flaky tests."}
        rubric["criteria"].append(sql)
        rubric["questions"][0]["criterion_ids"].append(sql["id"])
        approved = self.approve(rubric)
        self.consent("accepted", 0)
        return approved, diagnosis["id"], sql["id"]

    def book_evidence_fixture(self, actor, minute):
        with self.connect() as connection:
            self.fixture.users[actor] = uuid4()
            connection.execute("insert into auth.users (id, email) values (%s, %s)",
                               (self.fixture.users[actor], self.fixture.email(actor)))
            self.fixture.seed_application(connection, "engineering", actor, ai_consent="accepted")
        booking, path = self.book(minute=minute, actor=actor)
        self.consent("accepted", 0, actor=actor)
        return booking, path

    def evidence_request(self, booking, approved, facts, *, actor="candidate"):
        return {
            "expected_revision": 0, "expected_preparation_revision": 0, "materials_version_id": approved["id"],
            "candidate_evidence": {
                "interview_id": booking["id"], "application_id": str(self.fixture.applications["engineering", actor]),
                "facts": facts,
            },
        }

    def test_follow_up_renders_only_verified_example_or_neutral_sql_question(self):
        approved, diagnosis_id, sql_id = self.follow_up_fixture()
        examples = {
            "missing": ("What experience, if any, do you have with “SQL”?", None),
            "uncertain": ("How would you approach a hypothetical task that requires “SQL”?",
                          "The notes mention a query, but the author and tool are unclear."),
            "demonstrated": ("", "Used SQL to count retries while investigating the flaky test."),
            "different task": ("", "Used SQL to reconcile inventory records on another task."),
        }
        diagnosis = "Investigated a flaky test by reading its execution traces."
        for minute, (case, (expected, sql_fact)) in enumerate(examples.items()):
            with self.subTest(case=case):
                actor = f"example-{minute}"
                booking, path = self.book_evidence_fixture(actor, minute * 90)
                facts = [
                    {"criterion_id": diagnosis_id, "status": "demonstrated", "text": diagnosis},
                    {"criterion_id": diagnosis_id, "status": "demonstrated",
                     "text": "Wrote a short note that summarized the observed failure pattern."},
                ]
                status = "demonstrated" if case == "different task" else case
                if sql_fact:
                    facts.append({"criterion_id": sql_id, "status": status, "text": sql_fact})

                def propose(context):
                    self.assertEqual([row["evidence_status"] for row in context["competencies"]], ["demonstrated", status])
                    trace_ref = context["candidate_facts"][0]["ref"]
                    if status == "demonstrated":
                        intent = "verification" if case == "demonstrated" else "actions"
                        sql_selection = f"{intent}/{context['candidate_facts'][-1]['ref']}"
                    else:
                        sql_selection = "hypothetical" if status == "uncertain" else "experience"
                    return {"criterion_1": f"actions/{trace_ref}", "criterion_2": sql_selection}

                with self.ollama_reply(propose):
                    result = self.request("POST", path + "/follow-ups/generate", self.evidence_request(
                        booking, approved, facts, actor=actor,
                    ))
                self.assertIsNone(result["latest_approval"])
                self.assertEqual(self.request("GET", path + "/follow-ups?materials_version_id=" + approved["id"]), result)
                trace, sql = result["draft"]["questions"]
                self.assertEqual(trace["criterion_ids"], [diagnosis_id])
                self.assertEqual(trace["text"], f"A preparation note records “{diagnosis}”"
                                 + " What did you personally do in that example?")
                self.assertEqual(sql["criterion_ids"], [sql_id])
                if status == "demonstrated":
                    ending = ("What, if anything, did you do to check your work in that example?"
                              if case == "demonstrated" else "What did you personally do in that example?")
                    expected = f"A preparation note records “{sql_fact}” {ending}"
                self.assertEqual(sql["text"], expected)

    def test_follow_up_rejects_foreign_client_scope_before_dispatch(self):
        approved, _, sql_id = self.follow_up_fixture()
        booking, path = self.book()
        foreign_approval = self.approve(content(), path=self.materials_path("design"))
        outside = self.request("POST", self.fixture.recruiter_path("design", "other"),
                               self.fixture.booking(minutes=90, plan_version=1, round_number=1), status=201)
        fact = {"criterion_id": sql_id, "status": "demonstrated", "text": "Used SQL to count retries."}
        cases = {
            "foreign booking": {"interview_id": outside["id"]},
            "foreign candidate application": {"application_id": str(self.fixture.applications["design", "other"])},
            "foreign criterion": {"facts": [{**fact, "criterion_id": foreign_approval["criteria"][0]["id"]}]},
            "unknown criterion": {"facts": [{**fact, "criterion_id": str(uuid4())}]},
        }
        with patch.object(preparation, "generate_follow_ups") as model:
            for case, override in cases.items():
                with self.subTest(case=case):
                    fields = self.evidence_request(booking, approved, [fact])
                    fields["candidate_evidence"].update(override)
                    response = self.request("POST", path + "/follow-ups/generate", fields, status=422)
                    self.assertEqual(response["code"], "invalid_candidate_evidence")
            model.assert_not_called()

    def test_follow_up_rejects_foreign_references_and_claims_with_valid_references(self):
        approved, diagnosis_id, sql_id = self.follow_up_fixture()
        notes = [
            {"criterion_id": diagnosis_id, "status": "demonstrated", "text": "Read the flaky test execution traces."},
            {"criterion_id": sql_id, "status": "demonstrated", "text": "Used SQL to reconcile inventory records."},
            {"criterion_id": sql_id, "status": "uncertain", "text": "The flaky test notes mention a database query."},
        ]
        previous_ref = None
        cases = ("unknown ref", "foreign ref", "cross-criterion", "uncertain fact", "extra claim", "two facts", "missing competency")
        for minute, invalid in enumerate(cases):
            with self.subTest(invalid=invalid):
                actor = f"invalid-evidence-{minute}"
                booking, path = self.book_evidence_fixture(actor, minute * 90)
                fields = self.evidence_request(booking, approved, notes, actor=actor)

                def propose(context):
                    nonlocal previous_ref
                    trace, inventory, uncertain = [f["ref"] for f in context["candidate_facts"]]
                    selection = {"criterion_1": f"actions/{trace}", "criterion_2": f"actions/{inventory}"}
                    if invalid == "unknown ref":
                        selection["criterion_2"] = "actions/00000000-2"
                        previous_ref = inventory
                    elif invalid == "foreign ref":
                        self.assertIsNotNone(previous_ref)
                        self.assertNotEqual(previous_ref, inventory)
                        selection["criterion_2"] = f"actions/{previous_ref}"
                    elif invalid == "cross-criterion":
                        selection["criterion_2"] = f"actions/{trace}"
                    elif invalid == "uncertain fact":
                        selection["criterion_2"] = f"actions/{uncertain}"
                    elif invalid == "extra claim":
                        selection["text"] = "Which SQL query did you use to diagnose the flaky test?"
                    elif invalid == "two facts":
                        selection["criterion_2"] = f"actions/{inventory},{trace}"
                    elif invalid == "missing competency":
                        selection.pop("criterion_2")
                    return selection

                with self.ollama_reply(propose):
                    response = self.request("POST", path + "/follow-ups/generate", fields, status=503)
                self.assertEqual(response["code"], "generation_unavailable")
                self.assertIsNone(self.request("GET", path + "/follow-ups?materials_version_id=" + approved["id"])["draft"])

    def test_manual_approval_replacement_history_and_scheduling_independence(self):
        booking, path = self.book()
        booked = self.request("POST", path + "/invite", {"expected_version": booking["version"]})
        draft = content()
        first = self.approve(draft)
        self.assertEqual(self.release(path, booked, first["id"])["revision"], 1)
        self.assertEqual(self.request("POST", self.round_path + "/approve", {"expected_revision": 1})["id"], first["id"])

        draft["questions"][0]["text"] = "Describe how you isolated a recurring defect."
        edited = self.request("PUT", self.round_path + "/draft", {"expected_revision": 1, **draft})
        self.assertEqual(edited["status"], "needs_approval")
        self.assertEqual(self.request("GET", path + "/materials")["released_materials"]["id"], first["id"])
        self.request("PUT", self.round_path + "/draft", {"expected_revision": 1, **draft}, status=409)
        second = self.request("POST", self.round_path + "/approve", {"expected_revision": 2})
        self.assertEqual(first["rubric_version_id"], second["rubric_version_id"])
        self.assertEqual(first["compatibility_group_id"], second["compatibility_group_id"])
        self.assertEqual(self.release(path, booked, second["id"], 1, status=422)["code"], "replacement_reason_required")
        replacement = self.release(path, booked, second["id"], 1, reason="Clarified the question wording.")
        self.assertEqual(replacement["reason"], "Clarified the question wording.")

        draft["criteria"][0]["anchors"][0]["descriptor"] = "No diagnostic observation after two opportunities."
        third = self.approve(draft, 2)
        self.assertNotEqual(second["compatibility_group_id"], third["compatibility_group_id"])
        self.assertEqual(third["previous_rubric_version_id"], second["rubric_version_id"])
        self.assertEqual(third["compatibility_reason"], "criteria_changed")
        rescheduled = self.request("POST", path + "/reschedule", {
            "expected_version": booked["version"], **self.fixture.booking(minutes=90, interviewer="other-interviewer"),
        })
        details = self.request("GET", path + "/materials")
        self.assertEqual(details["released_materials"]["id"], second["id"])
        self.assertEqual([item["revision"] for item in details["release_history"]], [2, 1])
        self.assertEqual(self.release(path, booked, third["id"], 2, status=409)["code"], "stale_booking")
        with self.connect() as conn:
            conn.execute("insert into hirewise.interview_preparation_freezes values (%s, 2, default)", (booking["id"],))
            self.assertEqual(conn.execute(
                "select kind from hirewise.interview_notification_outbox where interview_id = %s order by version",
                (booking["id"],),
            ).fetchall(), [("invite",), ("reschedule",)])
            self.assertEqual(conn.execute(
                "select status from hirewise.applications where id = %s",
                (self.fixture.applications["engineering", "candidate"],),
            ).fetchone(), ("shortlisted",))
        self.assertEqual(self.release(
            path, rescheduled, third["id"], 2, reason="Apply revised rubric", status=409,
        )["code"], "preparation_closed")

    def test_dual_consent_generation_withdrawal_and_fresh_manual_path(self):
        _, path = self.book()
        _, legacy_path = self.book("design", minute=90)
        actor = "screening-declined"
        with self.connect() as connection:
            self.fixture.users[actor] = uuid4()
            connection.execute("insert into auth.users (id, email) values (%s, %s)",
                               (self.fixture.users[actor], self.fixture.email(actor)))
            self.fixture.seed_application(connection, "design", actor, ai_consent="declined")
        declined_base = self.fixture.recruiter_path("design", actor)
        declined = self.request("POST", declined_base,
                                self.fixture.booking(minutes=180, plan_version=1, round_number=1), status=201)
        declined_path = declined_base + "/" + declined["id"]
        approved = self.approve(content())
        legacy_approval = self.approve(content(), path=self.materials_path("design"))
        fields = {"expected_revision": 0, "expected_preparation_revision": 0, "materials_version_id": approved["id"]}
        facts = {"job_related_facts": ["Previously investigated a flaky test."]}
        questions = [Question(
            id=uuid4(), text="How did you verify what made the test flaky?", criterion_ids=[approved["criteria"][0]["id"]],
        )]

        def generate(_, __, ___, guard):
            with guard():
                pass
            return questions, "synthetic"

        with patch.object(preparation, "generate_follow_ups", side_effect=generate) as model:
            self.request("POST", path + "/follow-ups/generate", {**fields, **facts}, status=409)
            self.consent("declined", 0)
            self.request("POST", path + "/follow-ups/generate", {**fields, **facts}, status=409)
            self.consent("accepted", 0, "design")
            self.request("POST", legacy_path + "/follow-ups/generate", {
                **fields, **facts, "materials_version_id": legacy_approval["id"],
            }, status=409)
            self.consent("accepted", 0, "design", actor=actor)
            self.request("POST", declined_path + "/follow-ups/generate", {
                **fields, **facts, "materials_version_id": legacy_approval["id"],
            }, status=409)
            model.assert_not_called()
            chosen = self.consent("accepted", 1)
            self.assertEqual(chosen["revision"], 2)
            self.request("POST", path + "/follow-ups/generate", {
                **fields, "job_related_facts": ["candidate@example.test"],
            }, status=422)
            generated = self.request("POST", path + "/follow-ups/generate", {**fields, **facts})
            model.assert_called_once()
            self.assertEqual(generated["draft"]["source"], "ollama")

        follow = self.request("POST", path + "/follow-ups/approve", {**fields, "expected_revision": 1})
        booking = self.request("GET", self.bookings)["interviews"][0]
        self.release(path, booking, approved["id"], follow_up_version_id=follow["latest_approval"]["id"])
        withdrawn = self.consent("declined", chosen["revision"])
        with patch.object(preparation, "generate_follow_ups") as model:
            response = self.request("POST", path + "/follow-ups/generate", {
                **fields, **facts, "expected_revision": 1, "expected_preparation_revision": 1,
            }, status=409)
            self.assertEqual(response["code"], "ai_consent_required")
            model.assert_not_called()
        follow_url = path + "/follow-ups?materials_version_id=" + approved["id"]
        hidden = self.request("GET", follow_url)
        self.assertTrue(hidden["draft"]["suppressed"])
        self.assertIsNone(hidden["draft"]["questions"])
        self.assertIsNone(hidden["versions"][0]["questions"])
        self.assertIsNone(self.request("GET", path + "/materials")["released_follow_ups"])
        consent = self.consent("accepted", withdrawn["revision"])
        self.assertEqual(consent["revision"], 4)
        self.assertIsNone(self.request("GET", follow_url)["latest_approval"]["questions"])

        self.consent("declined", consent["revision"])
        manual_question = Question(
            id=uuid4(), text="What trade-offs did you weigh?", criterion_ids=[approved["criteria"][0]["id"]],
        ).model_dump(mode="json")
        manual = self.request("PUT", path + "/follow-ups/draft", {
            **fields, "expected_revision": 1, "expected_preparation_revision": 1,
            "start_manual": True, "questions": [manual_question],
        })
        self.assertEqual(manual["draft"]["source"], "manual")
        manual_approval = self.request("POST", path + "/follow-ups/approve", {
            **fields, "expected_revision": 2, "expected_preparation_revision": 1,
        })
        self.release(path, booking, approved["id"], 1, reason="Replace the follow-up with a human-written question.",
                     follow_up_version_id=manual_approval["latest_approval"]["id"])
        self.assertEqual(self.request("GET", path + "/materials")["released_follow_ups"]["questions"], [manual_question])

    def start_generation(self, revision=0, *, job_id=None, path=None, actor="recruiter", status=202):
        return self.request("POST", (path or self.round_path) + "/generate", {
            "expected_revision": revision, "job_id": str(job_id or uuid4()),
        }, actor=actor, status=status)

    def wait_for_generation(self, job, *, path=None, actor="recruiter", timeout=5):
        deadline = monotonic() + timeout
        url = (path or self.round_path) + "/generate/" + job["id"]
        while monotonic() < deadline:
            result = self.request("GET", url, actor=actor)
            if result["status"] != "running":
                return result
            sleep(0.03 if timeout < 10 else 2)
        self.fail("The generation job did not finish")

    def paused_generation(self):
        entered, release = Event(), Event()
        draft = SharedContent.model_validate(content())

        async def generate(*_):
            entered.set()
            while not release.is_set():
                await asyncio.sleep(0.01)
            return draft, "synthetic"

        return patch.object(materials, "generate_shared", side_effect=generate), entered, release

    def test_generation_rechecks_consent_after_dispatch_and_shared_generation_creates_draft(self):
        _, path = self.book()
        draft = content()
        with patch.object(materials, "generate_shared", return_value=(SharedContent.model_validate(draft), "synthetic")) as model:
            job = self.start_generation()
            self.assertEqual(job["status"], "running")
            receipt = self.wait_for_generation(job)
            self.assertEqual(receipt["status"], "succeeded")
            self.assertEqual(receipt["draft_revision"], 1)
            self.assertEqual(self.start_generation(job_id=job["id"]), receipt)
            self.assertEqual(self.start_generation(status=409)["code"], "stale_draft")
            generated = self.request("GET", self.round_path)
            self.assertEqual(generated["status"], "draft")
            self.assertIsNone(generated["latest_approval"])
            self.assertEqual(model.call_args.args, ("Synthetic fixture", "Technical conversation v1", "interview"))
        approved = self.request("POST", self.round_path + "/approve", {"expected_revision": 1})
        self.consent("accepted", 0)

        def propose(context):
            self.assertEqual(context["competencies"][0]["evidence_status"], "missing")
            self.consent("declined", 1)
            return {"criterion_1": "experience"}

        with self.ollama_reply(propose):
            response = self.request("POST", path + "/follow-ups/generate", {
                "expected_revision": 0, "expected_preparation_revision": 0,
                "materials_version_id": approved["id"], "job_related_facts": ["Used execution traces."],
            }, status=409)
            self.assertEqual(response["code"], "ai_consent_required")
        self.assertIsNone(self.request("GET", path + "/follow-ups?materials_version_id=" + approved["id"])["draft"])

    def test_generation_deduplicates_and_status_is_private_to_current_assigned_owner(self):
        with self.connect() as connection:
            connection.execute("""
                insert into hirewise.recruiter_vacancy_assignments (vacancy_id, recruiter_id)
                values (%s, %s)
            """, (self.fixture.vacancies["engineering"], self.fixture.users["outside-recruiter"]))
        blocked_model, entered, release = self.paused_generation()
        with blocked_model as model, ThreadPoolExecutor(max_workers=2) as pool:
            jobs = list(pool.map(lambda _: self.start_generation(), range(2)))
            try:
                self.assertTrue(entered.wait(3))
                self.assertEqual(jobs[0], jobs[1])
                self.assertEqual(model.await_count, 1)
                job = jobs[0]
                self.assertEqual(self.start_generation(job_id=job["id"]), job)
                self.assertEqual(self.start_generation(1, job_id=job["id"], status=409)["code"], "job_id_conflict")
                self.assertEqual(self.start_generation(path=self.materials_path("design"), status=409)["code"],
                                 "generation_busy")
                for actor, status in ((None, 401), ("candidate", 403), ("interviewer", 403),
                                      ("outside-recruiter", 404)):
                    self.request("GET", self.round_path + "/generate/" + job["id"], actor=actor, status=status)
                self.start_generation(actor=None, status=401)
                self.start_generation(actor="interviewer", status=403)
                self.start_generation(path=self.materials_path("design"), actor="outside-recruiter", status=404)
                self.request("GET", self.materials_path(round_number=2) + "/generate/" + job["id"], status=404)
            finally:
                release.set()
            self.assertEqual(self.wait_for_generation(job)["status"], "succeeded")

    def test_generation_cannot_replace_a_newer_manual_draft_or_concurrent_approval(self):
        blocked_model, entered, release = self.paused_generation()
        manual = content()
        with blocked_model:
            job = self.start_generation()
            try:
                self.assertTrue(entered.wait(3))
                self.request("PUT", self.round_path + "/draft", {"expected_revision": 0, **manual})
            finally:
                release.set()
            self.assertEqual(self.wait_for_generation(job)["error"]["code"], "stale_draft")
        self.assertEqual(self.start_generation(status=409)["code"], "stale_draft")

        blocked_model, entered, release = self.paused_generation()
        with blocked_model:
            job = self.start_generation(1)
            try:
                self.assertTrue(entered.wait(3))
                approved = self.request("POST", self.round_path + "/approve", {"expected_revision": 1})
            finally:
                release.set()
            self.assertEqual(self.wait_for_generation(job)["error"]["code"], "stale_draft")

        workspace = self.request("GET", self.round_path)
        self.assertEqual(workspace["draft"]["questions"], manual["questions"])
        self.assertEqual(workspace["draft"]["revision"], 1)
        self.assertEqual(workspace["latest_approval"]["id"], approved["id"])

    def test_generation_rechecks_saved_round(self):
        blocked_model, entered, release = self.paused_generation()
        with blocked_model:
            job = self.start_generation()
            try:
                self.assertTrue(entered.wait(3))
                with self.connect() as connection:
                    connection.execute("""
                        update hirewise.vacancy_interview_rounds r set title = 'Updated synthetic round'
                        from hirewise.vacancy_interview_plan_versions p
                        where p.id = r.plan_version_id and p.vacancy_id = %s and p.version = 1
                          and r.round_number = 1
                    """, (self.fixture.vacancies["engineering"],))
            finally:
                release.set()
            self.assertEqual(self.wait_for_generation(job)["error"]["code"], "stale_draft")
        self.assertIsNone(self.request("GET", self.round_path)["draft"])

    def test_generation_rechecks_vacancy_description_and_recruiter_reassignment(self):
        blocked_model, entered, release = self.paused_generation()
        with blocked_model:
            job = self.start_generation()
            try:
                self.assertTrue(entered.wait(3))
                with self.connect() as connection:
                    connection.execute("update hirewise.vacancies set description = %s where id = %s",
                                       ("Updated synthetic vacancy", self.fixture.vacancies["engineering"]))
            finally:
                release.set()
            self.assertEqual(self.wait_for_generation(job)["error"]["code"], "stale_draft")

        blocked_model, entered, release = self.paused_generation()
        with blocked_model:
            job = self.start_generation()
            try:
                self.assertTrue(entered.wait(3))
                with self.connect() as connection:
                    connection.execute("""
                        update hirewise.recruiter_vacancy_assignments set recruiter_id = %s
                        where vacancy_id = %s and recruiter_id = %s
                    """, (self.fixture.users["outside-recruiter"], self.fixture.vacancies["engineering"],
                          self.fixture.users["recruiter"]))
                job_path = self.round_path + "/generate/" + job["id"]
                self.request("GET", job_path, status=404)
                self.request("GET", job_path, actor="outside-recruiter", status=404)
            finally:
                release.set()
            deadline = monotonic() + 5
            while self.app.state.interview_generation_jobs.active is not None and monotonic() < deadline:
                sleep(0.03)
            self.assertIsNone(self.app.state.interview_generation_jobs.active)
        self.assertIsNone(self.request("GET", self.round_path, actor="outside-recruiter")["draft"])

    def test_generation_timeout_retry_and_restart(self):
        with patch.object(materials, "generate_shared", side_effect=ai.DraftTimedOut()):
            job = self.start_generation()
            receipt = self.wait_for_generation(job)
            self.assertEqual(receipt["error"]["code"], "generation_timeout")
            self.assertEqual(self.start_generation(job_id=job["id"]), receipt)
        self.assertIsNone(self.request("GET", self.round_path)["draft"])

        entered, stopped = Event(), Event()

        async def interrupted(*_):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        with patch.object(materials, "generate_shared", side_effect=interrupted):
            pending = self.start_generation()
            self.assertTrue(entered.wait(3))
            self.clients.close()
            self.assertTrue(stopped.is_set())

        self.client = self.clients.enter_context(TestClient(self.app))
        self.request("GET", self.round_path + "/generate/" + pending["id"], status=404)
        self.assertIsNone(self.request("GET", self.round_path)["draft"])
        with patch.object(materials, "generate_shared", return_value=(SharedContent.model_validate(content()), "synthetic")):
            self.assertEqual(self.wait_for_generation(self.start_generation())["status"], "succeeded")
        self.clients.close()
        self.client = self.clients.enter_context(TestClient(self.app))
        self.assertEqual(self.request("GET", self.round_path)["draft"]["revision"], 1)

    @skipUnless(os.getenv("HIREWISE_TEST_LIVE_SHARED_GENERATION") == "1", "Explicit live loopback Ollama trial")
    def test_live_cpu_shared_generation_saves_reviewable_draft_only(self):
        port = int(os.environ["HIREWISE_TEST_OLLAMA_PORT"])
        self.assertTrue(1 <= port <= 65535)
        url = f"http://127.0.0.1:{port}"
        description = (
            "TEST ONLY. Fictional role-play vacancy. Review test traces, isolate faults and explain engineering "
            "trade-offs. Use SQL to inspect test-run records when investigating flaky tests. Python and SQL are "
            "preferred for this synthetic role."
        )
        with self.connect() as connection:
            connection.execute("update hirewise.vacancies set description = %s where id = %s",
                               (description, self.fixture.vacancies["engineering"]))
            connection.execute("""
                update hirewise.vacancy_interview_rounds r set title = 'Technical interview'
                from hirewise.vacancy_interview_plan_versions p
                where p.id = r.plan_version_id and p.vacancy_id = %s and p.version = 1 and r.round_number = 1
            """, (self.fixture.vacancies["engineering"],))
        booking, path = self.book()
        started = monotonic()
        with patch.object(ai, "LOCAL_CHAT", url + "/api/chat"):
            job = self.start_generation()
            receipt = self.wait_for_generation(job, timeout=ai.SHARED_GENERATION_SECONDS + 25)
        elapsed = monotonic() - started
        self.assertEqual(receipt["status"], "succeeded", receipt)
        self.assertLess(elapsed, ai.SHARED_GENERATION_SECONDS)
        workspace = self.request("GET", self.round_path)
        self.assertEqual(workspace["status"], "draft")
        self.assertEqual(workspace["draft"]["revision"], 1)
        self.assertEqual(workspace["draft"]["source"], "ollama")
        self.assertIsNone(workspace["latest_approval"])
        self.assertEqual(self.request("GET", self.round_path + "/versions"), [])
        self.assertIsNone(self.request("GET", path + "/materials")["release"])
        self.assertEqual(self.request("GET", path + "/materials")["booking"]["interview_version"], booking["version"])
        with httpx.Client(trust_env=False, timeout=3) as client:
            running = client.get(url + "/api/ps").raise_for_status().json()["models"]
        models = [model for model in running if model["model"] == workspace["draft"]["model"]]
        self.assertTrue(models and all(model["size_vram"] == 0 for model in models))
        print(f"Live CPU draft saved in {elapsed:.2f}s, {len(workspace['draft']['criteria'])} criteria, "
              f"{len(workspace['draft']['questions'])} questions", flush=True)

    def test_scope_validation_private_tables_and_no_retrospective_release(self):
        booking, path = self.book()
        approved = self.approve(content())
        other_round = self.approve(content(), path=self.materials_path(round_number=2))
        self.request("GET", self.round_path, actor=None, status=401)
        self.request("GET", self.round_path, actor="candidate", status=403)
        self.request("GET", path + "/materials", actor="outside-recruiter", status=404)
        consent_path = self.fixture.candidate_path().removesuffix("/interviews") + "/interview-ai-consent"
        self.request("GET", consent_path, actor="other", status=404)
        self.release(path, booking, other_round["id"], status=409)
        invalid = content()
        invalid["criteria"][0]["anchors"][0]["value"] = True
        self.assertEqual(self.request("PUT", self.round_path + "/draft", {
            "expected_revision": 1, **invalid,
        }, status=422)["code"], "invalid_fields")
        with self.connect() as conn:
            tables = conn.execute("""
                select c.relname, c.relrowsecurity,
                       has_table_privilege('anon', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE'),
                       has_table_privilege('authenticated', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE')
                from pg_class c join pg_namespace n on n.oid = c.relnamespace
                where n.nspname = 'hirewise' and c.relname = any(%s)
            """, ([
                "interview_ai_consent_events", "interview_material_drafts", "interview_material_versions",
                "interview_rubric_versions", "interview_follow_up_drafts", "interview_follow_up_versions",
                "interview_material_releases", "interview_preparation_freezes",
            ],)).fetchall()
            self.assertEqual(len(tables), 8)
            self.assertTrue(all(flags == [True, False, False] for _, *flags in tables))
            with self.assertRaises(psycopg.errors.CheckViolation), conn.transaction():
                conn.execute("update hirewise.interview_rubric_versions set version = 9")
            conn.execute("""
                update hirewise.interviews set starts_at = now() - interval '2 hours', ends_at = now() - interval '1 hour'
                where id = %s
            """, (booking["id"],))
        self.assertEqual(self.release(path, booking, approved["id"], status=409)["code"], "preparation_closed")

    def test_concurrent_release_has_one_winner(self):
        booking, path = self.book()
        approved = self.approve(content())
        payload = {"expected_interview_version": booking["version"], "expected_preparation_revision": 0,
                   "materials_version_id": approved["id"]}
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = sorted(pool.map(lambda _: self.client.post(
                path + "/materials/release", headers={"Authorization": "Bearer recruiter"}, json=payload,
            ).status_code, range(2)))
        self.assertEqual(statuses, [200, 409])
        self.assertEqual(len(self.request("GET", path + "/materials")["release_history"]), 1)

    def test_copy_to_new_round_requires_approval_and_cannot_cross_vacancies(self):
        first = self.approve(content())
        outside = self.approve(content(), path=self.materials_path("design"))
        with self.connect() as conn:
            self.fixture.seed_plan(conn, self.fixture.vacancies["engineering"], 2)
        target = self.round_path.replace("/interview-plans/1/", "/interview-plans/2/")
        sources = self.request("GET", target + "/copy-sources")
        self.assertEqual([item["id"] for item in sources], [first["id"]])
        self.request("POST", target + "/copy", {
            "expected_revision": 0, "source_materials_version_id": outside["id"],
        }, status=404)
        copied = self.request("POST", target + "/copy", {
            "expected_revision": 0, "source_materials_version_id": first["id"],
        })
        self.assertEqual(copied["status"], "draft")
        self.assertEqual(copied["draft"]["copied_from_materials_version_id"], first["id"])
        self.assertIsNone(copied["latest_approval"])
        approval = self.request("POST", target + "/approve", {"expected_revision": 1})
        self.assertEqual(approval["copied_from_materials_version_id"], first["id"])
        self.assertNotEqual(approval["compatibility_group_id"], first["compatibility_group_id"])


@skipUnless(DSN, "A disposable loopback PostgreSQL connection is required")
class InterviewPreparationUpgradeTests(TestCase):
    def test_populated_024_through_028_preserves_booking_preparation_and_saved_draft(self):
        with isolated_database(DSN, through=24) as dsn, psycopg.connect(dsn, autocommit=True) as conn:
            with conn.transaction():
                fixture = SchedulingFixture(conn, engineering_consent="declined")
                vacancy = fixture.vacancies["engineering"]
                application = fixture.applications["engineering", "candidate"]
                (plan,) = conn.execute(
                    "select id from hirewise.vacancy_interview_plan_versions where vacancy_id = %s", (vacancy,),
                ).fetchone()
                conn.execute("update hirewise.applications set interview_plan_version_id = %s where id = %s", (plan, application))
                (interview,) = conn.execute("""
                    insert into hirewise.interviews (application_id, vacancy_id, candidate_id, plan_version_id,
                        round_number, interviewer_id, starts_at, ends_at, location, status, invited_at)
                    values (%s, %s, %s, %s, 1, %s, %s, %s + interval '1 hour', 'Room 1', 'invited', now())
                    returning id
                """, (application, vacancy, fixture.users["candidate"], plan, fixture.users["interviewer"],
                      fixture.start, fixture.start)).fetchone()
                conn.execute("""
                    insert into hirewise.interview_audit(interview_id, version, action, actor_id)
                    values (%s, 1, 'invited', %s)
                """, (interview, fixture.users["recruiter"]))
                conn.execute("""
                    insert into hirewise.interview_notification_outbox
                        (interview_id, version, kind, recipient, subject, message)
                    values (%s, 1, 'invite', 'candidate@example.test', 'Fixture invitation', 'Fixture body')
                """, (interview,))
            queries = (
                "select * from hirewise.applications order by id", "select * from hirewise.interviews order by id",
                "select * from hirewise.interview_audit", "select * from hirewise.interview_notification_outbox",
                "select * from hirewise.cv_uploads order by id", "select * from hirewise.vacancy_interview_rounds order by id",
            )
            before = [conn.execute(query).fetchall() for query in queries]
            migrations = Path(__file__).resolve().parents[1] / "supabase" / "migrations"
            for version in ("025_", "026_"):
                conn.execute(next(migrations.glob(version + "*.sql")).read_text(encoding="utf-8"))
            self.assertEqual([conn.execute(query).fetchall() for query in queries], before)
            draft = content()
            recruiter = fixture.users["recruiter"]
            conn.execute("""
                insert into hirewise.interview_material_drafts
                    (plan_version_id, round_number, revision, questions, criteria, source, updated_by)
                values (%s, 1, 1, %s, %s, 'manual', %s)
            """, (plan, Jsonb(draft["questions"]), Jsonb(draft["criteria"]), recruiter))
            (rubric,) = conn.execute("""
                insert into hirewise.interview_rubric_versions
                    (plan_version_id, round_number, version, compatibility_reason, criteria, scale_id, approved_by)
                values (%s, 1, 1, 'initial', %s, 'interview-0-5-v1', %s) returning id
            """, (plan, Jsonb(draft["criteria"]), recruiter)).fetchone()
            (approved,) = conn.execute("""
                insert into hirewise.interview_material_versions
                    (plan_version_id, round_number, version, draft_revision, rubric_version_id, questions, source, approved_by)
                values (%s, 1, 1, 1, %s, %s, 'manual', %s) returning id
            """, (plan, rubric, Jsonb(draft["questions"]), recruiter)).fetchone()
            conn.execute("""
                insert into hirewise.interview_material_releases
                    (interview_id, application_id, plan_version_id, round_number, revision,
                     materials_version_id, booking_version, released_by)
                values (%s, %s, %s, 1, 1, %s, 1, %s)
            """, (interview, application, plan, approved, recruiter))
            prepared_queries = (
                "select * from hirewise.interview_material_drafts", "select * from hirewise.interview_rubric_versions",
                "select * from hirewise.interview_material_versions", "select * from hirewise.interview_material_releases",
            )
            prepared = [conn.execute(query).fetchall() for query in prepared_queries]
            conn.execute(next(migrations.glob("027_*.sql")).read_text(encoding="utf-8"))
            self.assertEqual([conn.execute(query).fetchall() for query in queries], before)
            self.assertEqual([conn.execute(query).fetchall() for query in prepared_queries], prepared)
            self.assertEqual(conn.execute("""
                select interview_id, revision, interviewer_id from hirewise.interview_assignment_versions
            """).fetchall(), [(interview, 1, fixture.users["interviewer"])])
            self.assertEqual(conn.execute("select count(*) from hirewise.interview_evaluation_drafts").fetchone(), (0,))

            with conn.transaction():
                conn.execute("""
                    insert into hirewise.interview_preparation_freezes (interview_id, preparation_revision) values (%s, 1)
                """, (interview,))
                (evaluation,) = conn.execute("""
                    insert into hirewise.interview_evaluation_drafts (interview_id, assignment_revision, preparation_revision)
                    values (%s, 1, 1) returning id
                """, (interview,)).fetchone()
                conn.execute("""
                    insert into hirewise.interview_evaluation_revisions (evaluation_id, revision) values (%s, 1), (%s, 2)
                """, (evaluation, evaluation))
                conn.execute("""
                    insert into hirewise.interview_evaluation_entries (evaluation_id, revision, criterion_id, score, notes)
                    values (%s, 1, %s, null, ''), (%s, 2, %s, 0, 'No evidence after a fair opportunity.')
                """, (evaluation, draft["criteria"][0]["id"], evaluation, draft["criteria"][0]["id"]))

            evaluation_queries = (
                "select * from hirewise.interview_assignment_versions",
                "select * from hirewise.interview_preparation_freezes",
                "select * from hirewise.interview_evaluation_drafts",
                "select * from hirewise.interview_evaluation_revisions order by revision",
                "select * from hirewise.interview_evaluation_entries order by revision",
            )
            evaluations = [conn.execute(query).fetchall() for query in evaluation_queries]
            conn.execute(next(migrations.glob("028_*.sql")).read_text(encoding="utf-8"))
            self.assertEqual([conn.execute(query).fetchall() for query in queries], before)
            self.assertEqual([conn.execute(query).fetchall() for query in prepared_queries], prepared)
            self.assertEqual([conn.execute(query).fetchall() for query in evaluation_queries], evaluations)
            self.assertEqual(conn.execute("select count(*) from hirewise.interview_evaluation_submissions").fetchone(), (0,))

            conn.execute("""
                update hirewise.interviews set starts_at = now() - interval '1 hour', ends_at = now() where id = %s
            """, (interview,))
            self.assertEqual(conn.execute("""
                insert into hirewise.interview_evaluation_submissions
                    (interview_id, assignment_revision, preparation_revision, interview_version,
                     evaluation_id, evaluation_revision, assessment_confirmed, submitted_by)
                values (%s, 1, 1, 1, %s, 2, true, %s)
                returning evaluation_id, evaluation_revision, assessment_confirmed
            """, (interview, evaluation, fixture.users["interviewer"])).fetchone(), (evaluation, 2, True))
