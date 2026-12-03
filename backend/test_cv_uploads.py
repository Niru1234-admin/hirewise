import io
import unittest
from unittest.mock import patch
from uuid import UUID

import httpx
import psycopg
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from account import Account, get_my_account
from cv_uploads import MAX_BYTES
from main import app


VACANCY_ID = UUID("10000000-0000-4000-8000-000000000001")
UPLOAD_ID = UUID("20000000-0000-4000-8000-000000000018")
UPLOAD_URL = f"/api/vacancies/{VACANCY_ID}/cv-uploads"


def sample_pdf():
    stream = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.write(stream)
    return stream.getvalue()


class CvUploadTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.account = Account(
            id=UUID("30000000-0000-4000-8000-000000000001"),
            email="candidate@example.com",
        )
        app.dependency_overrides[get_my_account] = lambda: self.account
        self.addCleanup(app.dependency_overrides.pop, get_my_account, None)

    def post_file(self, filename, content):
        return self.client.post(
            UPLOAD_URL,
            files={"cv": (filename, content, "application/pdf")},
        )

    @patch("cv_uploads.save_upload", return_value=UPLOAD_ID)
    def test_signed_in_upload_uses_verified_owner(self, save_upload):
        pdf = sample_pdf()
        response = self.post_file("sample.pdf", pdf)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.json(),
            {"upload_id": str(UPLOAD_ID), "filename": "sample.pdf"},
        )
        save_upload.assert_called_once_with(
            VACANCY_ID, "sample.pdf", pdf, self.account.id
        )

    @patch("cv_uploads.save_upload")
    def test_signed_out_upload_returns_401(self, save_upload):
        app.dependency_overrides.pop(get_my_account, None)

        response = self.post_file("sample.pdf", sample_pdf())

        self.assertEqual(response.status_code, 401)
        save_upload.assert_not_called()

    @patch("cv_uploads.save_upload")
    def test_invalid_files_are_rejected_before_storage(self, save_upload):
        cases = [
            ("empty.pdf", b"", 422),
            ("notes.txt", b"hello", 415),
            ("fake.pdf", b"plain text", 415),
            ("large.pdf", b"x" * (MAX_BYTES + 1), 413),
        ]

        for filename, content, expected_status in cases:
            with self.subTest(filename=filename):
                response = self.post_file(filename, content)
                self.assertEqual(response.status_code, expected_status)

        save_upload.assert_not_called()

    def test_missing_file(self):
        response = self.client.post(UPLOAD_URL)
        self.assertEqual(response.status_code, 422)

    @patch("cv_uploads.save_upload")
    def test_closed_and_hidden_vacancies(self, save_upload):
        for status in (409, 404):
            with self.subTest(status=status):
                save_upload.side_effect = HTTPException(status, "Unavailable.")
                response = self.post_file("sample.pdf", sample_pdf())
                self.assertEqual(response.status_code, status)

    @patch("cv_uploads.save_upload")
    def test_database_and_storage_failures_return_503(self, save_upload):
        failures = [
            psycopg.OperationalError("Database unavailable"),
            httpx.ConnectError("Storage unavailable"),
        ]

        for failure in failures:
            with self.subTest(failure=type(failure).__name__):
                save_upload.side_effect = failure
                response = self.post_file("sample.pdf", sample_pdf())
                self.assertEqual(response.status_code, 503)
                self.assertEqual(
                    response.json()["detail"],
                    "Uploads are temporarily unavailable.",
                )