from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import Mock, call, patch
from uuid import UUID

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import staff
import vacancy_management as vm
from account import Account, get_my_account

RECRUITER = UUID(int=10)
VACANCY = UUID(int=100)
URL = "/api/staff/recruiter/vacancy-management"
EDIT = f"{URL}/{VACANCY}"


class VacancyManagementTests(TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(vm.router)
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

        def account_override():
            if self.account is None:
                raise HTTPException(401, "Sign in required.")
            return self.account

        app.dependency_overrides[get_my_account] = account_override
        self.deadline = datetime.now(timezone.utc) + timedelta(days=7)
        self.payload = {"title": "US-010 Test Engineer", "description": "Required skills: Python and SQL.", "closes_at": self.deadline.isoformat()}
        self.draft = (VACANCY, self.payload["title"], self.payload["description"], "draft", self.deadline)
        self.edited = {**self.payload, "title": "US-010 Revised Engineer", "expected": self.payload}

    def query_result(self, row=None):
        result = Mock()
        result.fetchone.return_value = row
        return result

    def test_lists_only_assigned_vacancies(self):
        self.db.execute.return_value.fetchall.return_value = [self.draft]
        result = self.client.get(URL)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers["cache-control"], "private, no-store")
        self.assertEqual(result.json()[0]["id"], str(VACANCY))
        self.db.execute.assert_called_once_with(vm.LIST_SQL, (RECRUITER,))

    def test_create_draft_and_assignment(self):
        self.db.execute.side_effect = [self.query_result((1,)), self.query_result(self.draft), self.query_result()]
        result = self.client.post(URL, json=self.payload)
        self.assertEqual(result.status_code, 201)
        self.assertEqual(result.json()["status"], "draft")
        self.db.execute.assert_has_calls([
            call(vm.ROLE_LOCK_SQL, (RECRUITER,)),
            call(vm.INSERT_SQL, (self.payload["title"], self.payload["description"], self.deadline)),
            call(vm.ASSIGN_SQL, (RECRUITER, VACANCY)),
        ])
        self.db.transaction.assert_called_once()

    def test_role_revoked_before_write(self):
        self.db.execute.return_value.fetchone.return_value = None
        self.assertEqual(self.client.post(URL, json=self.payload).status_code, 403)
        self.db.execute.assert_called_once_with(vm.ROLE_LOCK_SQL, (RECRUITER,))

    def test_assignment_failure_does_not_report_success(self):
        self.db.execute.side_effect = [self.query_result((1,)), self.query_result(self.draft), psycopg.OperationalError("private details")]
        response = self.client.post(URL, json=self.payload)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private details", response.text)

    def test_edit_draft(self):
        changed = (VACANCY, self.edited["title"], self.payload["description"], "draft", self.deadline)
        self.db.execute.side_effect = [self.query_result(self.draft), self.query_result(changed)]
        result = self.client.patch(EDIT, json=self.edited)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["title"], self.edited["title"])
        self.db.execute.assert_has_calls([
            call(vm.LOCK_SQL, (RECRUITER, VACANCY)),
            call(vm.UPDATE_SQL, (self.edited["title"], self.payload["description"], self.deadline, VACANCY)),
        ])

    def test_stale_edit_conflict(self):
        self.db.execute.return_value.fetchone.return_value = (VACANCY, "Another title", self.payload["description"], "draft", self.deadline)
        self.assertEqual(self.client.patch(EDIT, json=self.edited).status_code, 409)
        self.db.execute.assert_called_once_with(vm.LOCK_SQL, (RECRUITER, VACANCY))

    def test_published_and_closed_cannot_be_edited(self):
        for status in ("published", "closed"):
            with self.subTest(status=status):
                self.db.reset_mock()
                self.db.execute.return_value.fetchone.return_value = (VACANCY, self.payload["title"], self.payload["description"], status, self.deadline)
                self.assertEqual(self.client.patch(EDIT, json=self.edited).status_code, 409)
                self.db.execute.assert_called_once_with(vm.LOCK_SQL, (RECRUITER, VACANCY))

    def test_unassigned_or_missing_vacancy_is_404(self):
        self.db.execute.return_value.fetchone.return_value = None
        self.assertEqual(self.client.patch(EDIT, json=self.edited).status_code, 404)
        self.db.execute.assert_called_once_with(vm.LOCK_SQL, (RECRUITER, VACANCY))

    def test_validation(self):
        for options in (
            {"title": "   "}, {"description": " "}, {"title": "x" * 201},
            {"description": "x" * 12001}, {"closes_at": "2000-01-01T00:00:00Z"},
            {"closes_at": "2099-01-01T00:00:00"}, {"status": "published"},
            {"recruiter_id": str(UUID(int=999))},
        ):
            with self.subTest(options=options):
                self.assertEqual(self.client.post(URL, json={**self.payload, **options}).status_code, 422)
        self.db.execute.assert_not_called()

    def test_candidate_denied(self):
        self.roles.execute.return_value.fetchone.return_value = None
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.assertEqual(self.client.post(URL, json=self.payload).status_code, 403)
        self.assertEqual(self.client.patch(EDIT, json=self.edited).status_code, 403)
        self.db.execute.assert_not_called()

    def test_signed_out_denied(self):
        self.account = None
        self.assertEqual(self.client.get(URL).status_code, 401)
        self.assertEqual(self.client.post(URL, json=self.payload).status_code, 401)
        self.assertEqual(self.client.patch(EDIT, json=self.edited).status_code, 401)
        self.db.execute.assert_not_called()

    def test_database_error_is_generic(self):
        self.db.execute.side_effect = psycopg.OperationalError("private details")
        result = self.client.get(URL)
        self.assertEqual(result.status_code, 503)
        self.assertNotIn("private details", result.text)
