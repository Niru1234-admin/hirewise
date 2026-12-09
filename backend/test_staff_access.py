import unittest
from unittest.mock import patch
from uuid import UUID

import psycopg
from fastapi.testclient import TestClient

from account import Account, get_my_account
from main import app

URL = "/api/staff/recruiter"
TEST_ACCOUNT = Account(
    id=UUID("30000000-0000-4000-8000-000000000004"),
    email="staff-access@example.com",
)


class StaffAccessTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.enterContext(
            patch.dict(app.dependency_overrides, {get_my_account: lambda: TEST_ACCOUNT})
        )
        self.db_connection = self.enterContext(patch("staff.db_connection"))
        connection = self.db_connection.return_value.__enter__.return_value
        self.execute = connection.execute

    def test_signed_out_request_returns_401(self):
        app.dependency_overrides.pop(get_my_account)

        response = self.client.get(URL)

        self.assertEqual(response.status_code, 401)
        self.db_connection.assert_not_called()

    def test_account_without_recruiter_role_returns_403(self):
        self.execute.return_value.fetchone.return_value = None

        response = self.client.get(URL)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json(), {"detail": "Access denied."})

    def test_verified_recruiter_returns_200(self):
        self.execute.return_value.fetchone.return_value = (1,)

        response = self.client.get(URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"role": "recruiter"})
        self.execute.assert_called_once()
        query, parameters = self.execute.call_args.args
        self.assertIn(
            "where user_id = %s and role = 'recruiter'",
            " ".join(query.lower().split()),
        )
        self.assertEqual(parameters, (TEST_ACCOUNT.id,))

    def test_database_error_returns_503(self):
        self.db_connection.side_effect = psycopg.OperationalError("Test database failure")

        response = self.client.get(URL)

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(),
            {"detail": "Staff access is temporarily unavailable."},
        )