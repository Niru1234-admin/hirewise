import unittest
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call, patch
from uuid import UUID

import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient

from account import get_my_account
from application_withdrawals import (
    LOCK_APPLICATION_SQL,
    RECORD_WITHDRAWAL_SQL,
    WITHDRAW_APPLICATION_SQL,
    WITHDRAWAL_REASON,
    router,
)
from cv_match_ranking import router as ranking_router
from staff import require_recruiter, router as staff_router
from vacancy_criteria import SavedSkill


OWNER, OTHER_CANDIDATE, APPLICATION, RECRUITER, VACANCY, APPROVAL = (
    UUID(int=number) for number in (1, 2, 22, 23, 24, 25)
)
WITHDRAW_URL = f"/api/me/applications/{APPLICATION}/withdraw"
VACANCY_URL = f"/api/staff/recruiter/vacancies/{VACANCY}"
SUBMITTED_AT = datetime(2026, 12, 17, tzinfo=UTC)


class ApplicationWithdrawalTests(unittest.TestCase):
    def setUp(self):
        self.api = FastAPI()
        self.api.include_router(router)
        self.client = self.enterContext(TestClient(self.api))
        self.api.dependency_overrides[get_my_account] = lambda: SimpleNamespace(id=OWNER)
        self.connection = Mock()
        self.transaction = MagicMock()
        self.connection.transaction.return_value = self.transaction
        self.lock_result = self.connection.execute.return_value
        self.lock_result.fetchone.return_value = ("submitted",)
        self.db = self.enterContext(
            patch("application_withdrawals.db_connection", return_value=nullcontext(self.connection))
        )
        self.cancel_interviews = self.enterContext(patch("application_withdrawals.cancel_future_interviews"))

    def test_owner_can_withdraw_and_record_one_stage_event(self):
        response = self.client.post(WITHDRAW_URL)

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"application_id": str(APPLICATION), "status": "withdrawn"})
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(self.connection.execute.call_args_list, [
            call(LOCK_APPLICATION_SQL, (APPLICATION, OWNER)),
            call(WITHDRAW_APPLICATION_SQL, (APPLICATION, OWNER)),
            call(RECORD_WITHDRAWAL_SQL, (APPLICATION, OWNER, "submitted", WITHDRAWAL_REASON)),
        ])
        self.transaction.__exit__.assert_called_once_with(None, None, None)
        self.cancel_interviews.assert_called_once_with(self.connection, APPLICATION, OWNER, "The application was withdrawn.")

    def test_screening_and_shortlisted_applications_can_be_withdrawn(self):
        for stage in ("screening", "shortlisted"):
            with self.subTest(stage=stage):
                self.lock_result.fetchone.return_value = (stage,)
                response = self.client.post(WITHDRAW_URL)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(
                    self.connection.execute.call_args,
                    call(RECORD_WITHDRAWAL_SQL, (APPLICATION, OWNER, stage, WITHDRAWAL_REASON)),
                )

    def test_retry_of_a_completed_withdrawal_does_not_append_history(self):
        self.lock_result.fetchone.return_value = ("withdrawn",)
        response = self.client.post(WITHDRAW_URL)

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "withdrawn")
        self.connection.execute.assert_called_once_with(LOCK_APPLICATION_SQL, (APPLICATION, OWNER))
        self.cancel_interviews.assert_not_called()

    def test_identity_comes_from_sign_in_and_another_candidates_record_is_private(self):
        self.api.dependency_overrides[get_my_account] = lambda: SimpleNamespace(id=OTHER_CANDIDATE)
        self.lock_result.fetchone.return_value = None
        response = self.client.post(WITHDRAW_URL, json={"candidate_id": str(OWNER)})

        self.assertEqual(response.status_code, 404, response.text)
        self.assertEqual(response.json(), {"detail": "Application not found."})
        self.connection.execute.assert_called_once_with(LOCK_APPLICATION_SQL, (APPLICATION, OTHER_CANDIDATE))

    def test_rejected_and_other_non_active_stages_return_conflict(self):
        for stage in ("rejected", "selected"):
            with self.subTest(stage=stage):
                self.connection.execute.reset_mock()
                self.lock_result.fetchone.return_value = (stage,)
                response = self.client.post(WITHDRAW_URL)
                self.assertEqual(response.status_code, 409, response.text)
                self.connection.execute.assert_called_once_with(LOCK_APPLICATION_SQL, (APPLICATION, OWNER))

    def test_signed_out_request_is_rejected_before_database_access(self):
        del self.api.dependency_overrides[get_my_account]
        response = self.client.post(WITHDRAW_URL)

        self.assertEqual(response.status_code, 401, response.text)
        self.db.assert_not_called()

    def test_history_failure_exits_transaction_with_error_and_returns_generic_503(self):
        self.connection.execute.side_effect = [
            self.lock_result, Mock(), psycopg.OperationalError("private database detail"),
        ]
        response = self.client.post(WITHDRAW_URL)

        self.assertEqual(response.status_code, 503, response.text)
        self.assertNotIn("private database detail", response.text)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertIs(self.transaction.__exit__.call_args.args[0], psycopg.OperationalError)


