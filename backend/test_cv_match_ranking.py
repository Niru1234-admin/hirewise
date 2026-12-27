import unittest
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from account import get_my_account
from cv_match_ranking import READ_RANKED_APPLICANTS_SQL, router
from cv_match_scoring import SCORER_VERSION
from staff import require_recruiter, router as staff_router
from vacancy_criteria import (
    ASSIGNED_VACANCY_SQL,
    READ_DRAFT_SQL,
    READ_LATEST_VERSION_SQL,
    criteria_key,
)

RECRUITER, VACANCY, DRAFT, APPROVAL, NEXT_APPROVAL = (UUID(int=n) for n in range(33, 38))
SUBMITTED = datetime(2026, 12, 17, 1, tzinfo=UTC)
DESCRIPTION = "Required skills: Python and SQL. Nice-to-have skills: Git and Docker."
CRITERIA = [
    {"name": "Python", "priority": "must_have", "source_excerpt": ""},
    {"name": "SQL", "priority": "must_have", "source_excerpt": ""},
    {"name": "Git", "priority": "nice_to_have", "source_excerpt": ""},
    {"name": "Docker", "priority": "nice_to_have", "source_excerpt": ""},
]


def applicant(number, score=None, *, stage="submitted", ready=True, needs_review=False, stored=None):
    if stored is None:
        stored = score is not None
    return (
        UUID(int=number), f"Synthetic Applicant {number}", SUBMITTED + timedelta(minutes=number),
        stage, needs_review, ready, stored, score, "accepted", False,
    )


