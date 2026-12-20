"""US-005–008 contract tests; never contact a live database or Auth server."""

from contextlib import nullcontext
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from account import Account, get_my_account
import staff_role_access as access


ROLES = ("interviewer", "hiring_manager", "management", "admin")
USER = UUID(int=11)
BASE = "/api/staff/access"


class StaffRoleAccessTests(TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(access.router)

        # A test-only endpoint proves that the reusable guard also protects
        # a future fixed-role API independently of the role-check page.
        @self.app.get("/test/admin-only")
        def admin_only(account: Account = Depends(access.require_staff_role("admin"))):
            return {"id": str(account.id)}

        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.account = Account(id=USER, email="test@example.test")
        self.app.dependency_overrides[get_my_account] = lambda: self.account
        self.assigned_role = None
        self.connection = Mock()
        self.connection.execute.side_effect = self.lookup
        patcher = patch.object(
            access, "db_connection", return_value=nullcontext(self.connection)
        )
        self.connect = patcher.start()
        self.addCleanup(patcher.stop)

    def lookup(self, sql, params):
        self.assertEqual(sql, access.ROLE_SQL)
        self.assertEqual(params[0], USER)
        result = Mock()
        result.fetchone.return_value = (1,) if params[1] == self.assigned_role else None
        return result

    def test_each_assigned_role_is_allowed(self):
        for role in ROLES:
            with self.subTest(role=role):
                self.assigned_role = role
                response = self.client.get(f"{BASE}/{role}")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"role": role})
                self.assertEqual(response.headers["cache-control"], "private, no-store")
                self.connection.execute.assert_called_with(access.ROLE_SQL, (USER, role))

    def test_all_mismatched_staff_roles_are_denied(self):
        for assigned in (*ROLES, "recruiter"):
            self.assigned_role = assigned
            for requested in ROLES:
                if requested == assigned:
                    continue
                with self.subTest(assigned=assigned, requested=requested):
                    response = self.client.get(f"{BASE}/{requested}")
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.json(), {"detail": "Access denied."})

    def test_account_without_staff_role_is_denied(self):
        for role in ROLES:
            with self.subTest(role=role):
                self.assertEqual(self.client.get(f"{BASE}/{role}").status_code, 403)

    def test_signed_out_is_rejected_before_database_access(self):
        self.app.dependency_overrides.clear()
        response = self.client.get(f"{BASE}/admin")
        self.assertEqual(response.status_code, 401)
        self.connect.assert_not_called()

    def test_invalid_or_expired_session_does_not_access_database(self):
        def invalid():
            raise HTTPException(status_code=401, detail="Please sign in again.")

        self.app.dependency_overrides[get_my_account] = invalid
        self.assertEqual(self.client.get(f"{BASE}/interviewer").status_code, 401)
        self.connect.assert_not_called()

    def test_auth_service_unavailable_does_not_access_database(self):
        def unavailable():
            raise HTTPException(status_code=503, detail="Account service unavailable.")

        self.app.dependency_overrides[get_my_account] = unavailable
        self.assertEqual(self.client.get(f"{BASE}/management").status_code, 503)
        self.connect.assert_not_called()

    def test_database_failure_reports_generic_503(self):
        self.connection.execute.side_effect = psycopg.OperationalError("private details")
        response = self.client.get(f"{BASE}/hiring_manager")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private details", response.text)

    def test_unknown_role_is_not_authorized(self):
        response = self.client.get(f"{BASE}/superuser")
        self.assertEqual(response.status_code, 422)
        self.connect.assert_not_called()

    def test_fixed_role_guard_denies_wrong_staff_role(self):
        self.assigned_role = "interviewer"
        self.assertEqual(self.client.get("/test/admin-only").status_code, 403)
        self.assigned_role = "admin"
        self.assertEqual(self.client.get("/test/admin-only").status_code, 200)

    def test_removing_role_blocks_a_later_request(self):
        self.assigned_role = "admin"
        self.assertEqual(self.client.get(f"{BASE}/admin").status_code, 200)
        self.assigned_role = None
        self.assertEqual(self.client.get(f"{BASE}/admin").status_code, 403)
