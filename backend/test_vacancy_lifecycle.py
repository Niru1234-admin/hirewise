"""Focused US-011 API tests. No live Supabase access."""
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import Mock, call, patch
from uuid import UUID

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from account import Account, get_my_account
import staff
import vacancy_management as vm
import vacancy_lifecycle as vl

RECRUITER = UUID(int=10)
VACANCY = UUID(int=100)
URL = f"/api/staff/recruiter/vacancy-management/{VACANCY}"


class VacancyLifecycleTests(TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(vm.router)
        app.include_router(vl.router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.account = Mock(spec=Account, id=RECRUITER)
        self.roles = Mock()
        self.roles.execute.return_value.fetchone.return_value = (1,)
        self.db = Mock()
        self.db.transaction.return_value = nullcontext()
        for patcher in (
            patch.object(staff, "db_connection", return_value=nullcontext(self.roles)),
            patch.object(vm, "db_connection", return_value=nullcontext(self.db)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        def identity():
            if self.account is None:
                raise HTTPException(401, "Sign in required.")
            return self.account

        app.dependency_overrides[get_my_account] = identity
        self.deadline = datetime.now(timezone.utc) + timedelta(days=7)
        self.title = "US-011 Test Engineer"
        self.description = "Required skills: Python and SQL."

    def payload(self, *, deadline=None):
        return {"expected": {
            "title": self.title, "description": self.description,
            "closes_at": (deadline or self.deadline).isoformat(),
        }}

    def row(self, status, *, title=None, description=None, deadline=None):
        return (VACANCY, self.title if title is None else title,
                self.description if description is None else description,
                status, deadline or self.deadline)

    @staticmethod
    def result(row=None):
        result = Mock()
        result.fetchone.return_value = row
        return result

    def post(self, action, payload=None):
        return self.client.post(f"{URL}/{action}", json=self.payload() if payload is None else payload)

    def test_publish_assigned_draft(self):
        self.db.execute.side_effect = [self.result(self.row("draft")), self.result(self.row("published"))]
        response = self.post("publish")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "published")
        self.assertEqual(response.json()["id"], str(VACANCY))
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.db.execute.assert_has_calls([
            call(vm.LOCK_SQL, (RECRUITER, VACANCY)), call(vl.PUBLISH_SQL, (VACANCY,)),
        ])
        self.assertEqual(self.db.execute.call_count, 2)
        self.db.transaction.assert_called_once()

    def test_close_assigned_published(self):
        self.db.execute.side_effect = [self.result(self.row("published")), self.result(self.row("closed"))]
        response = self.post("close")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "closed")
        self.assertEqual(response.json()["title"], self.title)
        self.assertEqual(response.json()["description"], self.description)
        self.db.execute.assert_has_calls([
            call(vm.LOCK_SQL, (RECRUITER, VACANCY)), call(vl.CLOSE_SQL, (VACANCY,)),
        ])
        self.assertEqual(self.db.execute.call_count, 2)

    def test_publish_expired_rejected_by_database_predicate(self):
        past = datetime.now(timezone.utc) - timedelta(days=1)
        self.db.execute.side_effect = [self.result(self.row("draft", deadline=past)), self.result()]
        response = self.post("publish", self.payload(deadline=past))
        self.assertEqual(response.status_code, 422)
        self.assertIn("future", response.json()["detail"])
        self.db.execute.assert_has_calls([
            call(vm.LOCK_SQL, (RECRUITER, VACANCY)), call(vl.PUBLISH_SQL, (VACANCY,)),
        ])

    def test_close_expired_published_is_allowed(self):
        past = datetime.now(timezone.utc) - timedelta(days=1)
        self.db.execute.side_effect = [
            self.result(self.row("published", deadline=past)), self.result(self.row("closed", deadline=past)),
        ]
        self.assertEqual(self.post("close", self.payload(deadline=past)).status_code, 200)
        self.db.execute.assert_has_calls([
            call(vm.LOCK_SQL, (RECRUITER, VACANCY)), call(vl.CLOSE_SQL, (VACANCY,)),
        ])

    def test_invalid_transitions_and_repeated_actions(self):
        for action, status in (
            ("publish", "published"), ("publish", "closed"),
            ("close", "draft"), ("close", "closed"),
        ):
            with self.subTest(action=action, status=status):
                self.db.reset_mock()
                self.db.execute.return_value.fetchone.return_value = self.row(status)
                self.assertEqual(self.post(action).status_code, 409)
                self.db.execute.assert_called_once_with(vm.LOCK_SQL, (RECRUITER, VACANCY))

    def test_stale_snapshot_rejected(self):
        for action, status in (("publish", "draft"), ("close", "published")):
            with self.subTest(action=action):
                for changed in ({"title": "Changed"}, {"description": "Changed"}, {"deadline": self.deadline + timedelta(days=1)}):
                    self.db.reset_mock()
                    self.db.execute.return_value.fetchone.return_value = self.row(status, **changed)
                    self.assertEqual(self.post(action).status_code, 409)
                    self.db.execute.assert_called_once_with(vm.LOCK_SQL, (RECRUITER, VACANCY))

    def test_blank_legacy_description_rejected(self):
        self.description = " "
        self.db.execute.return_value.fetchone.return_value = self.row("draft")
        self.assertEqual(self.post("publish").status_code, 422)
        self.db.execute.assert_called_once_with(vm.LOCK_SQL, (RECRUITER, VACANCY))

    def test_unassigned_missing_or_revoked_role(self):
        for action in ("publish", "close"):
            with self.subTest(action=action):
                self.db.reset_mock()
                self.db.execute.return_value.fetchone.return_value = None
                self.assertEqual(self.post(action).status_code, 404)
                self.db.execute.assert_called_once_with(vm.LOCK_SQL, (RECRUITER, VACANCY))

    def test_candidate_denied(self):
        self.roles.execute.return_value.fetchone.return_value = None
        for action in ("publish", "close"):
            self.assertEqual(self.post(action).status_code, 403)
        self.db.execute.assert_not_called()

    def test_signed_out_denied(self):
        self.account = None
        for action in ("publish", "close"):
            self.assertEqual(self.post(action).status_code, 401)
        self.db.execute.assert_not_called()

    def test_extra_missing_or_naive_snapshot_fields_rejected(self):
        for payload in (
            {}, {"expected": {}}, {**self.payload(), "status": "published"},
            {**self.payload(), "recruiter_id": str(RECRUITER)},
            {"expected": {**self.payload()["expected"], "closes_at": "2099-01-01T00:00:00"}},
            {"expected": {**self.payload()["expected"], "status": "draft"}},
        ):
            self.assertEqual(self.post("publish", payload).status_code, 422)
        self.db.execute.assert_not_called()

    def test_database_error_hides_details(self):
        self.db.execute.side_effect = psycopg.OperationalError("private database details")
        response = self.post("publish")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private database details", response.text)

    def test_unexpected_close_update_refused(self):
        self.db.execute.side_effect = [self.result(self.row("published")), self.result()]
        self.assertEqual(self.post("close").status_code, 409)

    def test_update_failure_does_not_report_success(self):
        self.db.execute.side_effect = [
            self.result(self.row("published")), psycopg.OperationalError("private write details"),
        ]
        response = self.post("close")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private write details", response.text)
