import unittest
from contextlib import nullcontext
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient

from account import get_my_account
from cv_match_evidence import CLEAR_REVIEW_SQL, READ_REVIEWS_SQL, SAVE_REVIEW_SQL, router
from cv_match_scores import READ_MATCH_SQL, router as match_score_router
from cv_match_scoring import SCORER_VERSION, score_cv_skills, supported_criteria
from cv_profiles import ExtractedCv
from staff import require_recruiter
from vacancy_criteria import (
    ASSIGNED_VACANCY_SQL,
    READ_DRAFT_SQL,
    READ_LATEST_VERSION_SQL,
    SavedSkill,
    criteria_key,
)

RECRUITER, VACANCY, APPLICATION, UPLOAD, DRAFT, APPROVAL, CV_REVISION = (
    UUID(int=number) for number in range(32, 39)
)
PROCESSED_AT = datetime(2026, 12, 16, 16, tzinfo=UTC)
DESCRIPTION = "Required skills: Python and SQL. Nice-to-have skills: Git and Docker."
CRITERIA = [
    {"name": "Python", "priority": "must_have", "source_excerpt": ""},
    {"name": "SQL", "priority": "must_have", "source_excerpt": ""},
    {"name": "Git", "priority": "nice_to_have", "source_excerpt": ""},
    {"name": "Docker", "priority": "nice_to_have", "source_excerpt": ""},
]
PROFILE = {
    "skills": [
        {"text": "Python, Git, SQL", "page": 1},
        {"text": "Python", "page": 2},
        {"text": "No experience with Docker", "page": 2},
    ],
    "qualifications": [{"text": "Docker", "page": 1}],
    "experience": [],
}


