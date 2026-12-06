import unittest
from datetime import UTC, datetime
from unittest.mock import patch
from uuid import UUID

import psycopg
from fastapi.testclient import TestClient

from account import Account, get_my_account
from main import app


URL = "/api/me/applications"
CANDIDATE_ID = UUID("30000000-0000-4000-8000-000000000001")
APPLICATION_ID = UUID("20000000-0000-4000-8000-000000000034")
SUBMITTED_AT = datetime(2026, 12, 5, 9, 30, tzinfo=UTC)


class MyApplicationsTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

        account = Account(id=CANDIDATE_ID, email="candidate@example.com")
        app.dependency_overrides[get_my_account] = lambda: account
        self.addCleanup(app.dependency_overrides.pop, get_my_account, None)

    @patch("applications.read_candidate_applications")
    def test_signed_out_request_is_rejected_before_lookup(self, read_applications):
        app.dependency_overrides.pop(get_my_account, None)

        response = self.client.get(URL)

        self.assertEqual(response.status_code, 401)
        read_applications.assert_not_called()

    @patch("applications.db_connection")
    def test_history_is_scoped_to_the_verified_candidate(self, db_connection):
        connection = db_connection.return_value.__enter__.return_value
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchall.return_value = [
            {
                "application_id": APPLICATION_ID,
                "vacancy_title": "Fictional Engineer",
                "submitted_at": SUBMITTED_AT,
                "status": "submitted",
            }
        ]

        response = self.client.get(URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        row = response.json()[0]
        self.assertEqual(row["application_id"], str(APPLICATION_ID))
        self.assertEqual(row["vacancy_title"], "Fictional Engineer")
        self.assertEqual(row["status"], "submitted")
        self.assertEqual(datetime.fromisoformat(row["submitted_at"]), SUBMITTED_AT)

        sql, parameters = cursor.execute.call_args.args
        self.assertIn("where application.candidate_id = %s", " ".join(sql.split()))
        self.assertEqual(parameters, (CANDIDATE_ID,))

    @patch("applications.read_candidate_applications", return_value=[])
    def test_no_applications_returns_an_empty_list(self, read_applications):
        response = self.client.get(URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])
        read_applications.assert_called_once_with(CANDIDATE_ID)

    @patch(
        "applications.read_candidate_applications",
        side_effect=psycopg.OperationalError("Private connection detail"),
    )
    def test_database_failure_returns_a_generic_503(self, read_applications):
        response = self.client.get(URL)

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"detail": {"code": "service_unavailable"}})