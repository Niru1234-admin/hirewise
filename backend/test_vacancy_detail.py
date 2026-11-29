import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from uuid import UUID

import psycopg
from fastapi.testclient import TestClient

from main import app


VACANCY_ID = UUID("10000000-0000-4000-8000-000000000001")
DETAIL_URL = f"/api/vacancies/{VACANCY_ID}"


class VacancyDetailTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    @patch("main.read_public_vacancy")
    def test_returns_public_vacancy_with_status(self, read_vacancy):
        for status in ("open", "closed"):
            with self.subTest(status=status):
                read_vacancy.return_value = {
                    "id": VACANCY_ID,
                    "title": "AI Engineer",
                    "description": "Evaluate machine learning tools.",
                    "deadline": datetime(2030, 1, 15, 12, tzinfo=timezone.utc),
                    "status": status,
                }

                response = self.client.get(DETAIL_URL)

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["id"], str(VACANCY_ID))
                self.assertEqual(response.json()["status"], status)
                read_vacancy.assert_called_with(VACANCY_ID)

    @patch("main.read_public_vacancy", return_value=None)
    def test_hidden_or_unknown_vacancy_returns_404(self, _read_vacancy):
        response = self.client.get(DETAIL_URL)

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "Vacancy not found.")

    @patch("main.read_public_vacancy")
    def test_invalid_id_does_not_query_database(self, read_vacancy):
        response = self.client.get("/api/vacancies/invalid-id")

        self.assertEqual(response.status_code, 422)
        read_vacancy.assert_not_called()

    @patch(
        "main.read_public_vacancy",
        side_effect=psycopg.OperationalError("connection failed"),
    )
    def test_database_failure_returns_503(self, _read_vacancy):
        response = self.client.get(DETAIL_URL)

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json()["detail"],
            "Vacancy details are temporarily unavailable.",
        )


if __name__ == "__main__":
    unittest.main()