class WithdrawalRecruiterTests(unittest.TestCase):
    def setUp(self):
        self.api = FastAPI()
        self.api.include_router(ranking_router)
        self.api.include_router(staff_router)
        self.api.dependency_overrides[require_recruiter] = lambda: SimpleNamespace(id=RECRUITER)
        self.client = self.enterContext(TestClient(self.api))
        self.connection = Mock()
        self.execute_result = self.connection.execute.return_value
        self.enterContext(
            patch("cv_match_ranking.match_transaction", return_value=nullcontext(self.connection))
        )
        approval = SimpleNamespace(
            id=APPROVAL, version=1,
            criteria=[SavedSkill(name="Python", priority="must_have", source_excerpt="")],
        )
        self.approval = self.enterContext(patch("cv_match_ranking.read_approved_criteria", return_value=approval))

    def test_withdrawn_application_with_saved_score_is_unranked(self):
        self.execute_result.fetchall.return_value = [
            (APPLICATION, "Synthetic Withdrawn", SUBMITTED_AT + timedelta(minutes=1), "withdrawn", False, True, True, 100, "accepted", False),
            (UUID(int=101), "Synthetic Active", SUBMITTED_AT, "screening", False, True, True, 83, "accepted", False),
            (UUID(int=102), "Synthetic Zero", SUBMITTED_AT, "submitted", False, True, True, 0, "accepted", False),
        ]
        response = self.client.get(f"{VACANCY_URL}/ranked-applicants")

        self.assertEqual(response.status_code, 200, response.text)
        active, zero, withdrawn = response.json()
        self.assertEqual((active["match_score"], active["match_rank"]), (83, 1))
        self.assertEqual((zero["match_score"], zero["match_rank"]), (0, 2))
        self.assertEqual(withdrawn["match_status"], "withdrawn")
        self.assertIsNone(withdrawn["match_score"])
        self.assertIsNone(withdrawn["match_rank"])
        self.assertIsNone(withdrawn["criteria_version"])

    def test_withdrawn_filter_works_without_a_profile_or_approval(self):
        self.approval.return_value = None
        self.execute_result.fetchall.return_value = [
            (APPLICATION, "Synthetic Withdrawn", SUBMITTED_AT, "withdrawn", False, False, False, None, "accepted", False),
            (UUID(int=101), "Synthetic Active", SUBMITTED_AT, "screening", False, True, False, None, "accepted", False),
        ]
        response = self.client.get(f"{VACANCY_URL}/ranked-applicants", params={"stage": "withdrawn"})

        self.assertEqual(response.status_code, 200, response.text)
        [row] = response.json()
        self.assertEqual(row["application_id"], str(APPLICATION))
        self.assertEqual(row["match_status"], "withdrawn")

    def test_recruiter_with_stale_stage_cannot_advance_withdrawn_application(self):
        self.execute_result.fetchone.return_value = ("withdrawn",)
        self.connection.transaction.return_value = nullcontext()
        with patch("staff.db_connection", return_value=nullcontext(self.connection)):
            response = self.client.patch(
                f"{VACANCY_URL}/applicants/{APPLICATION}/stage",
                json={"expected_status": "submitted", "status": "screening", "reason": "Synthetic check"},
            )

        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.connection.execute.call_count, 1)


if __name__ == "__main__":
    unittest.main()
