import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

import applications


class ApplicationVacancyGuardTests(unittest.TestCase):
    def setUp(self):
        self.candidate_id = uuid4()
        self.vacancy_id = uuid4()
        self.upload_id = uuid4()

        app = FastAPI()
        app.include_router(applications.router)
        app.dependency_overrides[applications.get_my_account] = (
            lambda: SimpleNamespace(id=self.candidate_id)
        )
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.payload = {
            "first_name": "Maya",
            "last_name": "Fernando",
            "email": "maya.fernando@example.com",
            "upload_id": str(self.upload_id),
            "ai_consent": "declined",
            "ai_notice_version": "2026-12-27-v1",
        }

    def submit_with_database_rows(self, rows):
        connection = MagicMock()
        manager = MagicMock()
        manager.__enter__.return_value = connection
        manager.__exit__.return_value = False
        connection.execute.side_effect = [
            Mock(fetchone=Mock(return_value=row)) for row in rows
        ]

        with patch.object(applications, "db_connection", return_value=manager):
            response = self.client.post(
                f"/api/vacancies/{self.vacancy_id}/applications",
                json=self.payload,
            )

        return response, connection

    def assert_no_application_or_upload_write(self, connection):
        statements = [
            " ".join(call.args[0].split()).lower()
            for call in connection.execute.call_args_list
        ]
        self.assertFalse(any("insert into hirewise.applications" in sql for sql in statements))
        self.assertFalse(
            any(
                "update hirewise.cv_uploads" in sql
                and "set consumed_at" in sql
                for sql in statements
            )
        )

    def test_non_open_vacancy_rejects_new_application(self):
        response, connection = self.submit_with_database_rows(
            [
                (self.vacancy_id,),  # Vacancy exists.
                (1,),  # It is visible in the public vacancy view.
                (None, True),  # The candidate's upload is valid and unconsumed.
                None,  # It is no longer open.
            ]
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["code"], "vacancy_closed")
        self.assertEqual(connection.execute.call_count, 4)
        self.assert_no_application_or_upload_write(connection)

    def test_draft_vacancy_rejects_application(self):
        response, connection = self.submit_with_database_rows(
            [
                (self.vacancy_id,),  # Vacancy exists.
                None,  # Draft vacancies are absent from the public view.
            ]
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"]["code"], "vacancy_not_found")
        self.assertEqual(connection.execute.call_count, 2)
        self.assert_no_application_or_upload_write(connection)

    def test_missing_vacancy_rejects_application(self):
        response, connection = self.submit_with_database_rows([None, None])

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"]["code"], "vacancy_not_found")
        self.assertEqual(connection.execute.call_count, 2)
        self.assert_no_application_or_upload_write(connection)


if __name__ == "__main__":
    unittest.main()
