import json
import unittest
from contextlib import nullcontext
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from cv_profiles import CvNeedsReview, ExtractedCv, extract_cv, router
from staff import require_recruiter

RECRUITER = UUID(int=1)
VACANCY = UUID(int=2)
APPLICATION = UUID(int=3)
UPLOAD = UUID(int=4)
URL = f"/api/staff/recruiter/vacancies/{VACANCY}/applicants/{APPLICATION}/cv-profile"

PROFILE = {
    "skills": [{"text": "Python", "page": 1}],
    "qualifications": [{"text": "Diploma in Computing", "page": 1}],
    "experience": [{"text": "Software Intern at Cedar Labs", "page": 1}],
}


class CvExtractionTests(unittest.TestCase):
    def test_no_text_pdf_is_flagged_before_calling_model(self):
        writer = PdfWriter()
        writer.add_blank_page(width=595, height=842)
        output = BytesIO()
        writer.write(output)

        with patch("cv_profiles.httpx.post") as ollama:
            with self.assertRaises(CvNeedsReview) as error:
                extract_cv(output.getvalue())

        self.assertEqual(error.exception.reason, "no_text")
        ollama.assert_not_called()

    def test_unverified_model_item_requires_review(self):
        reply = httpx.Response(
            200,
            request=httpx.Request("POST", "http://127.0.0.1:11434/api/chat"),
            json={
                "done": True,
                "message": {"content": json.dumps(PROFILE)},
            },
        )

        with (
            patch("cv_profiles.read_cv_pages", return_value=["Skills: JavaScript"]),
            patch("cv_profiles.httpx.post", return_value=reply),
        ):
            with self.assertRaises(CvNeedsReview) as error:
                extract_cv(b"test PDF bytes")

        self.assertEqual(error.exception.reason, "unverified_details")


class CvProfileRouteTests(unittest.TestCase):
    def setUp(self):
        api = FastAPI()
        api.include_router(router)
        api.dependency_overrides[require_recruiter] = lambda: SimpleNamespace(id=RECRUITER)
        self.api = api
        self.client = TestClient(api)
        self.connection = MagicMock()
        self.db = self.enterContext(
            patch("cv_profiles.db_connection", side_effect=lambda: nullcontext(self.connection))
        )
        self.rows = self.connection.execute.return_value.fetchone

    def test_non_recruiter_is_denied_before_profile_lookup(self):
        def deny_recruiter_access():
            raise HTTPException(403, "Access denied.")

        self.api.dependency_overrides[require_recruiter] = deny_recruiter_access
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.assertEqual(self.client.post(URL).status_code, 403)
        self.db.assert_not_called()

    def test_unassigned_application_does_not_reach_storage(self):
        self.rows.return_value = None
        with patch("cv_profiles.read_candidate_cv_pdf") as read_pdf:
            self.assertEqual(self.client.post(URL).status_code, 404)
        read_pdf.assert_not_called()

    def test_extraction_uses_submitted_upload_and_saves_the_profile(self):
        self.rows.side_effect = [
            (UPLOAD, "fictional/submitted.pdf", None, None, None),
            ("parsed", PROFILE, None),
        ]
        with (
            patch("cv_profiles.read_candidate_cv_pdf", return_value=b"saved PDF") as read_pdf,
            patch("cv_profiles.extract_cv", return_value=ExtractedCv.model_validate(PROFILE)),
        ):
            response = self.client.post(URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["profile"], PROFILE)
        self.assertIn("no-store", response.headers["cache-control"])
        read_pdf.assert_called_once_with("fictional/submitted.pdf")
        read_query, save_query = self.connection.execute.call_args_list
        self.assertEqual(read_query.args[1], (RECRUITER, VACANCY, APPLICATION))
        self.assertEqual(save_query.args[1][-4:], (RECRUITER, VACANCY, APPLICATION, UPLOAD))

    def test_saved_profile_does_not_run_extraction_again(self):
        self.rows.return_value = (UPLOAD, "fictional/submitted.pdf", "parsed", PROFILE, None)
        with patch("cv_profiles.read_candidate_cv_pdf") as read_pdf:
            self.assertEqual(self.client.get(URL).json()["profile"], PROFILE)
            self.assertEqual(self.client.post(URL).json()["profile"], PROFILE)
        read_pdf.assert_not_called()

    def test_temporary_model_failure_does_not_save_a_result(self):
        self.rows.return_value = (UPLOAD, "fictional/submitted.pdf", None, None, None)
        with (
            patch("cv_profiles.read_candidate_cv_pdf", return_value=b"saved PDF"),
            patch("cv_profiles.extract_cv", side_effect=httpx.ConnectError("Model unavailable")),
            patch("cv_profiles.save_cv_profile") as save,
        ):
            self.assertEqual(self.client.post(URL).status_code, 503)
        save.assert_not_called()