class MatchEvidenceTests(unittest.TestCase):
    def setUp(self):
        api = FastAPI()
        api.include_router(match_score_router)
        api.include_router(router)
        api.dependency_overrides[require_recruiter] = lambda: SimpleNamespace(id=RECRUITER)
        self.api = api
        self.client = TestClient(api)
        self.addCleanup(self.client.close)
        self.score_path = (
            f"/api/staff/recruiter/vacancies/{VACANCY}/applicants/"
            f"{APPLICATION}/cv-profile/match-score"
        )
        self.path = self.score_path + "/evidence"
        self.source = (UPLOAD, "fictional.pdf", "parsed", PROFILE, None, CV_REVISION, True, True)
        self.draft = (DRAFT, CRITERIA, None, 4)
        self.approval = (APPROVAL, 3, DRAFT, 4, PROCESSED_AT, CRITERIA)
        criteria = supported_criteria([SavedSkill(**item) for item in CRITERIA])
        self.result = score_cv_skills(ExtractedCv.model_validate(PROFILE).skills, criteria)
        self.key = (APPLICATION, CV_REVISION, APPROVAL, SCORER_VERSION)
        self.scores = {self.key: self.result}
        self.reviews = {}
        self.writes = 0
        self.connection = Mock()
        self.connection.transaction.return_value = nullcontext()
        self.connection.execute.side_effect = self.execute
        database = patch("cv_match_scores.db_connection", return_value=nullcontext(self.connection))
        self.database = database.start()
        self.addCleanup(database.stop)

    def execute(self, statement, params=()):
        row = None
        if statement == "set transaction isolation level repeatable read":
            return None
        if "left join hirewise.application_cv_profiles" in statement:
            row = (*self.source, "accepted", None) if params == (RECRUITER, VACANCY, APPLICATION) else None
        elif statement == ASSIGNED_VACANCY_SQL:
            self.assertEqual(params, (RECRUITER, VACANCY))
            row = (DESCRIPTION,)
        elif statement == READ_DRAFT_SQL:
            self.assertEqual(params, criteria_key(VACANCY, DESCRIPTION))
            row = self.draft
        elif statement == READ_LATEST_VERSION_SQL:
            self.assertEqual(params, (VACANCY,))
            row = self.approval
        elif statement == READ_MATCH_SQL:
            row = (self.scores[params],) if params in self.scores else None
        elif statement == READ_REVIEWS_SQL:
            return Mock(**{"fetchall.return_value": [
                (key[-1], basis, confirmed_at)
                for key, (basis, confirmed_at, _) in self.reviews.items() if key[:-1] == params
            ]})
        elif statement == SAVE_REVIEW_SQL:
            self.reviews[params[:-2]] = (params[-2], PROCESSED_AT, params[-1])
            self.writes += 1
        elif statement == CLEAR_REVIEW_SQL:
            self.reviews.pop(params, None)
            self.writes += 1
        else:
            self.fail(f"Unexpected statement {statement}")
        return Mock(**{"fetchone.return_value": row})

    def patch_review(self, **changes):
        data = {
            "cv_revision": str(CV_REVISION),
            "criteria_version_id": str(APPROVAL),
            "scorer_version": SCORER_VERSION,
            "criterion": "Docker",
            "expected_basis": None,
            "basis": "candidate_confirmation",
        }
        return self.client.patch(self.path, json={**data, **changes})

    def rows(self, response):
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(response.json()["status"], "ready")
        return {row["criterion"]: row for row in response.json()["evidence"]}

    def test_reads_cv_evidence_for_an_existing_saved_score(self):
        rows = self.rows(self.client.get(self.path))
        self.assertEqual(rows["Python"]["pages"], [1, 2])
        self.assertEqual(rows["Python"]["references"], [
            {"page": 1, "text": "Python, Git, SQL"}, {"page": 2, "text": "Python"},
        ])
        self.assertEqual(rows["Python"]["matched_weight"], 2)
        self.assertEqual(rows["Git"]["matched_weight"], 1)
        docker = rows["Docker"]
        self.assertEqual((docker["status"], docker["weight"], docker["matched_weight"]),
                         ("missing_evidence", 1, 0))
        self.assertEqual(docker["references"], [])
        self.assertIsNone(docker["gap_review"])
        self.assertEqual(self.writes, 0)

    def test_unverified_profile_hides_existing_evidence(self):
        self.source = (*self.source[:-1], False)
        self.assertEqual(self.client.get(self.path).json(), {"status": "skills_review_required"})
        self.assertEqual(self.patch_review().status_code, 409)
        self.assertEqual(self.writes, 0)

    def test_project_mentions_are_unscored_and_page_referenced(self):
        profile = {**PROFILE, "experience": [
            {"text": "Built a deployment using Docker.", "page": 2},
            {"text": "No experience with Docker yet.", "page": 3},
            {"text": "Dockerfile maintenance", "page": 4},
            {"text": "Docker", "page": 4},
            {"text": "Technical Skills: Docker", "page": 4},
        ]}
        self.source = (UPLOAD, "fictional.pdf", "parsed", profile, None, CV_REVISION, True, True)
        row = self.rows(self.client.get(self.path))["Docker"]
        self.assertEqual(row["status"], "missing_evidence")
        self.assertEqual(row["matched_weight"], 0)
        self.assertEqual(row["context_references"], [
            {"page": 2, "text": "Built a deployment using Docker."},
            {"page": 3, "text": "No experience with Docker yet."},
        ])
        self.assertEqual(self.client.get(self.score_path).json()["score"], 83)

    def test_confirmation_persists_separately_from_the_score_and_replays(self):
        before = self.client.get(self.score_path).json()
        confirmed = self.rows(self.patch_review())["Docker"]
        self.assertEqual(confirmed["status"], "confirmed_gap")
        self.assertEqual(confirmed["gap_review"]["basis"], "candidate_confirmation")
        self.assertEqual(self.reviews[(*self.key, "Docker")][-1], RECRUITER)
        self.assertEqual(self.rows(self.client.get(self.path))["Docker"], confirmed)
        self.assertEqual(self.rows(self.patch_review())["Docker"], confirmed)
        self.assertEqual(self.writes, 1)
        self.assertEqual(self.client.get(self.score_path).json(), before)
        self.assertEqual(before["score"], 83)
        self.assertNotIn("evidence", before)

    def test_clearing_a_confirmation_restores_missing_evidence(self):
        self.rows(self.patch_review(basis="skills_assessment"))
        cleared = self.rows(self.patch_review(expected_basis="skills_assessment", basis=None))
        self.assertEqual(cleared["Docker"]["status"], "missing_evidence")
        self.assertIsNone(cleared["Docker"]["gap_review"])
        self.assertFalse(self.reviews)
        self.assertEqual(self.client.get(self.score_path).json()["score"], 83)

    def test_stale_review_cannot_replace_a_teammates_confirmation(self):
        self.rows(self.patch_review(basis="skills_assessment"))
        stale = self.patch_review(basis="candidate_confirmation")
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(self.writes, 1)
        self.assertEqual(self.rows(self.client.get(self.path))["Docker"]["gap_review"]["basis"],
                         "skills_assessment")

    def test_supported_or_unknown_criteria_cannot_be_confirmed_as_gaps(self):
        for criterion in ("Python", "Unknown"):
            with self.subTest(criterion=criterion):
                self.assertEqual(self.patch_review(criterion=criterion).status_code, 422)
        self.assertEqual(self.writes, 0)

    def test_new_cv_revision_does_not_inherit_old_gap_review(self):
        self.rows(self.patch_review())
        revision = uuid4()
        self.source = (UPLOAD, "fictional.pdf", "parsed", PROFILE, None, revision, True, True)
        self.assertEqual(self.client.get(self.path).json()["status"], "not_scored")
        self.scores[(APPLICATION, revision, APPROVAL, SCORER_VERSION)] = self.result
        self.assertEqual(self.rows(self.client.get(self.path))["Docker"]["status"], "missing_evidence")
        self.assertEqual(self.patch_review().status_code, 409)
        self.assertEqual(len(self.reviews), 1)

    def test_new_approval_does_not_inherit_old_gap_review(self):
        self.rows(self.patch_review())
        new_approval = uuid4()
        self.draft = (DRAFT, CRITERIA, CRITERIA, 5)
        self.approval = (new_approval, 4, DRAFT, 5, PROCESSED_AT, CRITERIA)
        self.scores[(APPLICATION, CV_REVISION, new_approval, SCORER_VERSION)] = self.result
        self.assertEqual(self.rows(self.client.get(self.path))["Docker"]["status"], "missing_evidence")
        self.assertEqual(self.patch_review().status_code, 409)
        self.assertEqual(len(self.reviews), 1)

    def test_stale_scorer_version_is_rejected(self):
        self.assertEqual(self.patch_review(scorer_version="older-version").status_code, 409)
        self.assertEqual(self.writes, 0)

    def test_ready_score_is_required_for_review(self):
        self.scores.clear()
        self.assertEqual(self.client.get(self.path).json()["status"], "not_scored")
        self.assertEqual(self.patch_review().status_code, 409)
        self.assertEqual(self.writes, 0)

    def test_draft_edit_blocks_reads_and_review_writes(self):
        self.draft = (DRAFT, CRITERIA, CRITERIA, 5)
        self.assertEqual(self.client.get(self.path).json(), {"status": "no_approved_criteria"})
        self.assertEqual(self.patch_review().status_code, 409)
        self.assertEqual(self.writes, 0)

    def test_unparsed_profile_has_no_score_evidence(self):
        self.source = (UPLOAD, "fictional.pdf", "needs_review", None, "no_text", None, False, False)
        self.assertEqual(self.client.get(self.path).json(), {"status": "profile_unavailable"})
        self.assertEqual(self.patch_review().status_code, 409)

    def test_unassigned_recruiter_or_wrong_vacancy_receives_404(self):
        wrong_path = self.path.replace(str(VACANCY), str(uuid4()))
        self.assertEqual(self.client.get(wrong_path).status_code, 404)
        self.api.dependency_overrides[require_recruiter] = lambda: SimpleNamespace(id=uuid4())
        self.assertEqual(self.patch_review().status_code, 404)
        self.assertEqual(self.writes, 0)

    def test_candidate_cannot_read_or_change_evidence(self):
        self.api.dependency_overrides.pop(require_recruiter)
        self.api.dependency_overrides[get_my_account] = lambda: SimpleNamespace(id=uuid4())
        no_role = Mock(**{"execute.return_value.fetchone.return_value": None})
        with patch("staff.db_connection", return_value=nullcontext(no_role)):
            self.assertEqual(self.client.get(self.path).status_code, 403)
            self.assertEqual(self.patch_review().status_code, 403)
        self.database.assert_not_called()

    def test_invalid_basis_is_rejected(self):
        self.assertEqual(self.patch_review(basis="missing_from_cv").status_code, 422)
        self.assertEqual(self.writes, 0)

    def test_store_failure_is_retryable_without_internal_details(self):
        self.connection.execute.side_effect = psycopg.OperationalError("private data")
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertNotIn("private data", response.text)
