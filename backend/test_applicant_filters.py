import unittest
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from account import get_my_account
from applicant_filters import read_applicant_filters
from cv_match_ranking import READ_RANKED_APPLICANTS_WITH_SKILLS_SQL, router as ranking_router
from cv_match_scoring import SCORER_VERSION
from staff import require_recruiter, router as staff_router
from vacancy_criteria import SavedSkill


RECRUITER, VACANCY, APPROVAL = (UUID(int=number) for number in (1, 24, 25))
SUBMITTED = datetime(2026, 12, 17, tzinfo=UTC)
PATH = f"/api/staff/recruiter/vacancies/{VACANCY}"


def cv_skills(*labels):
    return [{"text": label, "page": 1} for label in labels]


def listed(number, name, stage="submitted", review=False):
    return (UUID(int=number), name, SUBMITTED + timedelta(minutes=number), stage, review)


class ApplicantFiltersTests(unittest.TestCase):
    def setUp(self):
        self.api = FastAPI()
        self.api.include_router(staff_router)
        self.api.include_router(ranking_router)
        self.api.dependency_overrides[require_recruiter] = lambda: SimpleNamespace(id=RECRUITER)
        self.client = self.enterContext(TestClient(self.api))

        self.regular_db = Mock()
        self.regular_result = self.regular_db.execute.return_value
        self.enterContext(patch("staff.db_connection", return_value=nullcontext(self.regular_db)))
        self.ranked_db = Mock()
        self.ranked_result = self.ranked_db.execute.return_value
        self.enterContext(patch("cv_match_ranking.match_transaction", return_value=nullcontext(self.ranked_db)))
        approval = SimpleNamespace(
            id=APPROVAL, version=1,
            criteria=[SavedSkill(name="Python", priority="must_have", source_excerpt="")],
        )
        self.read_approval = self.enterContext(patch("cv_match_ranking.read_approved_criteria", return_value=approval))

    def test_name_and_stage_are_combined_and_preserve_newest_order(self):
        self.regular_result.fetchall.return_value = [
            listed(103, "Sarah Perera", "submitted"),
            listed(102, "Amal Perera", "screening"),
            listed(101, "Nimal Herath", "screening"),
        ]
        response = self.client.get(f"{PATH}/applicants", params={"q": "  pErErA  ", "stage": "screening"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([row["candidate_name"] for row in response.json()], ["Amal Perera"])
        statement, parameters = self.regular_db.execute.call_args.args
        self.assertNotIn("filter_skills", statement)
        self.assertEqual(parameters, (RECRUITER, VACANCY))

    def test_skill_is_exact_and_does_not_expose_profile_data(self):
        self.regular_result.fetchall.return_value = [
            (*listed(104, "Exact skill"), cv_skills("Python, C++")),
            (*listed(103, "Similar text"), cv_skills("C++Builder")),
            (*listed(102, "Manual review", review=True), None),
            (*listed(101, "No profile"), None),
        ]
        response = self.client.get(f"{PATH}/applicants", params={"skill": " c++ "})
        self.assertEqual(response.status_code, 200, response.text)
        [row] = response.json()
        self.assertEqual(row["candidate_name"], "Exact skill")
        self.assertEqual(set(row), {"application_id", "candidate_name", "submitted_at", "status", "cv_needs_review"})
        sql = self.regular_db.execute.call_args.args[0]
        self.assertIn("coalesce(profile.recruiter_profile, profile.profile)", sql)
        self.assertIn("and profile.skills_verified", sql)
        self.assertIn("no-store", response.headers["cache-control"])

    def test_skill_filter_uses_the_same_alias_and_negation_rules_as_scoring(self):
        filters = read_applicant_filters(skill="Kubernetes")
        self.assertTrue(filters.matches("Test", "submitted", cv_skills("K8s, Docker")))
        self.assertFalse(filters.matches("Test", "submitted", cv_skills("No experience with Docker, K8s")))
        self.assertFalse(filters.matches("Test", "submitted", cv_skills("Kubernetes-like tools")))

    def test_incomplete_or_malformed_cv_skills_are_ignored(self):
        filters = read_applicant_filters(q=" ALEX ", skill="SQL")
        self.assertTrue(filters.matches("Alex Perera", "submitted", cv_skills("sql")))
        self.assertFalse(filters.matches("Alex Perera", "submitted", cv_skills("PostgreSQL")))
        self.assertFalse(filters.matches("Alex Perera", "submitted", [None, "SQL", {"text": 123}]))
        self.assertFalse(filters.matches("Alex Perera", "submitted", {"text": "SQL"}))

    def test_assigned_vacancy_with_no_match_is_an_empty_list(self):
        self.regular_result.fetchall.return_value = [listed(101, "Test Applicant")]
        response = self.client.get(f"{PATH}/applicants", params={"q": "different"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), [])

    def test_assigned_empty_vacancy_is_an_empty_list(self):
        self.regular_result.fetchall.return_value = [(None, None, None, None, False, None)]
        response = self.client.get(f"{PATH}/applicants", params={"skill": "Python"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), [])

    def test_ranked_filter_keeps_tie_rank_zero_and_unscored_state(self):
        self.ranked_result.fetchall.return_value = [
            (*listed(106, "No current score", "screening"), True, False, None, cv_skills("HTML")),
            (*listed(105, "Zero coverage", "screening"), True, True, 0, cv_skills("HTML")),
            (*listed(104, "Tied match", "screening"), True, True, 86, cv_skills("HTML")),
            (*listed(103, "Other tied match"), True, True, 86, cv_skills("Python")),
        ]
        self.ranked_result.fetchall.return_value = [
            (*row[:8], "accepted", False, *row[8:]) for row in self.ranked_result.fetchall.return_value
        ]
        response = self.client.get(f"{PATH}/ranked-applicants", params={"stage": "screening", "skill": "HTML"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            [(row["candidate_name"], row["match_rank"], row["match_score"]) for row in response.json()],
            [("Tied match", 1, 86), ("Zero coverage", 3, 0), ("No current score", None, None)],
        )
        self.ranked_db.execute.assert_called_once_with(
            READ_RANKED_APPLICANTS_WITH_SKILLS_SQL, (APPROVAL, APPROVAL, SCORER_VERSION, VACANCY)
        )
        self.assertEqual(response.headers["cache-control"], "private, no-store")

    def test_skill_filter_does_not_require_criteria_approval(self):
        self.read_approval.return_value = None
        self.ranked_result.fetchall.return_value = [
            (*listed(101, "Parsed CV"), True, False, None, cv_skills("Docker")),
        ]
        self.ranked_result.fetchall.return_value = [
            (*row[:8], "accepted", False, *row[8:]) for row in self.ranked_result.fetchall.return_value
        ]
        response = self.client.get(f"{PATH}/ranked-applicants", params={"skill": "Docker"})
        self.assertEqual(response.status_code, 200, response.text)
        [row] = response.json()
        self.assertEqual(row["match_status"], "no_approved_criteria")
        self.assertIsNone(row["match_rank"])

    def test_filters_do_not_grant_access_to_an_unassigned_vacancy(self):
        self.regular_result.fetchall.return_value = []
        self.read_approval.side_effect = HTTPException(404, "Vacancy not found.")
        for resource in ("applicants", "ranked-applicants"):
            with self.subTest(resource=resource):
                response = self.client.get(f"{PATH}/{resource}", params={"skill": "Python"})
                self.assertEqual(response.status_code, 404, response.text)
        self.ranked_db.execute.assert_not_called()

    def test_candidate_role_cannot_use_either_filtered_endpoint(self):
        del self.api.dependency_overrides[require_recruiter]
        self.api.dependency_overrides[get_my_account] = lambda: SimpleNamespace(id=UUID(int=57))
        self.regular_result.fetchone.return_value = None
        for resource in ("applicants", "ranked-applicants"):
            with self.subTest(resource=resource):
                response = self.client.get(f"{PATH}/{resource}", params={"q": "applicant"})
                self.assertEqual(response.status_code, 403, response.text)
        self.regular_result.fetchall.assert_not_called()
        self.ranked_db.execute.assert_not_called()

    def test_long_query_is_rejected_before_reading_applicants(self):
        response = self.client.get(f"{PATH}/applicants", params={"q": "x" * 121})
        self.assertEqual(response.status_code, 422, response.text)
        self.regular_db.execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
