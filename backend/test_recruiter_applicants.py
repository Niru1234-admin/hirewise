import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from uuid import UUID

from fastapi.testclient import TestClient

from account import Account, get_my_account
from main import app

RECRUITER_ID = UUID(int=1)
VACANCY_ID = UUID(int=2)
APPLICATION_ID = UUID(int=3)
CANDIDATE_ID = UUID(int=4)
VACANCIES_URL = "/api/staff/recruiter/vacancies"
APPLICANTS_URL = f"{VACANCIES_URL}/{VACANCY_ID}/applicants"
APPLICANT_DETAIL_URL = f"{APPLICANTS_URL}/{APPLICATION_ID}"
APPLICANT_CV_URL = f"{APPLICANT_DETAIL_URL}/cv"

APPLICANT_STAGE_URL = f"{APPLICANT_DETAIL_URL}/stage"
STAGE_CHANGE = {
    "expected_status": "submitted",
    "status": "screening",
    "reason": "Ready for screening.",
}


class RecruiterApplicantsTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.db = self.enterContext(patch("staff.db_connection"))
        self.execute = self.db.return_value.__enter__.return_value.execute

    def sign_in(self, user_id, is_recruiter):
        account = Account(id=user_id, email="test@example.com")
        self.enterContext(
            patch.dict(app.dependency_overrides, {get_my_account: lambda: account})
        )
        self.execute.return_value.fetchone.return_value = (1,) if is_recruiter else None

    def test_signed_out_never_reaches_database(self):
        for url in (VACANCIES_URL, APPLICANTS_URL, APPLICANT_DETAIL_URL, APPLICANT_CV_URL):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 401)
        self.db.assert_not_called()

    def test_candidate_cannot_read_recruiter_data(self):
        self.sign_in(CANDIDATE_ID, is_recruiter=False)
        for url in (VACANCIES_URL, APPLICANTS_URL, APPLICANT_DETAIL_URL, APPLICANT_CV_URL):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.execute.call_count, 4)

    def test_vacancy_picker_uses_verified_recruiter_id(self):
        self.sign_in(RECRUITER_ID, is_recruiter=True)
        self.execute.return_value.fetchall.return_value = [(VACANCY_ID, "Demo role")]

        response = self.client.get(VACANCIES_URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [{"id": str(VACANCY_ID), "title": "Demo role"}])
        self.assertEqual(self.execute.call_args.args[1], (RECRUITER_ID,))
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_applicants_are_queried_for_recruiter_and_vacancy(self):
        self.sign_in(RECRUITER_ID, is_recruiter=True)
        submitted_at = datetime(2026, 12, 15, 9, 21, tzinfo=timezone.utc)
        unflagged_id = UUID("00000000-0000-4000-8000-000000000029")
        self.execute.return_value.fetchone.return_value = (1,)
        self.execute.return_value.fetchall.return_value = [
            (APPLICATION_ID, "Mira Silva", submitted_at, "submitted", True),
            (unflagged_id, "Alex Perera", submitted_at, "screening", False),
        ]

        response = self.client.get(APPLICANTS_URL)

        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual(self.execute.call_args.args[1], (RECRUITER_ID, VACANCY_ID))
        flagged, unflagged = response.json()
        self.assertEqual(flagged["application_id"], str(APPLICATION_ID))
        self.assertEqual(flagged["candidate_name"], "Mira Silva")
        self.assertEqual(datetime.fromisoformat(flagged["submitted_at"]), submitted_at)
        self.assertEqual(flagged["status"], "submitted")
        self.assertIs(flagged["cv_needs_review"], True)
        self.assertEqual(unflagged["application_id"], str(unflagged_id))
        self.assertEqual(unflagged["candidate_name"], "Alex Perera")
        self.assertEqual(unflagged["status"], "screening")
        self.assertIs(unflagged["cv_needs_review"], False)
    def test_assigned_empty_vacancy_returns_empty_list(self):
        self.sign_in(RECRUITER_ID, is_recruiter=True)
        self.execute.return_value.fetchone.return_value = (1,)
        self.execute.return_value.fetchall.return_value = [
            (None, None, None, None, False),
        ]

        response = self.client.get(APPLICANTS_URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])
    def test_vacancy_without_assignment_returns_404(self):
        self.sign_in(RECRUITER_ID, is_recruiter=True)
        self.execute.return_value.fetchall.return_value = []

        response = self.client.get(APPLICANTS_URL)

        self.assertEqual(response.status_code, 404)

    def test_recruiter_can_read_an_applications_current_stage(self):
        self.sign_in(RECRUITER_ID, is_recruiter=True)
        submitted_at = datetime(2026, 12, 12, 9, tzinfo=timezone.utc)
        self.execute.return_value.fetchone.side_effect = [
            (1,),
            (
                APPLICATION_ID, "Demo Candidate", submitted_at,
                "screening", VACANCY_ID, "Demo role", None,
            ),
        ]

        response = self.client.get(APPLICANT_DETAIL_URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "screening")
        self.assertEqual(response.json()["application_id"], str(APPLICATION_ID))
        self.assertEqual(response.json()["vacancy_title"], "Demo role")
        self.assertEqual(
            self.execute.call_args.args[1], (RECRUITER_ID, VACANCY_ID, APPLICATION_ID)
        )
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_application_detail_returns_404_when_outside_scope(self):
        self.sign_in(RECRUITER_ID, is_recruiter=True)
        self.execute.return_value.fetchone.side_effect = [(1,), None]
        other_vacancy_id = UUID(int=5)
        url = f"{VACANCIES_URL}/{other_vacancy_id}/applicants/{APPLICATION_ID}"

        response = self.client.get(url)

        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            self.execute.call_args.args[1],
            (RECRUITER_ID, other_vacancy_id, APPLICATION_ID),
        )

    def test_recruiter_can_change_stage_and_record_reason(self):
            self.sign_in(RECRUITER_ID, is_recruiter=True)
            self.execute.return_value.fetchone.side_effect = [(1,), ("submitted",)]

            response = self.client.patch(APPLICANT_STAGE_URL, json=STAGE_CHANGE)

            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"status": "screening"})
            self.assertEqual(
                self.execute.call_args_list[-2].args[1],
                ("screening", APPLICATION_ID),
            )
            self.assertEqual(
                self.execute.call_args_list[-1].args[1],
                (APPLICATION_ID, RECRUITER_ID, "submitted", "screening", "Ready for screening."),
            )

    def test_recruiter_can_reject_active_application_and_record_reason(self):
        self.sign_in(RECRUITER_ID, is_recruiter=True)
        previous_status = "screening"
        self.execute.return_value.fetchone.side_effect = [(1,), (previous_status,)]
        cancel_interviews = self.enterContext(patch("staff.cancel_future_interviews"))

        response = self.client.patch(
            APPLICANT_STAGE_URL,
            json={
                "expected_status": previous_status,
                "status": "rejected",
                "reason": "  Review found no evidence of the required certification.  ",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "rejected"})
        cancel_interviews.assert_called_once_with(
            self.db.return_value.__enter__.return_value, APPLICATION_ID, RECRUITER_ID, "The application was rejected."
        )
        self.assertEqual(
            self.execute.call_args_list[-2].args[1],
            ("rejected", APPLICATION_ID),
        )
        self.assertEqual(
            self.execute.call_args_list[-1].args[1],
            (
                APPLICATION_ID,
                RECRUITER_ID,
                previous_status,
                "rejected",
                "Review found no evidence of the required certification.",
            ),
        )

    def test_rejection_requires_a_reason(self):
        self.sign_in(RECRUITER_ID, is_recruiter=True)
        response = self.client.patch(
            APPLICANT_STAGE_URL,
            json={
                "expected_status": "screening",
                "status": "rejected",
                "reason": "   ",
            },
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.execute.call_count, 1)

    def test_rejection_from_stale_view_returns_conflict(self):
        self.sign_in(RECRUITER_ID, is_recruiter=True)
        self.execute.return_value.fetchone.side_effect = [(1,), ("rejected",)]
        response = self.client.patch(
            APPLICANT_STAGE_URL,
            json={
                "expected_status": "screening",
                "status": "rejected",
                "reason": "Review complete.",
            },
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.execute.call_count, 2)

    def test_stage_change_returns_409_when_stage_is_stale(self):
        self.sign_in(RECRUITER_ID, is_recruiter=True)
        self.execute.return_value.fetchone.side_effect = [(1,), ("screening",)]

        response = self.client.patch(APPLICANT_STAGE_URL, json=STAGE_CHANGE)

        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.execute.call_count, 2)

    def test_stage_change_returns_404_outside_assignment(self):
        self.sign_in(RECRUITER_ID, is_recruiter=True)
        self.execute.return_value.fetchone.side_effect = [(1,), None]

        response = self.client.patch(APPLICANT_STAGE_URL, json=STAGE_CHANGE)

        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.execute.call_count, 2)

    def test_stage_change_rejects_skipped_stage_and_blank_reason(self):
        self.sign_in(RECRUITER_ID, is_recruiter=True)
        for payload in (
            {**STAGE_CHANGE, "status": "shortlisted"},
            {**STAGE_CHANGE, "reason": "   "},
        ):
            with self.subTest(payload=payload):
                response = self.client.patch(APPLICANT_STAGE_URL, json=payload)
                self.assertEqual(response.status_code, 422)

    def test_stage_change_requires_recruiter_account(self):
        response = self.client.patch(APPLICANT_STAGE_URL, json=STAGE_CHANGE)
        self.assertEqual(response.status_code, 401)

        self.sign_in(CANDIDATE_ID, is_recruiter=False)
        response = self.client.patch(APPLICANT_STAGE_URL, json=STAGE_CHANGE)
        self.assertEqual(response.status_code, 403)

    def test_assigned_recruiter_can_read_submitted_pdf(self):
        self.sign_in(RECRUITER_ID, is_recruiter=True)
        self.execute.return_value.fetchone.side_effect = [
            (1,),
            ("fictional/submitted-cv.pdf", None),
        ]
        pdf = b"%PDF-1.7\nfictional test bytes"

        with patch("staff.read_candidate_cv_pdf", return_value=pdf) as read_pdf:
            response = self.client.get(APPLICANT_CV_URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertEqual(response.content, pdf)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual(
            self.execute.call_args.args[1],
            (RECRUITER_ID, VACANCY_ID, APPLICATION_ID),
        )
        read_pdf.assert_called_once_with("fictional/submitted-cv.pdf", None)

    def test_unavailable_application_cv_never_reaches_storage(self):
        self.sign_in(RECRUITER_ID, is_recruiter=True)
        self.execute.return_value.fetchone.side_effect = [(1,), None]

        with patch("staff.read_candidate_cv_pdf") as read_pdf:
            response = self.client.get(APPLICANT_CV_URL)

        self.assertEqual(response.status_code, 404)
        read_pdf.assert_not_called()
