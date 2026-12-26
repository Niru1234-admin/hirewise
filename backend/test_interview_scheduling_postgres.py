from concurrent.futures import ThreadPoolExecutor
import os
from threading import Barrier, Event
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import psycopg

import account
import interview_scheduling as scheduling
import staff
from interview_notifications import DeliveryError, deliver_one
from interview_test_support import FakeEmailProvider, SchedulingFixture, isolated_database

DSN = os.getenv("INTERVIEW_TEST_DATABASE_URL")
INTERVIEWER = "/api/staff/interviewer/interviews"


@skipUnless(DSN, "INTERVIEW_TEST_DATABASE_URL is required for PostgreSQL integration tests")
class InterviewSchedulingPostgresTests(TestCase):
    @classmethod
    def setUpClass(cls):
        database = isolated_database(DSN)
        cls.dsn = database.__enter__()
        cls.addClassCleanup(database.__exit__, None, None, None)

    def connect(self):
        return psycopg.connect(self.dsn, connect_timeout=5)

    def read(self, query, params=()):
        with self.connect() as connection:
            return connection.execute(query, params).fetchall()

    def execute(self, query, params=()):
        with self.connect() as connection:
            connection.execute(query, params)

    def setUp(self):
        with self.connect() as connection:
            connection.execute("truncate auth.users, hirewise.vacancies cascade")
            self.fixture = SchedulingFixture(connection)
        app = FastAPI()
        app.include_router(scheduling.router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        for patcher in (
            patch.object(staff, "db_connection", self.connect),
            patch.object(scheduling, "db_connection", self.connect),
            patch.object(account.httpx, "get", side_effect=self.fixture.fake_auth),
            patch.dict(os.environ, {"SUPABASE_URL": "http://127.0.0.1:1", "SUPABASE_PUBLISHABLE_KEY": "synthetic"}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.path = self.fixture.recruiter_path()

    def request(self, method, path, *, actor="recruiter", data=None):
        headers = {"Authorization": f"Bearer {actor}"} if actor else {}
        return self.client.request(method, path, headers=headers, json=data)

    def schedule(self, *, vacancy="engineering", name="candidate", round_number=1, plan_version=1, **booking):
        return self.request(
            "POST", self.fixture.recruiter_path(vacancy, name),
            data=self.fixture.booking(round_number=round_number, plan_version=plan_version, **booking),
        )

    def create_interview(self):
        response = self.schedule()
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def change(self, current, action, **values):
        return self.request(
            "POST", f"{self.path}/{current['id']}/{action}",
            data={"expected_version": current["version"], **values},
        )

    def invite(self, current):
        response = self.change(current, "invite")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def events(self):
        return self.read("select version, kind, state, attempts from hirewise.interview_notification_outbox order by version")

    def test_scrum_222_candidate_ownership_and_publication(self):
        candidate_path = self.fixture.candidate_path()
        current = self.create_interview()
        self.assertEqual(self.request("GET", candidate_path, actor="candidate").json(), [])
        self.assertEqual(self.request("GET", candidate_path, actor="other").status_code, 404)
        self.assertEqual(self.request("GET", candidate_path, actor=None).status_code, 401)
        self.invite(current)
        response = self.request("GET", candidate_path, actor="candidate")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        (invitation,) = response.json()
        self.assertEqual(invitation["status"], "invited")
        self.assertEqual(invitation["meeting_url"], "https://meet.google.com/abc-defg-hij")
        self.assertEqual(invitation["starts_at"], current["starts_at"])
        self.assertNotIn("interviewer_id", invitation)
        self.assertNotIn("notification_status", invitation)

    def test_scrum_223_role_assignment_stage_active_interviewer_and_plan(self):
        for actor, status in [(None, 401), ("invalid", 401), ("candidate", 403), ("outside-recruiter", 404)]:
            with self.subTest(actor=actor):
                self.assertEqual(self.request("GET", self.path, actor=actor).status_code, status)
        self.assertEqual(self.schedule(name="other").status_code, 409)
        self.assertEqual(self.schedule(interviewer="inactive").status_code, 409)
        self.assertEqual(self.schedule(round_number=3).status_code, 422)
        self.assertEqual(self.schedule(plan_version=2).status_code, 409)
        current = self.create_interview()
        with self.connect() as connection:
            self.fixture.seed_plan(connection, self.fixture.vacancies["engineering"], 2)
        self.assertEqual(self.schedule(plan_version=1, round_number=2, minutes=60).status_code, 409)
        self.assertEqual(self.schedule(plan_version=2, minutes=60).status_code, 409)
        next_round = self.schedule(plan_version=2, round_number=2, minutes=60)
        self.assertEqual(next_round.status_code, 201, next_round.text)
        self.assertEqual(next_round.json()["round_kind"], "practical_assessment")
        data = self.request("GET", self.path).json()
        (original, practical) = data["interviews"]
        self.assertEqual(original["round_title"], current["round_title"])
        self.assertEqual(original["plan_version"], 1)
        self.assertEqual(practical["plan_version"], 2)
        self.assertEqual(data["plan_version"], 2)

    def competing_bookings(self, first_booking, second_booking):
        gate = Barrier(2)

        def book(booking):
            gate.wait(timeout=5)
            return self.schedule(**booking)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(book, first_booking)
            second = pool.submit(book, second_booking)
            responses = (first.result(timeout=20), second.result(timeout=20))
        self.assertEqual(sorted(response.status_code for response in responses), [201, 409])

    def test_scrum_223_concurrent_interviewer_overlap(self):
        self.competing_bookings({}, {"vacancy": "design", "name": "other"})
        self.assertEqual(self.read("select count(*) from hirewise.interview_audit"), [(1,)])
        self.assertEqual(self.events(), [])

    def test_scrum_223_concurrent_candidate_overlap_across_vacancies(self):
        self.competing_bookings({}, {"vacancy": "design", "interviewer": "other-interviewer"})
        self.assertEqual(self.read("select count(*) from hirewise.interviews"), [(1,)])

    def test_scrum_223_concurrent_same_round_has_one_winner(self):
        self.competing_bookings({}, {"minutes": 60, "interviewer": "other-interviewer"})
        self.assertEqual(self.read("select count(*) from hirewise.interviews"), [(1,)])

    def test_scrum_223_candidate_overlap_across_vacancies_and_adjacent_intervals(self):
        self.create_interview()
        self.assertEqual(self.schedule(vacancy="design", interviewer="other-interviewer", minutes=1).status_code, 409)
        adjacent = self.schedule(vacancy="design", minutes=30)
        self.assertEqual(adjacent.status_code, 201, adjacent.text)

    def test_scrum_224_invitation_retry_and_immutable_notice(self):
        current = self.create_interview()
        invited = self.invite(current)
        self.assertEqual(invited["notification_status"], "pending")
        self.assertEqual(self.change(current, "invite").status_code, 409)
        self.assertEqual(self.change(invited, "invite").status_code, 409)
        fake = FakeEmailProvider()
        fake.failure = DeliveryError(retryable=True)
        with self.assertLogs("interview_notifications", "WARNING") as logs:
            self.assertTrue(deliver_one(fake, connect=self.connect))
        self.assertNotIn(self.fixture.email("candidate"), str(logs.output))
        self.assertEqual(self.events(), [(2, "invite", "pending", 1)])
        self.assertFalse(deliver_one(fake, connect=self.connect))
        self.execute("update hirewise.interview_notification_outbox set available_at = now()")
        fake.failure = None
        self.assertTrue(deliver_one(fake, connect=self.connect))
        self.assertFalse(deliver_one(fake, connect=self.connect))
        self.assertEqual(fake.calls, [fake.calls[0], fake.calls[0]])
        (delivery,) = fake.delivered.values()
        self.assertEqual(delivery["recipient"], self.fixture.email("candidate"))
        self.assertIn("Round 1: Technical conversation", delivery["message"])
        self.assertIn("UTC", delivery["message"])
        self.assertIn("https://meet.google.com/abc-defg-hij", delivery["message"])
        self.assertEqual(self.events(), [(2, "invite", "sent", 2)])

    def test_scrum_224_worker_claim_is_exclusive(self):
        self.invite(self.create_interview())
        claimed, released = Event(), Event()
        fake = FakeEmailProvider()

        class BlockingProvider:
            def send(self, **kwargs):
                claimed.set()
                if not released.wait(timeout=10):
                    raise TimeoutError("Test email release did not arrive")
                fake.send(**kwargs)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(deliver_one, BlockingProvider(), connect=self.connect)
            try:
                self.assertTrue(claimed.wait(timeout=5))
                second = pool.submit(deliver_one, fake, connect=self.connect)
                self.assertFalse(second.result(timeout=5))
            finally:
                released.set()
            self.assertTrue(first.result(timeout=5))
        self.assertEqual(len(fake.delivered), 1)

    def test_scrum_225_reschedule_versions_conflict_and_reassignment(self):
        current = self.invite(self.create_interview())
        self.assertEqual(self.schedule(vacancy="design", name="other", minutes=60).status_code, 201)
        conflict = self.change(current, "reschedule", **self.fixture.booking(minutes=60))
        self.assertEqual(conflict.status_code, 409, conflict.text)
        unchanged = self.request("GET", self.fixture.candidate_path(), actor="candidate").json()[0]
        self.assertEqual(unchanged["starts_at"], current["starts_at"])
        self.assertEqual(self.events(), [(2, "invite", "pending", 0)])
        updated = self.change(current, "reschedule", **self.fixture.booking(minutes=60, interviewer="other-interviewer"))
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["version"], 3)
        self.assertEqual(self.change(current, "cancel", reason="Stale version").status_code, 409)
        self.assertEqual(self.events(), [(2, "invite", "pending", 0), (3, "reschedule", "pending", 0)])
        visible = self.request("GET", self.fixture.candidate_path(), actor="candidate").json()[0]
        self.assertEqual(visible["starts_at"], updated.json()["starts_at"])
        self.assertEqual(
            [item["id"] for item in self.request("GET", INTERVIEWER, actor="other-interviewer").json()],
            [current["id"]],
        )
        self.assertNotIn(current["id"], [item["id"] for item in self.request("GET", INTERVIEWER, actor="interviewer").json()])

    def test_scrum_225_unsent_booking_can_move_without_publishing(self):
        current = self.create_interview()
        response = self.change(current, "reschedule", **self.fixture.booking(minutes=60))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "scheduled")
        self.assertEqual(self.events(), [])
        self.assertEqual(self.request("GET", self.fixture.candidate_path(), actor="candidate").json(), [])

    def test_scrum_226_cancellation_frees_slot_and_preserves_event_order(self):
        current = self.invite(self.create_interview())
        cancelled = self.change(current, "cancel", reason="The panel is unavailable.")
        self.assertEqual(cancelled.status_code, 200, cancelled.text)
        result = cancelled.json()
        self.assertEqual(result["status"], "cancelled")
        self.assertIsNone(result["meeting_url"])
        self.assertEqual(self.change(result, "invite").status_code, 409)
        self.assertEqual(self.schedule().status_code, 201)
        candidate_items = self.request("GET", self.fixture.candidate_path(), actor="candidate").json()
        self.assertEqual([item["status"] for item in candidate_items], ["cancelled"])
        self.assertEqual(candidate_items[0]["cancellation_reason"], "The panel is unavailable.")
        self.execute("""update hirewise.interview_notification_outbox
                        set available_at = now() - interval '1 minute' where kind = 'cancel'""")
        fake = FakeEmailProvider()
        self.assertTrue(deliver_one(fake, connect=self.connect))
        self.assertTrue(deliver_one(fake, connect=self.connect))
        invite, cancel = fake.delivered.values()
        self.assertIn("invitation", invite["subject"])
        self.assertIn("cancelled", cancel["subject"])
        self.assertNotIn("meet.google.com", cancel["message"])
        self.assertEqual(self.read("select count(*) from hirewise.interview_audit"), [(4,)])

    def test_scrum_226_unpublished_cancellation_and_terminal_delivery_failure(self):
        current = self.create_interview()
        self.assertEqual(self.change(current, "cancel", reason="Unpublished booking").status_code, 200)
        self.assertEqual(self.events(), [])
        self.assertEqual(self.request("GET", self.fixture.candidate_path(), actor="candidate").json(), [])
        invited = self.invite(self.create_interview())
        fake = FakeEmailProvider()
        fake.failure = DeliveryError(retryable=False)
        self.assertTrue(deliver_one(fake, connect=self.connect))
        self.assertEqual(self.events(), [(invited["version"], "invite", "failed", 1)])
        self.assertFalse(deliver_one(fake, connect=self.connect))

    def test_scrum_257_only_active_assigned_interviewers_see_details(self):
        current = self.create_interview()
        for actor in ("inactive", "candidate", "recruiter"):
            self.assertEqual(self.request("GET", INTERVIEWER, actor=actor).status_code, 403)
        self.assertEqual(self.request("GET", INTERVIEWER, actor="other-interviewer").json(), [])
        (assigned,) = self.request("GET", INTERVIEWER, actor="interviewer").json()
        self.assertEqual(assigned["candidate_name"], "Candidate Example")
        self.assertEqual(assigned["meeting_url"], current["meeting_url"])
        self.assertEqual(assigned["status"], "scheduled")
        self.assertEqual(self.change(current, "cancel", reason="No longer needed.").status_code, 200)
        (cancelled,) = self.request("GET", INTERVIEWER, actor="interviewer").json()
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertIsNone(cancelled["meeting_url"])

    def test_sec_01_role_privileges_and_rls(self):
        tables = ("interviews", "interview_audit", "interview_notification_outbox")
        for table in tables:
            target = f"hirewise.{table}"
            with self.subTest(table=table):
                self.assertEqual(self.read("select relrowsecurity from pg_class where oid = %s::regclass", (target,)), [(True,)])
                for role in ("authenticated", "anon"):
                    for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                        self.assertEqual(
                            self.read("select has_table_privilege(%s, %s, %s)", (role, target, privilege)), [(False,)],
                        )
        self.assertEqual(self.read("select extname from pg_extension where extname = 'btree_gist'"), [("btree_gist",)])
        with self.connect() as connection, connection.transaction():
            connection.execute("set local role authenticated")
            with self.assertRaises(psycopg.errors.InsufficientPrivilege), connection.transaction():
                connection.execute("select * from hirewise.interviews").fetchall()

    def test_sec_02_input_validation_and_safe_error_responses(self):
        for link in (
            "http://meet.google.com/abc-defg-hij", "https://example.test/join",
            "https://meet.google.com.example.test/abc-defg-hij", "https://127.0.0.1/room",
            "https://accounts@meet.google.com/abc-defg-hij", "javascript:unsafe",
        ):
            with self.subTest(link=link):
                rejected = self.schedule(meeting_url=link)
                self.assertEqual(rejected.status_code, 422)
                self.assertNotIn(link, rejected.text)
        self.assertEqual(self.schedule(meeting_url=None).status_code, 422)
        self.assertEqual(self.schedule(location="Building A").status_code, 422)
        self.assertEqual(self.schedule(starts_at="2027-01-01T09:00").status_code, 422)
        self.assertEqual(self.schedule(meeting_url=None, location="Building A").status_code, 201)
        unreachable = psycopg.OperationalError("private database details")
        with patch.object(scheduling, "db_connection", side_effect=unreachable):
            response = self.request("GET", self.path)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private database details", response.text)
        self.assertEqual(response.headers["cache-control"], "private, no-store")

    def test_sec_03_outbox_failure_rolls_back_state_and_audit(self):
        current = self.create_interview()
        self.execute("alter table hirewise.interview_notification_outbox add constraint test_reject_outbox check (false)")
        try:
            response = self.change(current, "invite")
            self.assertEqual(response.status_code, 503, response.text)
            self.assertEqual(self.read("select version, status from hirewise.interviews"), [(1, "scheduled")])
            self.assertEqual(self.read("select action from hirewise.interview_audit"), [("scheduled",)])
            self.assertEqual(self.events(), [])
        finally:
            self.execute("alter table hirewise.interview_notification_outbox drop constraint test_reject_outbox")

    def test_sec_04_mutations_cannot_cross_application_scope(self):
        current = self.create_interview()
        cross_application = self.fixture.recruiter_path("design", "candidate")
        response = self.request("POST", f"{cross_application}/{current['id']}/cancel",
                                data={"expected_version": 1, "reason": "Synthetic test"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.change({**current, "id": str(uuid4())}, "invite").status_code, 404)
        self.assertEqual(self.events(), [])
