import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from uuid import UUID

import psycopg
from fastapi.testclient import TestClient

from account import get_my_account
from main import app


class VacancyApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        app.dependency_overrides[get_my_account] = lambda: None
        self.addCleanup(app.dependency_overrides.pop, get_my_account, None)

    @patch("main.read_open_vacancies")
    def test_public_visitor_can_read_a_vacancy(self, read_vacancies):
        vacancy_id = UUID("10000000-0000-4000-8000-000000000001")
        read_vacancies.return_value = [
            {
                "id": vacancy_id,
                "title": "AI Engineer",
                "description": "Evaluate machine learning tools.",
                "deadline": datetime(2030, 1, 15, 12, tzinfo=timezone.utc),
            }
        ]

        response = self.client.get("/api/vacancies")

        self.assertEqual(response.status_code, 200)
        vacancy = response.json()[0]
        self.assertEqual(vacancy["id"], str(vacancy_id))
        self.assertEqual(vacancy["title"], "AI Engineer")
        self.assertEqual(set(vacancy), {"id", "title", "description", "deadline"})

    @patch("main.read_open_vacancies", return_value=[])
    def test_empty_list_is_a_success(self, _read_vacancies):
        response = self.client.get("/api/vacancies")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    @patch(
        "main.read_open_vacancies",
        side_effect=psycopg.OperationalError("connection failed"),
    )
    def test_database_failure_returns_a_safe_error(self, _read_vacancies):
        response = self.client.get("/api/vacancies")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(),
            {"detail": "Vacancies are temporarily unavailable."},
        )


if __name__ == "__main__":
    unittest.main()