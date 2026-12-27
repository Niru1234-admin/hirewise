import json
import unittest
from contextlib import nullcontext
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, MagicMock, patch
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
REVISION = UUID(int=5)
NEXT_REVISION = UUID(int=6)
URL = f"/api/staff/recruiter/vacancies/{VACANCY}/applicants/{APPLICATION}/cv-profile"

PROFILE = {
    "skills": [{"text": "Python", "page": 1}],
    "qualifications": [{"text": "Diploma in Computing", "page": 1}],
    "experience": [{"text": "Software Intern at Cedar Labs", "page": 1}],
}
CORRECTED_PROFILE = {
    **PROFILE,
    "experience": [
        {"text": "Software Intern at Cedar Labs, January 2025 to June 2025", "page": 1}
    ],
}
CORRECTION = {"expected_revision": str(REVISION), "profile": CORRECTED_PROFILE}
UNPROCESSED = (UPLOAD, "fictional/submitted.pdf", None, None, None, None, False, False)
PARSED = (UPLOAD, "fictional/submitted.pdf", "parsed", PROFILE, None, REVISION, False, True)
CORRECTED = (
    UPLOAD, "fictional/submitted.pdf", "parsed", CORRECTED_PROFILE, None, NEXT_REVISION, True, True,
)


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
                "message": {"content": json.dumps({"items": ["Python"]})},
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
        self.rows = Mock()
        # Profile-source queries include application consent and file verification.
        def profile_row():
            row = self.rows()
            return (*row, "accepted", None) if row and len(row) == 8 else row
        self.connection.execute.return_value.fetchone.side_effect = profile_row

    def test_non_recruiter_is_denied_before_profile_lookup(self):
        def deny_recruiter_access():
            raise HTTPException(403, "Access denied.")

        self.api.dependency_overrides[require_recruiter] = deny_recruiter_access
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.assertEqual(self.client.post(URL).status_code, 403)
        self.assertEqual(self.client.patch(URL, json=CORRECTION).status_code, 403)
        self.db.assert_not_called()

    def test_unassigned_application_does_not_reach_storage(self):
        self.rows.return_value = None
        with patch("cv_profiles.read_candidate_cv_pdf") as read_pdf:
            self.assertEqual(self.client.post(URL).status_code, 404)
            self.assertEqual(self.client.patch(URL, json=CORRECTION).status_code, 404)
        read_pdf.assert_not_called()

    def test_extraction_uses_submitted_upload_and_saves_the_profile(self):
        self.rows.side_effect = [
            UNPROCESSED,
            ("parsed", PROFILE, None, REVISION, False, True),
        ]
        with (
            patch("cv_profiles.read_candidate_cv_pdf", return_value=b"saved PDF") as read_pdf,
            patch("cv_profiles.extract_cv", return_value=ExtractedCv.model_validate(PROFILE)),
        ):
            response = self.client.post(URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["profile"], PROFILE)
        self.assertEqual(response.json()["revision"], str(REVISION))
        self.assertIs(response.json()["recruiter_corrected"], False)
        self.assertIn("no-store", response.headers["cache-control"])
        read_pdf.assert_called_once_with("fictional/submitted.pdf", None)
        read_query, save_query = self.connection.execute.call_args_list
        self.assertEqual(read_query.args[1], (RECRUITER, VACANCY, APPLICATION))
        self.assertEqual(save_query.args[1][-4:], (RECRUITER, VACANCY, APPLICATION, UPLOAD))

    def test_saved_profile_does_not_run_extraction_again(self):
        self.rows.return_value = CORRECTED
        with patch("cv_profiles.read_candidate_cv_pdf") as read_pdf:
            for response in (self.client.get(URL), self.client.post(URL)):
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["profile"], CORRECTED_PROFILE)
                self.assertEqual(response.json()["revision"], str(NEXT_REVISION))
                self.assertIs(response.json()["recruiter_corrected"], True)
        read_pdf.assert_not_called()

    def test_temporary_model_failure_does_not_save_a_result(self):
        self.rows.return_value = UNPROCESSED
        with (
            patch("cv_profiles.read_candidate_cv_pdf", return_value=b"saved PDF"),
            patch("cv_profiles.extract_cv", side_effect=httpx.ConnectError("Model unavailable")),
            patch("cv_profiles.save_cv_profile") as save,
        ):
            self.assertEqual(self.client.post(URL).status_code, 503)
        save.assert_not_called()

    def test_recruiter_can_correct_a_parsed_profile(self):
        self.rows.side_effect = [PARSED, CORRECTED[2:]]
        with (
            patch("cv_profiles.read_candidate_cv_pdf", return_value=b"saved PDF") as read_pdf,
            patch("cv_profiles.pdf_worker", return_value=b"1"),
            patch("cv_profiles.extract_cv") as extract,
        ):
            response = self.client.patch(URL, json=CORRECTION)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["profile"], CORRECTED_PROFILE)
        self.assertEqual(response.json()["revision"], str(NEXT_REVISION))
        self.assertIs(response.json()["recruiter_corrected"], True)
        self.assertIn("no-store", response.headers["cache-control"])
        read_pdf.assert_called_once_with("fictional/submitted.pdf", None)
        extract.assert_not_called()
        args = self.connection.execute.call_args.args[1]
        self.assertEqual(args[:4], (RECRUITER, VACANCY, APPLICATION, UPLOAD))
        self.assertEqual(args[-1], REVISION)

    def test_stale_correction_is_rejected_before_storage_read(self):
        self.rows.return_value = CORRECTED

        with patch("cv_profiles.read_candidate_cv_pdf") as read_pdf:
            response = self.client.patch(URL, json=CORRECTION)

        self.assertEqual(response.status_code, 409)
        read_pdf.assert_not_called()

    def test_concurrent_correction_returns_409_after_its_initial_lookup(self):
        self.rows.side_effect = [PARSED, None, CORRECTED]
        with (
            patch("cv_profiles.read_candidate_cv_pdf", return_value=b"saved PDF"),
            patch("cv_profiles.pdf_worker", return_value=b"1"),
        ):
            response = self.client.patch(URL, json=CORRECTION)

        self.assertEqual(response.status_code, 409)

    def test_correction_rejects_a_page_which_is_absent_from_the_pdf(self):
        self.rows.return_value = PARSED
        change = {
            **CORRECTION,
            "profile": {**CORRECTED_PROFILE, "skills": [{"text": "Python", "page": 2}]},
        }
        with (
            patch("cv_profiles.read_candidate_cv_pdf", return_value=b"saved PDF"),
            patch("cv_profiles.pdf_worker", return_value=b"1"),
            patch("cv_profiles.save_cv_correction") as save,
        ):
            response = self.client.patch(URL, json=change)

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"], "A cited page exceeds the PDF page count of 1.")
        save.assert_not_called()

    def test_legacy_profile_needs_confirmation_before_correction(self):
        legacy = (*PARSED[:-1], False)
        self.rows.return_value = legacy
        result = self.client.get(URL).json()
        self.assertTrue(result["skills_review_required"])
        self.assertEqual(result["profile"], PROFILE)
        with patch("cv_profiles.read_candidate_cv_pdf") as read_pdf:
            self.assertEqual(self.client.patch(URL, json=CORRECTION).status_code, 422)
        read_pdf.assert_not_called()

        self.rows.side_effect = [legacy, CORRECTED[2:]]
        with (
            patch("cv_profiles.read_candidate_cv_pdf", return_value=b"saved PDF"),
            patch("cv_profiles.pdf_worker", return_value=b"1"),
        ):
            response = self.client.patch(URL, json={**CORRECTION, "skills_reviewed": True})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["skills_review_required"])
        self.assertEqual(response.json()["revision"], str(NEXT_REVISION))

    def test_no_details_supports_manual_entry(self):
        failed = (UPLOAD, "fictional/submitted.pdf", "needs_review", None, "no_details", REVISION, False, False)
        self.rows.side_effect = [failed, failed, CORRECTED[2:]]
        result = self.client.get(URL).json()
        self.assertTrue(result["skills_review_required"])
        self.assertEqual(result["revision"], str(REVISION))
        self.assertIsNone(result["profile"])
        with (
            patch("cv_profiles.read_candidate_cv_pdf", return_value=b"saved PDF"),
            patch("cv_profiles.pdf_worker", return_value=b"1"),
        ):
            response = self.client.patch(URL, json={**CORRECTION, "skills_reviewed": True})
        self.assertEqual(response.status_code, 200)

    def test_unusable_profile_has_no_editable_revision(self):
        self.rows.return_value = (
            UPLOAD, "fictional/submitted.pdf", "needs_review", None, "limits_exceeded", REVISION, False, False,
        )
        result = self.client.get(URL).json()
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["review_reason"], "limits_exceeded")
        self.assertIsNone(result["revision"])

        with patch("cv_profiles.read_candidate_cv_pdf") as read_pdf:
            self.assertEqual(self.client.patch(URL, json=CORRECTION).status_code, 409)
        read_pdf.assert_not_called()
