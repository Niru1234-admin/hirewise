import unittest
from unittest.mock import patch
from uuid import UUID

from fastapi.testclient import TestClient

from account import Account, get_my_account
from main import app


VACANCY_ID = UUID("10000000-0000-4000-8000-000000000001")
UPLOAD_ID = UUID("20000000-0000-4000-8000-000000000018")
OTHER_CANDIDATE_ID = UUID("30000000-0000-4000-8000-000000000002")
APPLICATION_URL = f"/api/vacancies/{VACANCY_ID}/applications"
APPLICATION_DATA = {
    "first_name": "Test",
    "last_name": "Candidate",
    "email": "candidate@example.com",
    "upload_id": str(UPLOAD_ID),
    "ai_consent": "accepted",
    "ai_notice_version": "2026-12-27-v1",
}


class ApplicationTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    @patch("applications.db_connection")
    def test_signed_out_submission_returns_401(self, db_connection):
        result = self.client.post(APPLICATION_URL, json=APPLICATION_DATA)

        self.assertEqual(result.status_code, 401)
        db_connection.assert_not_called()

    @patch("applications.db_connection")
    def test_upload_owned_by_another_candidate_is_rejected(self, db_connection):
        account = Account(id=OTHER_CANDIDATE_ID, email="other@example.com")
        app.dependency_overrides[get_my_account] = lambda: account
        self.addCleanup(app.dependency_overrides.pop, get_my_account, None)

        connection = db_connection.return_value.__enter__.return_value
        connection.execute.return_value.fetchone.side_effect = [
            (VACANCY_ID,),
            (1,),
            None,
        ]

        result = self.client.post(APPLICATION_URL, json=APPLICATION_DATA)

        self.assertEqual(result.status_code, 409)
        self.assertEqual(result.json()["detail"]["code"], "upload_unavailable")
        self.assertEqual(connection.execute.call_count, 3)
        sql, params = connection.execute.call_args.args
        self.assertIn(
            "where id = %s and vacancy_id = %s and candidate_id = %s",
            " ".join(sql.split()),
        )
        self.assertEqual(params, (UPLOAD_ID, VACANCY_ID, OTHER_CANDIDATE_ID))