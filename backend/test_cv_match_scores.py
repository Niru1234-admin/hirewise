import unittest
from contextlib import nullcontext
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from account import get_my_account
from cv_match_scores import INSERT_MATCH_SQL, READ_MATCH_SQL, router
from cv_match_scoring import SCORER_VERSION
from staff import require_recruiter
from vacancy_criteria import (
    ASSIGNED_VACANCY_SQL,
    READ_DRAFT_SQL,
    READ_LATEST_VERSION_SQL,
    criteria_key,
)

RECRUITER, VACANCY, APPLICATION, UPLOAD, DRAFT, APPROVAL, CV_REVISION = (
    UUID(int=number) for number in range(1, 8)
)
DESCRIPTION = "Required skills: Python and SQL. Nice-to-have skill: Git."
APPROVED_AT = datetime(2026, 12, 16, 12, tzinfo=UTC)
CRITERIA = [
    {"name": "Python", "priority": "must_have", "source_excerpt": ""},
    {"name": "SQL", "priority": "must_have", "source_excerpt": ""},
    {"name": "Git", "priority": "nice_to_have", "source_excerpt": ""},
]
PROFILE = {
    "skills": [
        {"text": "PYTHON, ｇｉｔ", "page": 1},
        {"text": "Python", "page": 1},
        {"text": "PostgreSQL", "page": 2},
        {"text": "No experience with SQL", "page": 2},
    ],
    "qualifications": [{"text": "SQL", "page": 1}],
    "experience": [{"text": "SQL", "page": 2}],
}