class CvMatchRankingTests(unittest.TestCase):
    def setUp(self):
        self.api = FastAPI()
        self.api.include_router(staff_router)
        self.api.include_router(router)
        self.api.dependency_overrides[require_recruiter] = lambda: SimpleNamespace(id=RECRUITER)
        self.client = TestClient(self.api)
        self.addCleanup(self.client.close)
        self.path = f"/api/staff/recruiter/vacancies/{VACANCY}/ranked-applicants"
        self.assigned = True
        self.draft = (DRAFT, CRITERIA, None, 1)
        self.approval = (APPROVAL, 1, DRAFT, 1, SUBMITTED, CRITERIA)
        self.expected_approval = APPROVAL
        self.applicants = []
        self.connection = Mock()
        self.connection.transaction.return_value = nullcontext()
        self.connection.execute.side_effect = self.execute
        database = patch("cv_match_scores.db_connection", return_value=nullcontext(self.connection))
        self.database = database.start()
        self.addCleanup(database.stop)

    def execute(self, statement, params=()):
        if statement == "set transaction isolation level repeatable read":
            return None
        if statement == ASSIGNED_VACANCY_SQL:
            match = self.assigned and params == (RECRUITER, VACANCY)
            return Mock(**{"fetchone.return_value": (DESCRIPTION,) if match else None})
        if statement == READ_DRAFT_SQL:
            self.assertEqual(params, criteria_key(VACANCY, DESCRIPTION))
            return Mock(**{"fetchone.return_value": self.draft})
        if statement == READ_LATEST_VERSION_SQL:
            self.assertEqual(params, (VACANCY,))
            return Mock(**{"fetchone.return_value": self.approval})
        if statement == READ_RANKED_APPLICANTS_SQL:
            self.assertEqual(params, (self.expected_approval, self.expected_approval, SCORER_VERSION, VACANCY))
            return Mock(**{"fetchall.return_value": self.applicants})
        self.fail(f"Unexpected statement {statement}")

    def get_rows(self):
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        return response.json()

    def test_order_ties_zero_and_manual_review(self):
        self.applicants = [
            applicant(106, ready=False, needs_review=True),
            applicant(105, 83),
            applicant(104),
            applicant(103, 0),
            applicant(102, 83, stage="screening"),
            applicant(101, 100),
        ]
        rows = self.get_rows()
        self.assertEqual([UUID(row["application_id"]).int for row in rows], [101, 105, 102, 103, 106, 104])
        self.assertEqual([row["match_score"] for row in rows], [100, 83, 83, 0, None, None])
        self.assertEqual([row["match_rank"] for row in rows], [1, 2, 2, 4, None, None])
        self.assertEqual([row["match_status"] for row in rows], [
            "ready", "ready", "ready", "ready", "profile_unavailable", "not_scored",
        ])
        self.assertEqual(rows[2]["status"], "screening")
        self.assertTrue(rows[4]["cv_needs_review"])
        self.assertEqual(rows[0]["criteria_version"], 1)
        self.assertNotIn("evidence", rows[0])
        self.assertEqual(self.connection.execute.call_count, 5)

    def test_assigned_empty_vacancy(self):
        self.assertEqual(self.get_rows(), [])

    def test_no_approval_or_edited_draft_suppresses_scores(self):
        self.expected_approval = None
        self.applicants = [applicant(102), applicant(101, ready=False)]
        for draft, approval in (
            (self.draft, None),
            ((DRAFT, CRITERIA, CRITERIA, 2), self.approval),
            (None, self.approval),
        ):
            with self.subTest(draft=draft, approval=approval):
                self.draft, self.approval = draft, approval
                ready, unavailable = self.get_rows()
                self.assertEqual(ready["match_status"], "no_approved_criteria")
                self.assertEqual(unavailable["match_status"], "profile_unavailable")
                self.assertIsNone(ready["match_score"])
                self.assertIsNone(ready["criteria_version"])

    def test_read_switches_to_the_new_approval(self):
        self.applicants = [applicant(101, 83)]
        self.assertEqual(self.get_rows()[0]["match_rank"], 1)
        updated = [*CRITERIA, {"name": "Linux", "priority": "nice_to_have", "source_excerpt": ""}]
        self.draft = (DRAFT, CRITERIA, updated, 2)
        self.approval = (NEXT_APPROVAL, 2, DRAFT, 2, SUBMITTED, updated)
        self.expected_approval = NEXT_APPROVAL
        self.applicants = [applicant(101)]
        [row] = self.get_rows()
        self.assertEqual(row["match_status"], "not_scored")
        self.assertEqual(row["criteria_version"], 2)
        self.assertIsNone(row["match_rank"])

    def test_old_score_is_hidden_while_skill_verification_is_pending(self):
        self.applicants = [applicant(101, 100, needs_review=True), applicant(102, 50)]
        scored, pending = self.get_rows()
        self.assertEqual(scored["match_rank"], 1)
        self.assertEqual(pending["match_status"], "skills_review_required")
        self.assertTrue(pending["cv_needs_review"])
        self.assertIsNone(pending["match_score"])
        self.assertIsNone(pending["match_rank"])

    def test_open_vocabulary_approved_criteria_can_display_current_scores(self):
        criteria = [{"name": "Figma", "priority": "must_have", "source_excerpt": ""}]
        self.draft = (DRAFT, criteria, None, 1)
        self.approval = (APPROVAL, 1, DRAFT, 1, SUBMITTED, criteria)
        self.applicants = [applicant(101, 100), applicant(102)]
        scored, unscored = self.get_rows()
        self.assertEqual((scored["match_status"], scored["match_score"]), ("ready", 100))
        self.assertEqual(unscored["match_status"], "not_scored")

    def test_unsupported_approved_criteria(self):
        criteria = [{"name": "Gender", "priority": "must_have", "source_excerpt": ""}]
        self.draft = (DRAFT, criteria, None, 1)
        self.approval = (APPROVAL, 1, DRAFT, 1, SUBMITTED, criteria)
        self.expected_approval = None
        self.applicants = [applicant(101)]
        [row] = self.get_rows()
        self.assertEqual(row["match_status"], "unsupported_criteria")
        self.assertIsNone(row["match_rank"])

    def test_invalid_saved_score_is_unavailable(self):
        for invalid in (None, "83", 83.5, 101, -1, True):
            with self.subTest(score=invalid):
                self.applicants = [applicant(101, invalid, stored=True), applicant(100, 0)]
                scored, invalid_row = self.get_rows()
                self.assertEqual(scored["match_score"], 0)
                self.assertEqual(invalid_row["match_status"], "score_unavailable")
                self.assertIsNone(invalid_row["match_score"])

    def test_unassigned_vacancy_returns_404_before_applicant_read(self):
        self.assigned = False
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.connection.execute.call_count, 2)

    def test_candidate_denied_before_ranking_read(self):
        self.api.dependency_overrides.pop(require_recruiter)
        self.api.dependency_overrides[get_my_account] = lambda: SimpleNamespace(id=UUID(int=900))
        role_lookup = Mock(**{"execute.return_value.fetchone.return_value": None})
        with patch("staff.db_connection", return_value=nullcontext(role_lookup)):
            self.assertEqual(self.client.get(self.path).status_code, 403)
        self.database.assert_not_called()

    def test_signed_out_denied_before_ranking_read(self):
        def signed_out():
            raise HTTPException(401, "Sign in required.")

        self.api.dependency_overrides.pop(require_recruiter)
        self.api.dependency_overrides[get_my_account] = signed_out
        self.assertEqual(self.client.get(self.path).status_code, 401)
        self.database.assert_not_called()

    def test_database_error_is_retryable(self):
        self.database.side_effect = psycopg.OperationalError("private database details")
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertNotIn("private database details", response.text)

    def test_regular_applicant_list_retains_its_response_shape(self):
        normal = Mock(**{"execute.return_value.fetchall.return_value": [
            (UUID(int=101), "Synthetic Applicant 101", SUBMITTED, "screening", True),
        ]})
        with patch("staff.db_connection", return_value=nullcontext(normal)):
            response = self.client.get(self.path.replace("/ranked-applicants", "/applicants"))
        self.assertEqual(response.status_code, 200)
        [row] = response.json()
        self.assertEqual(row["status"], "screening")
        self.assertTrue(row["cv_needs_review"])
        self.assertNotIn("match_score", row)
