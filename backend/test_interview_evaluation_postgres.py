from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import os
from threading import Barrier
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import UUID, uuid4

import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

import account
import interview_evaluation as evaluation
import interview_materials as materials
import interview_preparation as preparation
import interview_scheduling as scheduling
import staff
from cv_match_scoring import WEIGHTED_SCORER_VERSION
from interview_materials_models import INTERVIEW_NOTICE, Question
from interview_test_support import SchedulingFixture, isolated_database
from screening_test_support import SYNTHETIC_CRITERIA
from test_interview_preparation_postgres import content

DSN = os.getenv("INTERVIEW_TEST_DATABASE_URL")


@skipUnless(DSN, "A disposable loopback PostgreSQL connection is required")
class InterviewEvaluationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        database = isolated_database(DSN)
        cls.dsn = database.__enter__()
        cls.addClassCleanup(database.__exit__, None, None, None)

    def connect(self):
        return psycopg.connect(self.dsn, connect_timeout=5)

    def setUp(self):
        with self.connect() as conn:
            conn.execute("truncate auth.users, hirewise.vacancies cascade")
            self.fixture = SchedulingFixture(conn, engineering_consent="accepted")
        app = FastAPI()
        for module in (staff, materials, preparation, scheduling, evaluation):
            app.include_router(module.router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        patches = self.enterContext(ExitStack())
        for module in (staff, materials, scheduling):
            patches.enter_context(patch.object(module, "db_connection", self.connect))
        patches.enter_context(patch.object(account.httpx, "get", side_effect=self.fixture.fake_auth))
        patches.enter_context(patch.dict(os.environ, {
            "SUPABASE_URL": "http://127.0.0.1:1", "SUPABASE_PUBLISHABLE_KEY": "synthetic",
        }))
        self.material_path = (
            f"/api/staff/recruiter/vacancies/{self.fixture.vacancies['engineering']}/interview-plans/1/rounds/1/materials"
        )

    def request(self, method, path, data=None, *, actor="recruiter", status=200):
        result = self.client.request(method, path, json=data, headers={"Authorization": f"Bearer {actor}"} if actor else {})
        self.assertEqual(result.status_code, status, result.text)
        self.assertEqual(result.headers["Cache-Control"], "private, no-store")
        return result.json()

    def book(self, *, invited=True):
        path = self.fixture.recruiter_path()
        created = self.request("POST", path, self.fixture.booking(plan_version=1, round_number=1), status=201)
        path += "/" + created["id"]
        if invited:
            created = self.request("POST", path + "/invite", {"expected_version": created["version"]})
        return created, path, f"{scheduling.INTERVIEWER_PATH}/{created['id']}/evaluation"

    def rubric(self):
        draft = content()
        other = {**draft["criteria"][0], "id": str(uuid4()), "label": "Explaining choices"}
        draft["criteria"].append(other)
        draft["questions"][0]["criterion_ids"].append(other["id"])
        return draft

    def approve(self, draft, revision=0):
        saved = self.request("PUT", self.material_path + "/draft", {"expected_revision": revision, **draft})
        return self.request("POST", self.material_path + "/approve", {"expected_revision": saved["draft"]["revision"]})

    def release_fields(self, booking, approved, revision=0, **fields):
        return {"materials_version_id": approved["id"], "expected_interview_version": booking["version"],
                "expected_preparation_revision": revision, **fields}

    def ready(self):
        booking, path, route = self.book()
        approved = self.approve(self.rubric())
        self.request("POST", path + "/materials/release", self.release_fields(booking, approved))
        return booking, path, route, approved

    def get(self, route, *, actor="interviewer"):
        return self.request("GET", route, actor=actor)

    def body(self, workspace, **overrides):
        first, second = [criterion["id"] for criterion in workspace["materials"]["criteria"]]
        draft = workspace["evaluation"]
        return {
            "materials_version_id": workspace["materials"]["id"],
            **{f"expected_{field}": workspace[field] for field in (
                "interview_version", "assignment_revision", "preparation_revision",
            )},
            "expected_evaluation_revision": draft["revision"] if draft else 0,
            "entries": [
                {"criterion_id": first, "score": 0, "notes": "No diagnostic step after a fair opportunity."},
                {"criterion_id": second, "score": None, "notes": ""},
            ],
            **overrides,
        }

    def test_invited_booking_cannot_create_draft_before_release(self):
        booking, _, route = self.book()
        approved = self.approve(self.rubric())
        pending = self.get(route)
        self.assertEqual(pending["interview"]["status"], "invited")
        self.assertEqual(pending["materials_state"], "not_prepared")
        self.assertEqual(pending["preparation_revision"], 0)
        self.assertIsNone(pending["materials"])
        self.assertEqual(pending["permissions"]["save_blockers"], ["not_prepared"])

        # An already-approved rubric can supply valid IDs but is private until released.
        unreleased = self.body({**pending, "materials": approved})
        error = self.request("PUT", route, unreleased, actor="interviewer", status=409)
        self.assertEqual(error["code"], "evaluation_unavailable")
        self.assertEqual(self.get(route), pending)
        with self.connect() as conn:
            self.assertIsNone(conn.execute("""
                select 1 from hirewise.interview_preparation_freezes where interview_id = %s
            """, (booking["id"],)).fetchone())
            self.assertIsNone(conn.execute("""
                select 1 from hirewise.interview_evaluation_drafts where interview_id = %s
            """, (booking["id"],)).fetchone())

    def test_pending_release_pinning_and_scope(self):
        booking, path, route = self.book(invited=False)
        draft = self.rubric()
        first = self.approve(draft)
        pending = self.get(route)
        self.assertEqual((pending["materials_state"], pending["preparation_revision"]), ("not_prepared", 0))
        self.assertIsNone(pending["materials"])
        self.assertIsNone(pending["evaluation"])
        self.assertFalse(pending["permissions"]["can_save"])
        self.request("POST", path + "/materials/release", self.release_fields(booking, first))
        draft["questions"][0]["text"] = "This is a different, later approved question."
        self.approve(draft, 1)
        current = self.get(route)
        self.assertEqual(current["materials_state"], "ready")
        self.assertEqual(current["materials"]["questions"], first["questions"])
        self.assertEqual(current["materials"]["criteria"], first["criteria"])
        self.assertEqual(current["materials"]["id"], first["id"])
        self.assertNotIn("approved_by", current["materials"])
        self.assertNotIn("draft_revision", current["materials"])
        self.assertEqual(current["permissions"]["save_blockers"], ["not_invited"])
        self.request("PUT", route, self.body(current), actor="interviewer", status=409)

        for actor, status in (
            ("other-interviewer", 404), ("recruiter", 404), ("outside-recruiter", 404), ("candidate", 404), (None, 401),
        ):
            with self.subTest(actor=actor):
                self.request("GET", route, actor=actor, status=status)
                self.request("PUT", route, self.body(current), actor=actor, status=status)
        self.request("POST", path + "/invite", {"expected_version": booking["version"]})
        self.assertTrue(self.get(route)["permissions"]["can_save"])

    def test_zero_null_reload_and_append_only_revisions(self):
        booking, path, route, approved = self.ready()
        pending = self.get(route)
        payload = self.body(pending)
        self.request("PUT", route, payload, actor="other-interviewer", status=404)
        saved = self.request("PUT", route, payload, actor="interviewer")
        draft = saved["evaluation"]
        self.assertEqual(draft["revision"], 1)
        self.assertEqual(draft["entries"], payload["entries"])
        self.assertEqual(self.get(route), saved)
        self.assertEqual(saved["interview_version"], booking["version"])
        self.assertEqual(saved["assignment_revision"], 1)
        self.assertFalse(saved["permissions"]["can_submit"])
        self.assertIn("incomplete_evaluation", saved["permissions"]["submit_blockers"])
        self.assertEqual(draft["rubric_version_id"], approved["rubric_version_id"])

        updated = self.body(saved)
        updated["entries"][1].update(score=5, notes="Explained and verified the trade-offs.")
        second = self.request("PUT", route, updated, actor="interviewer")["evaluation"]
        self.assertEqual((second["id"], second["revision"]), (draft["id"], 2))
        self.assertEqual(second["entries"], updated["entries"])
        stale = {**updated, "entries": payload["entries"]}
        error = self.request("PUT", route, stale, actor="interviewer", status=409)
        self.assertEqual(error["code"], "stale_evaluation")
        self.assertEqual(self.get(route)["evaluation"], second)
        self.assertEqual(self.request("GET", path + "/materials")["preparation_revision"], 1)
        with self.connect() as conn:
            self.assertEqual(conn.execute("""
                select revision, score from hirewise.interview_evaluation_entries
                where evaluation_id = %s and criterion_id = %s order by revision
            """, (draft["id"], updated["entries"][1]["criterion_id"])).fetchall(), [(1, None), (2, 5)])
            self.assertEqual(conn.execute("""
                select preparation_revision from hirewise.interview_preparation_freezes where interview_id = %s
            """, (booking["id"],)).fetchone(), (1,))
            self.assertEqual(conn.execute("select status from hirewise.applications where id = %s",
                                          (self.fixture.applications["engineering", "candidate"],)).fetchone(),
                             ("shortlisted",))
            with self.assertRaises(psycopg.errors.CheckViolation), conn.transaction():
                conn.execute("update hirewise.interview_evaluation_entries set notes = '' where score is null")

    def test_invalid_entries_and_stale_revisions_do_not_freeze(self):
        booking, _, route, _ = self.ready()
        current = self.get(route)
        for field, value, code in (
            ("expected_interview_version", current["interview_version"] + 1, "stale_interview"),
            ("expected_assignment_revision", 2, "stale_assignment"),
            ("expected_preparation_revision", 0, "stale_preparation"),
            ("expected_evaluation_revision", 1, "stale_evaluation"),
            ("materials_version_id", str(uuid4()), "stale_preparation"),
        ):
            with self.subTest(field=field):
                error = self.request("PUT", route, self.body(current, **{field: value}), actor="interviewer", status=409)
                self.assertEqual(error["code"], code)
        for invalid in (True, 0.0, "0", -1, 6):
            payload = self.body(current)
            payload["entries"][0]["score"] = invalid
            self.request("PUT", route, payload, actor="interviewer", status=422)
        for change in ("duplicate", "foreign", "missing"):
            with self.subTest(change=change):
                payload = self.body(current)
                first, second = payload["entries"]
                if change == "duplicate":
                    second["criterion_id"] = first["criterion_id"]
                elif change == "foreign":
                    second["criterion_id"] = str(uuid4())
                else:
                    payload["entries"].pop()
                error = self.request("PUT", route, payload, actor="interviewer", status=422)
                self.assertEqual(error["code"], "invalid_entries")
        for score in range(6):
            with self.subTest(score_without_notes=score):
                payload = self.body(current)
                first = payload["entries"][0]
                first.update(score=score, notes=" \t\n ")
                error = self.request("PUT", route, payload, actor="interviewer", status=422)
                self.assertEqual(error["code"], "invalid_entries")
                self.assertEqual(error["issues"], [
                    {"criterion_id": first["criterion_id"], "field": "notes", "code": "notes_required"},
                ])
        self.assertIsNone(self.get(route)["evaluation"])
        with self.connect() as conn:
            self.assertIsNone(conn.execute("select 1 from hirewise.interview_preparation_freezes where interview_id = %s",
                                           (booking["id"],)).fetchone())

    def test_reassignment_and_return_never_restore_drafts(self):
        booking, path, route, _ = self.ready()
        current = self.get(route)
        original = self.request("PUT", route, self.body(current), actor="interviewer")["evaluation"]
        changed = self.request("POST", path + "/reschedule", {
            "expected_version": booking["version"], **self.fixture.booking(minutes=60, interviewer="other-interviewer"),
        })
        self.request("GET", route, actor="interviewer", status=404)
        self.request("PUT", route, self.body(current), actor="interviewer", status=404)
        replacement = self.get(route, actor="other-interviewer")
        self.assertEqual(replacement["assignment_revision"], 2)
        self.assertIsNone(replacement["evaluation"])
        second = self.request("PUT", route, self.body(replacement), actor="other-interviewer")["evaluation"]
        self.assertNotEqual(original["id"], second["id"])
        returned = self.request("POST", path + "/reschedule", {
            "expected_version": changed["version"], **self.fixture.booking(minutes=120),
        })
        current = self.get(route)
        self.assertEqual(current["assignment_revision"], 3)
        self.assertIsNone(current["evaluation"])
        self.assertEqual(self.request("PUT", route, self.body(current, expected_assignment_revision=1),
                                      actor="interviewer", status=409)["code"], "stale_assignment")
        saved = self.request("PUT", route, self.body(current), actor="interviewer")
        self.request("POST", path + "/reschedule", {
            "expected_version": returned["version"], **self.fixture.booking(minutes=180),
        })
        self.assertEqual(self.get(route)["evaluation"], saved["evaluation"])
        self.assertEqual(self.get(route)["assignment_revision"], 3)
        with self.connect() as conn:
            self.assertEqual(conn.execute("""
                select assignment_revision from hirewise.interview_evaluation_drafts order by assignment_revision
            """).fetchall(), [(1,), (2,), (3,)])

    def test_deactivation_and_cancellation_remove_sensitive_contents(self):
        booking, path, route, _ = self.ready()
        current = self.get(route)
        self.request("PUT", route, self.body(current), actor="interviewer")
        with self.connect() as conn:
            conn.execute("update hirewise.staff_account_directory set deactivated_at = now() where user_id = %s",
                         (self.fixture.users["interviewer"],))
        self.request("GET", route, actor="interviewer", status=404)
        self.request("PUT", route, self.body(current), actor="interviewer", status=404)
        with self.connect() as conn:
            conn.execute("update hirewise.staff_account_directory set deactivated_at = null where user_id = %s",
                         (self.fixture.users["interviewer"],))
        cancelled = self.request("POST", path + "/cancel",
                                 {"expected_version": booking["version"], "reason": "Panel unavailable."})
        after = self.get(route)
        self.assertEqual(after["materials_state"], "unavailable")
        self.assertIsNone(after["materials"])
        self.assertIsNone(after["follow_ups"])
        self.assertIsNone(after["evaluation"])
        self.assertIsNone(after["interview"]["meeting_url"])
        self.request("PUT", route, self.body(current, expected_interview_version=cancelled["version"],
                                             expected_evaluation_revision=1), actor="interviewer", status=409)

    def test_withdrawal_redacts_released_followups_from_submitted_evaluation(self):
        booking, path, route = self.book()
        approved = self.approve(self.rubric())
        url = self.fixture.candidate_path().removesuffix("/interviews") + "/interview-ai-consent"
        consent = {"notice_version": INTERVIEW_NOTICE}
        self.request("PUT", url, {**consent, "expected_revision": 0, "choice": "accepted"}, actor="candidate")
        fields = {"materials_version_id": approved["id"], "expected_revision": 0, "expected_preparation_revision": 0}
        questions = [Question(id=uuid4(), text="What did you observe in the logs?",
                              criterion_ids=[approved["criteria"][0]["id"]])]
        with patch.object(preparation, "generate_follow_ups", return_value=(questions, "synthetic")):
            self.request("POST", path + "/follow-ups/generate", {**fields, "job_related_facts": ["Checked logs."]})
        follow = self.request("POST", path + "/follow-ups/approve", {**fields, "expected_revision": 1})["latest_approval"]
        self.request("POST", path + "/materials/release", self.release_fields(
            booking, approved, follow_up_version_id=follow["id"],
        ))
        current = self.get(route)
        self.assertEqual(current["follow_ups"]["questions"], follow["questions"])
        saved = self.save_complete(route)
        self.assertEqual(saved["evaluation"]["follow_up_version_id"], follow["id"])
        self.recorded_start(booking)
        receipt = self.submit(route, self.submission_body(saved))
        self.assertEqual(self.get(path + "/evaluation", actor="recruiter")["follow_ups"]["version_id"], follow["id"])
        self.request("PUT", url, {**consent, "expected_revision": 1, "choice": "declined"}, actor="candidate")
        after = self.get(route)
        self.assertIsNone(after["follow_ups"])
        self.assertIsNone(after["evaluation"]["follow_up_version_id"])
        self.assertEqual(after["evaluation"]["entries"], saved["evaluation"]["entries"])
        review = self.get(path + "/evaluation", actor="recruiter")
        self.assertIsNone(review["follow_ups"])
        self.assertIsNone(review["evaluation"]["follow_up_version_id"])
        self.assertEqual(review["submission"], receipt)
        with self.connect() as conn:
            self.assertEqual(str(conn.execute("""
                select follow_up_version_id from hirewise.interview_material_releases
            """).fetchone()[0]), follow["id"])
        self.request("PUT", url, {**consent, "expected_revision": 2, "choice": "accepted"}, actor="candidate")
        self.assertIsNone(self.get(route)["follow_ups"])

    def test_failed_first_insert_rolls_back_freeze(self):
        booking, path, route, _ = self.ready()
        payload = self.body(self.get(route))
        with self.connect() as conn:
            conn.execute("""
                create function hirewise.fail_synthetic_evaluation_entry() returns trigger language plpgsql as $$
                begin raise exception 'Synthetic entry failure' using errcode = '23514'; end;
                $$;
                create trigger fail_synthetic_evaluation_entry before insert on hirewise.interview_evaluation_entries
                    for each row execute function hirewise.fail_synthetic_evaluation_entry();
            """)
        try:
            self.request("PUT", route, payload, actor="interviewer", status=503)
        finally:
            with self.connect() as conn:
                conn.execute("drop trigger fail_synthetic_evaluation_entry on hirewise.interview_evaluation_entries")
                conn.execute("drop function hirewise.fail_synthetic_evaluation_entry()")
        self.assertIsNone(self.get(route)["evaluation"])
        with self.connect() as conn:
            self.assertEqual(conn.execute("select count(*) from hirewise.interview_preparation_freezes").fetchone(), (0,))
        replacement = self.rubric()
        approved = self.approve(replacement, 1)
        self.request("POST", path + "/materials/release", self.release_fields(
            booking, approved, 1, reason="Replace materials after the failed save.",
        ))
        next_workspace = self.get(route)
        self.request("PUT", route, self.body(next_workspace, entries=payload["entries"]), actor="interviewer", status=422)
        self.request("PUT", route, self.body(next_workspace), actor="interviewer")

    def race(self, *requests):
        barrier = Barrier(len(requests), timeout=5)

        def send(item):
            method, path, body, actor = item
            barrier.wait()
            return self.client.request(method, path, json=body, headers={"Authorization": f"Bearer {actor}"}).status_code

        with ThreadPoolExecutor(max_workers=len(requests)) as pool:
            return list(pool.map(send, requests))

    def test_two_first_saves_serialize(self):
        _, _, route, _ = self.ready()
        request = ("PUT", route, self.body(self.get(route)), "interviewer")
        self.assertEqual(sorted(self.race(request, request)), [200, 409])
        self.assertEqual(self.get(route)["evaluation"]["revision"], 1)
        with self.connect() as conn:
            self.assertEqual(conn.execute("select count(*) from hirewise.interview_evaluation_drafts").fetchone(), (1,))

    def test_first_save_and_release_replacement_serialize(self):
        booking, path, route, first = self.ready()
        current = self.get(route)
        second = self.approve(self.rubric(), 1)
        attempts = self.race(
            ("PUT", route, self.body(current), "interviewer"),
            ("POST", path + "/materials/release", self.release_fields(booking, second, 1, reason="Use the new rubric."),
             "recruiter"),
        )
        self.assertEqual(sorted(attempts), [200, 409])
        after = self.get(route)
        if attempts[0] == 200:
            self.assertEqual(after["evaluation"]["materials_version_id"], first["id"])
            self.assertEqual(after["preparation_revision"], 1)
        else:
            self.assertIsNone(after["evaluation"])
            self.assertEqual(after["materials"]["id"], second["id"])
            self.assertEqual(after["preparation_revision"], 2)

    def test_evaluation_tables_have_rls_and_no_direct_client_grants(self):
        tables = (
            "interview_assignment_versions", "interview_evaluation_drafts",
            "interview_evaluation_revisions", "interview_evaluation_entries", "interview_evaluation_submissions",
        )
        with self.connect() as conn:
            grants = conn.execute("""
                select c.relname, c.relrowsecurity,
                       has_table_privilege('anon', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'),
                       has_table_privilege('authenticated', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                from pg_class c join pg_namespace n on n.oid = c.relnamespace
                where n.nspname = 'hirewise' and c.relname = any(%s)
            """, (list(tables),)).fetchall()
            self.assertEqual({name for name, *_ in grants}, set(tables))
            self.assertTrue(all(flags == [True, False, False] for _, *flags in grants))
            for role in ("anon", "authenticated"):
                with self.assertRaises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                    conn.execute(psycopg.sql.SQL("set local role {}").format(psycopg.sql.Identifier(role)))
                    conn.execute("select * from hirewise.interview_evaluation_drafts")


    def recorded_start(self, booking):
        with self.connect() as conn:
            conn.execute("""
                update hirewise.interviews set starts_at = now() - interval '1 hour',
                    ends_at = now() - interval '30 minutes'
                where id = %s
            """, (booking["id"],))

    def save_complete(self, route, *, actor="interviewer"):
        body = self.body(self.get(route, actor=actor))
        body["entries"][1].update(score=5, notes="Explained the trade-off and verified the outcome.")
        return self.request("PUT", route, body, actor=actor)

    def submission_body(self, workspace, **overrides):
        return {key: value for key, value in self.body(workspace, assessment_confirmed=True, **overrides).items()
                if key != "entries"}

    def submit(self, route, body, *, actor="interviewer", status=200):
        return self.request("POST", route + "/submit", body, actor=actor, status=status)

    def test_submits_exact_saved_revision_and_recruiter_reviews_pinned_materials(self):
        booking, path, route, approved = self.ready()
        review_path = path + "/evaluation"
        self.assertIsNone(self.get(review_path, actor="recruiter"))
        saved = self.save_complete(route)
        self.assertIsNone(self.get(review_path, actor="recruiter"))
        self.approve(self.rubric(), 1)
        self.recorded_start(booking)
        before = self.get(route)
        self.assertTrue(before["permissions"]["can_submit"])
        body = self.submission_body(before)

        untouched = (
            "select * from hirewise.applications",
            "select * from hirewise.application_stage_history",
            "select * from hirewise.application_cv_matches",
            "select * from hirewise.interviews",
            "select * from hirewise.interview_audit",
            "select * from hirewise.interview_notification_outbox",
        )
        with self.connect() as conn:
            (criteria_id,) = conn.execute("""
                insert into hirewise.vacancy_criteria_versions
                    (vacancy_id, version, draft_id, draft_revision, criteria, approved_by)
                values (%s, 1, %s, 1, %s, %s) returning id
            """, (self.fixture.vacancies["engineering"], uuid4(), Jsonb(SYNTHETIC_CRITERIA),
                  self.fixture.users["recruiter"])).fetchone()
            conn.execute("""
                insert into hirewise.application_cv_matches
                    (application_id, cv_revision, criteria_version_id, scorer_version, result)
                values (%s, %s, %s, %s, %s)
            """, (self.fixture.applications["engineering", "candidate"], uuid4(), criteria_id,
                  WEIGHTED_SCORER_VERSION, Jsonb({"score": 70.25})))
            rows_before = [conn.execute(sql).fetchall() for sql in untouched]
        receipt = self.submit(route, body)
        self.assertTrue(receipt["assessment_confirmed"])
        self.assertEqual(receipt["interview_version"], booking["version"])
        self.assertEqual(receipt["submitted_by"], str(self.fixture.users["interviewer"]))
        self.assertEqual(receipt["evaluation_revision"], saved["evaluation"]["revision"])
        self.assertEqual(receipt["evaluation_id"], saved["evaluation"]["id"])
        self.assertEqual(receipt["materials_version_id"], approved["id"])
        self.assertEqual(self.submit(route, body), receipt)
        self.assertEqual(self.submit(route, {**body, "expected_evaluation_revision": 2}, status=409)["code"],
                         "already_submitted")
        self.assertEqual(self.request("PUT", route, self.body(before), actor="interviewer", status=409)["code"],
                         "already_submitted")

        after = self.get(route)
        self.assertFalse(after["permissions"]["can_save"])
        self.assertFalse(after["permissions"]["can_submit"])
        completed = after["evaluation"]
        self.assertEqual(completed["state"], "submitted")
        self.assertEqual(completed["entries"], saved["evaluation"]["entries"])
        self.assertEqual([entry["score"] for entry in completed["entries"]], [0, 5])
        review = self.get(review_path, actor="recruiter")
        self.assertEqual(review["submission"], receipt)
        self.assertEqual(review["evaluation"], completed)
        self.assertEqual(review["materials"], before["materials"])
        self.assertEqual(review["materials"]["rubric_version_id"], approved["rubric_version_id"])
        with self.connect() as conn:
            self.assertEqual([conn.execute(sql).fetchall() for sql in untouched], rows_before)
            self.assertEqual(conn.execute("select count(*) from hirewise.interview_evaluation_submissions").fetchone(), (1,))

    def test_submission_requires_invitation_start_complete_scores_notes_and_confirmation(self):
        booking, _, route, _ = self.ready()
        saved = self.save_complete(route)
        body = self.submission_body(saved)
        self.assertEqual(self.submit(route, body, status=409)["code"], "interview_not_started")
        self.recorded_start(booking)
        self.assertEqual(self.submit(route, {**body, "assessment_confirmed": False}, status=422)["code"],
                         "confirmation_required")
        self.submit(route, {key: value for key, value in body.items() if key != "assessment_confirmed"}, status=422)
        self.submit(route, {**body, "assessment_confirmed": "true"}, status=422)
        self.submit(route, {**body, "entries": saved["evaluation"]["entries"]}, status=422)
        no_notes = self.body(saved)
        no_notes["entries"][0]["notes"] = "  "
        self.request("PUT", route, no_notes, actor="interviewer", status=422)
        incomplete = self.request("PUT", route, self.body(saved), actor="interviewer")
        self.assertFalse(incomplete["permissions"]["can_submit"])
        self.assertEqual(self.submit(route, self.submission_body(incomplete), status=409)["code"],
                         "incomplete_evaluation")
        with self.connect() as conn:
            self.assertEqual(conn.execute("select count(*) from hirewise.interview_evaluation_submissions").fetchone(), (0,))
            self.assertEqual(conn.execute("""
                select score from hirewise.interview_evaluation_entries where revision = 2 order by score nulls last
            """).fetchall(), [(0,), (None,)])

    def test_submission_rejects_every_stale_revision_and_foreign_materials(self):
        booking, _, route, _ = self.ready()
        self.recorded_start(booking)
        draft = self.get(route)
        self.assertEqual(self.submit(route, self.submission_body(draft), status=409)["code"], "incomplete_evaluation")
        saved = self.save_complete(route)
        body = self.submission_body(saved)
        for field, value, code in (
            ("expected_interview_version", body["expected_interview_version"] + 1, "stale_interview"),
            ("expected_assignment_revision", body["expected_assignment_revision"] + 1, "stale_assignment"),
            ("expected_preparation_revision", body["expected_preparation_revision"] + 1, "stale_preparation"),
            ("expected_evaluation_revision", body["expected_evaluation_revision"] + 1, "stale_evaluation"),
            ("materials_version_id", str(uuid4()), "stale_preparation"),
        ):
            with self.subTest(field=field):
                self.assertEqual(self.submit(route, {**body, field: value}, status=409)["code"], code)
        self.submit(route, body)

    def test_submission_and_review_require_current_role_and_assignment(self):
        booking, path, route, _ = self.ready()
        self.recorded_start(booking)
        body = self.submission_body(self.save_complete(route))
        for actor, status in [(None, 401), ("other-interviewer", 404), ("recruiter", 404), ("candidate", 404)]:
            self.submit(route, body, actor=actor, status=status)
        with self.connect() as conn:
            conn.execute("update hirewise.staff_account_directory set deactivated_at = now() where user_id = %s",
                         (self.fixture.users["interviewer"],))
        self.submit(route, body, status=404)
        with self.connect() as conn:
            conn.execute("update hirewise.staff_account_directory set deactivated_at = null where user_id = %s",
                         (self.fixture.users["interviewer"],))
        self.submit(route, body)

        for actor, status in [(None, 401), ("outside-recruiter", 404), ("interviewer", 403), ("candidate", 403)]:
            self.request("GET", path + "/evaluation", actor=actor, status=status)
        foreign_application = self.fixture.applications["design", "candidate"]
        wrong_path = path.replace(str(self.fixture.applications["engineering", "candidate"]), str(foreign_application))
        self.request("GET", wrong_path + "/evaluation", status=404)
        with self.connect() as conn:
            conn.execute("update hirewise.applications set status = 'rejected' where id = %s",
                         (self.fixture.applications["engineering", "candidate"],))
        self.assertIsNone(self.get(route)["evaluation"])
        self.assertEqual(self.get(path + "/evaluation", actor="recruiter")["evaluation"]["state"], "submitted")
        with self.connect() as conn:
            conn.execute("delete from hirewise.recruiter_vacancy_assignments where recruiter_id = %s",
                         (self.fixture.users["recruiter"],))
        self.request("GET", path + "/evaluation", status=404)

    def test_concurrent_retries_create_one_submission_and_lock_saved_revision(self):
        booking, _, route, _ = self.ready()
        self.recorded_start(booking)
        saved = self.save_complete(route)
        body = self.submission_body(saved)
        request = ("POST", route + "/submit", body, "interviewer")
        self.assertEqual(self.race(request, request), [200, 200])
        receipt = self.submit(route, body)
        with self.connect() as conn:
            self.assertEqual(conn.execute("""
                select evaluation_id, evaluation_revision from hirewise.interview_evaluation_submissions
            """).fetchall(), [(UUID(receipt["evaluation_id"]), receipt["evaluation_revision"])])

    def test_submit_and_draft_save_serialize_on_the_booking(self):
        booking, _, route, _ = self.ready()
        self.recorded_start(booking)
        saved = self.save_complete(route)
        payload = self.body(saved, entries=saved["evaluation"]["entries"])
        payload["entries"][0]["notes"] = "Different evidence."
        accepted, edited = self.race(
            ("POST", route + "/submit", self.submission_body(saved), "interviewer"),
            ("PUT", route, payload, "interviewer"),
        )
        self.assertEqual(sorted((accepted, edited)), [200, 409])
        current = self.get(route)["evaluation"]
        self.assertEqual((current["revision"], current["state"]), (1, "submitted") if accepted == 200 else (2, "draft"))

    def test_reassignment_cannot_submit_an_earlier_assignments_draft(self):
        booking, path, route, _ = self.ready()
        body = self.submission_body(self.save_complete(route))
        submitted, reassigned = self.race(
            ("POST", route + "/submit", body, "interviewer"),
            ("POST", path + "/reschedule", {
                "expected_version": booking["version"], **self.fixture.booking(minutes=60, interviewer="other-interviewer"),
            }, "recruiter"),
        )
        self.assertIn(submitted, (404, 409))
        self.assertEqual(reassigned, 200)
        self.submit(route, body, status=404)
        self.assertIsNone(self.get(route, actor="other-interviewer")["evaluation"])
        saved = self.save_complete(route, actor="other-interviewer")
        self.recorded_start(booking)
        receipt = self.submit(route, self.submission_body(saved), actor="other-interviewer")
        self.assertEqual(receipt["assignment_revision"], 2)
        self.assertEqual(receipt["evaluation_id"], saved["evaluation"]["id"])
        # Force an out-of-band assignment change to exercise historical access rules.
        with self.connect() as conn:
            conn.execute("update hirewise.interviews set interviewer_id = %s, version = version + 1 where id = %s",
                         (self.fixture.users["interviewer"], booking["id"]))
        self.submit(route, self.submission_body(saved), actor="other-interviewer", status=404)
        self.assertIsNone(self.get(route)["evaluation"])
        self.assertFalse(self.get(route)["permissions"]["can_save"])
        self.assertEqual(self.get(path + "/evaluation", actor="recruiter")["submission"], receipt)

    def test_database_rejects_updates_deletes_appends_and_duplicate_records_after_submission(self):
        booking, _, route, _ = self.ready()
        self.recorded_start(booking)
        saved = self.save_complete(route)
        receipt = self.submit(route, self.submission_body(saved))
        with self.connect() as conn:
            changes = (
                ("update hirewise.interview_evaluation_submissions set submitted_at = now()", ()),
                ("delete from hirewise.interview_evaluation_submissions", ()),
                ("delete from hirewise.interview_evaluation_entries", ()),
                ("update hirewise.interview_evaluation_entries set notes = 'Changed notes'", ()),
                ("""insert into hirewise.interview_evaluation_revisions (evaluation_id, revision)
                    values (%s, 2)""", (receipt["evaluation_id"],)),
                ("""insert into hirewise.interview_evaluation_entries (evaluation_id, revision, criterion_id, score, notes)
                    values (%s, 1, %s, 0, 'Appended evidence')""", (receipt["evaluation_id"], uuid4())),
                ("""insert into hirewise.interview_evaluation_submissions
                    select * from hirewise.interview_evaluation_submissions""", ()),
            )
            for sql, args in changes:
                with self.subTest(sql=sql), self.assertRaises(psycopg.IntegrityError), conn.transaction():
                    conn.execute(sql, args)
        self.assertEqual(self.get(route)["evaluation"]["entries"], saved["evaluation"]["entries"])