class MatchScoreTests(unittest.TestCase):
    def setUp(self):
        api = FastAPI()
        api.include_router(router)
        api.dependency_overrides[require_recruiter] = lambda: SimpleNamespace(id=RECRUITER)
        self.api = api
        self.client = TestClient(api)
        self.addCleanup(self.client.close)
        self.path = (
            f"/api/staff/recruiter/vacancies/{VACANCY}/applicants/"
            f"{APPLICATION}/cv-profile/match-score"
        )
        self.source = (UPLOAD, "test.pdf", "parsed", PROFILE, None, CV_REVISION, False, True)
        self.draft = (DRAFT, CRITERIA, None, 1)
        self.approval = (APPROVAL, 1, DRAFT, 1, APPROVED_AT, CRITERIA)
        self.saved = {}
        self.simulate_race = False
        self.connection = Mock()
        self.connection.transaction.return_value = nullcontext()
        self.connection.execute.side_effect = self.execute
        database = patch(
            "cv_match_scores.db_connection", side_effect=lambda: nullcontext(self.connection)
        )
        self.database = database.start()
        self.addCleanup(database.stop)

    def execute(self, statement, parameters=()):
        row = None
        if statement == "set transaction isolation level repeatable read":
            return None
        if "left join hirewise.application_cv_profiles" in statement:
            row = (*self.source, "accepted", None) if parameters == (RECRUITER, VACANCY, APPLICATION) else None
        elif statement == ASSIGNED_VACANCY_SQL:
            self.assertEqual(parameters, (RECRUITER, VACANCY))
            row = (DESCRIPTION,)
        elif statement == READ_DRAFT_SQL:
            self.assertEqual(parameters, criteria_key(VACANCY, DESCRIPTION))
            row = self.draft
        elif statement == READ_LATEST_VERSION_SQL:
            self.assertEqual(parameters, (VACANCY,))
            row = self.approval
        elif "criteria_version_id is distinct from" in statement:
            row = (any(key[0] == parameters[0] and key[2] != parameters[1] for key in self.saved),)
        elif statement == READ_MATCH_SQL:
            row = (self.saved[parameters],) if parameters in self.saved else None
        elif statement == INSERT_MATCH_SQL:
            self.saved.setdefault(parameters[:-1], parameters[-1].obj)
            if self.simulate_race:
                raise psycopg.errors.SerializationFailure()
        else:
            self.fail(f"Unexpected statement {statement}")
        return Mock(**{"fetchone.return_value": row})

    def assert_score(self, response, percent, matched, total):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        result = response.json()
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["score"], percent)
        self.assertEqual(result["matched_weight"], matched)
        self.assertEqual(result["total_weight"], total)
        self.assertNotIn("evidence", result)
        return result

    def test_get_needs_an_explicit_calculation(self):
        response = self.client.get(self.path)
        self.assertEqual(response.json(), {
            "status": "not_scored",
            "cv_revision": str(CV_REVISION),
            "criteria_version_id": str(APPROVAL),
            "criteria_version": 1,
            "scorer_version": SCORER_VERSION,
        })
        self.assertFalse(self.saved)

    def test_weighted_score_uses_only_exact_skill_evidence_and_reloads(self):
        first = self.client.post(self.path)
        result = self.assert_score(first, 60, 3, 5)
        self.assertEqual(self.client.post(self.path).json(), result)
        self.assertEqual(self.client.get(self.path).json(), result)
        self.assertEqual(len(self.saved), 1)
        stored = self.saved[(APPLICATION, CV_REVISION, APPROVAL, SCORER_VERSION)]
        self.assertEqual(stored["evidence"], [
            {"criterion": "Python", "priority": "must_have", "status": "supported", "pages": [1]},
            {"criterion": "SQL", "priority": "must_have", "status": "missing_evidence", "pages": []},
            {"criterion": "Git", "priority": "nice_to_have", "status": "supported", "pages": [1]},
        ])

    def test_corrected_cv_requires_a_fresh_score(self):
        self.assert_score(self.client.post(self.path), 60, 3, 5)
        revised = uuid4()
        corrected = {**PROFILE, "skills": [*PROFILE["skills"], {"text": "SQL", "page": 1}]}
        self.source = (UPLOAD, "test.pdf", "parsed", corrected, None, revised, True, True)
        self.assertEqual(self.client.get(self.path).json()["status"], "not_scored")
        result = self.assert_score(self.client.post(self.path), 100, 5, 5)
        self.assertEqual(result["cv_revision"], str(revised))
        self.assertEqual(len(self.saved), 2)

    def test_a_draft_edit_blocks_scoring_until_reapproval(self):
        self.assert_score(self.client.post(self.path), 60, 3, 5)
        changed = [*CRITERIA, {"name": "Docker", "priority": "nice_to_have", "source_excerpt": ""}]
        self.draft = (DRAFT, CRITERIA, changed, 2)
        for request in (self.client.get, self.client.post):
            self.assertEqual(request(self.path).json(), {"status": "outdated", "can_calculate": False})
        self.assertEqual(len(self.saved), 1)
        new_approval = uuid4()
        self.approval = (new_approval, 2, DRAFT, 2, APPROVED_AT, changed)
        self.assertEqual(self.client.get(self.path).json()["status"], "outdated")
        result = self.assert_score(self.client.post(self.path), 50, 3, 6)
        self.assertEqual(result["criteria_version_id"], str(new_approval))
        self.assertEqual(result["criteria_version"], 2)
        self.assertEqual(len(self.saved), 2)

    def test_missing_current_approval_returns_unavailable(self):
        for draft, approval in ((self.draft, None), (None, self.approval)):
            with self.subTest(draft=draft is not None):
                self.draft, self.approval = draft, approval
                self.assertEqual(
                    self.client.post(self.path).json(), {"status": "no_approved_criteria"}
                )
        self.assertFalse(self.saved)

    def test_unparsed_and_manual_review_profiles_have_no_score(self):
        for status in (None, "needs_review"):
            with self.subTest(status=status):
                self.source = (UPLOAD, "test.pdf", status, None, None, None, False, False)
                self.assertEqual(
                    self.client.post(self.path).json(), {"status": "profile_unavailable"}
                )
        self.assertFalse(self.saved)

    def test_unsupported_criterion_stays_in_scope_for_both_methods(self):
        unsupported = [*CRITERIA, {"name": "Gender", "priority": "must_have", "source_excerpt": ""}]
        self.draft = (DRAFT, unsupported, None, 1)
        self.approval = (APPROVAL, 1, DRAFT, 1, APPROVED_AT, unsupported)
        for request in (self.client.get, self.client.post):
            self.assertEqual(request(self.path).json(), {"status": "unsupported_criteria"})
        self.assertFalse(self.saved)

    def test_open_vocabulary_alias_matches_and_old_scores_are_not_reused(self):
        criteria = [
            {"name": "Kubernetes", "priority": "must_have", "source_excerpt": ""},
            {"name": "Figma", "priority": "nice_to_have", "source_excerpt": ""},
        ]
        profile = {**PROFILE, "skills": [{"text": "K8s", "page": 2}]}
        self.source = (UPLOAD, "test.pdf", "parsed", profile, None, CV_REVISION, False, True)
        self.draft = (DRAFT, criteria, None, 1)
        self.approval = (APPROVAL, 1, DRAFT, 1, APPROVED_AT, criteria)
        self.saved[(APPLICATION, CV_REVISION, APPROVAL, "exact-skills-v1")] = {"score": 100}
        self.assertEqual(self.client.get(self.path).json()["status"], "not_scored")
        self.assert_score(self.client.post(self.path), 67, 2, 3)
        self.assertEqual(len(self.saved), 2)

    def test_legacy_profiles_and_scores_are_held_for_review(self):
        for corrected in (True, False):
            with self.subTest(corrected=corrected):
                self.source = (*self.source[:-2], corrected, False)
                key = (APPLICATION, CV_REVISION, APPROVAL, SCORER_VERSION)
                self.saved[key] = {"score": 100}
                for request in (self.client.get, self.client.post):
                    self.assertEqual(request(self.path).json(), {"status": "skills_review_required"})
                self.assertEqual(self.saved, {key: {"score": 100}})

    def test_empty_skill_coverage_returns_zero(self):
        profile = {**PROFILE, "skills": []}
        self.source = (UPLOAD, "test.pdf", "parsed", profile, None, CV_REVISION, False, True)
        self.assert_score(self.client.post(self.path), 0, 0, 5)

    def test_other_vacancy_and_unassigned_recruiter_receive_404(self):
        wrong_path = self.path.replace(str(VACANCY), str(uuid4()))
        self.assertEqual(self.client.get(wrong_path).status_code, 404)
        self.api.dependency_overrides[require_recruiter] = lambda: SimpleNamespace(id=uuid4())
        self.assertEqual(self.client.post(self.path).status_code, 404)
        self.assertFalse(self.saved)

    def test_candidate_cannot_reach_match_queries(self):
        self.api.dependency_overrides.pop(require_recruiter)
        self.api.dependency_overrides[get_my_account] = lambda: SimpleNamespace(id=uuid4())
        with patch("staff.db_connection", return_value=nullcontext(Mock(
            **{"execute.return_value.fetchone.return_value": None}
        ))):
            response = self.client.post(self.path)
        self.assertEqual(response.status_code, 403)
        self.database.assert_not_called()

    def test_signed_out_request_cannot_reach_match_queries(self):
        def signed_out():
            raise HTTPException(401, "Sign in required.")

        self.api.dependency_overrides.pop(require_recruiter)
        self.api.dependency_overrides[get_my_account] = signed_out
        self.assertEqual(self.client.get(self.path).status_code, 401)
        self.database.assert_not_called()

    def test_serialization_retry_returns_the_concurrent_result(self):
        self.simulate_race = True
        self.assert_score(self.client.post(self.path), 60, 3, 5)
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(self.database.call_count, 2)

    def test_database_failure_returns_retryable_error(self):
        self.database.side_effect = psycopg.OperationalError("private details")
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private details", response.text)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
