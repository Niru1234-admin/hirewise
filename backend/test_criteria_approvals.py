import unittest
from contextlib import nullcontext
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient

from account import get_my_account
from staff import require_recruiter
from test_vacancy_criteria import (
    DESCRIPTION,
    DRAFT_ID,
    EDITED_ROW,
    EDITED_SKILLS,
    RECRUITER_ID,
    SKILLS,
    VACANCY_ID,
)
from vacancy_criteria import (
    INSERT_VERSION_SQL,
    LOCK_VACANCY_FOR_APPROVAL_SQL,
    READ_LATEST_VERSION_SQL,
    READ_VACANCY_SQL,
    criteria_key,
    router,
)

VERSION_ONE_ID = UUID("14000000-0000-4000-8000-000000000001")
VERSION_TWO_ID = UUID("14000000-0000-4000-8000-000000000002")
APPROVED_AT = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
VERSION_ONE = (VERSION_ONE_ID, 1, DRAFT_ID, 2, APPROVED_AT, EDITED_SKILLS)
NEXT_SKILLS = [*EDITED_SKILLS, {"name": "Docker", "priority": "nice_to_have", "source_excerpt": ""}]
NEXT_DRAFT = (DRAFT_ID, SKILLS, NEXT_SKILLS, 3)
VERSION_TWO = (VERSION_TWO_ID, 2, DRAFT_ID, 3, APPROVED_AT, NEXT_SKILLS)


class CriteriaApprovalTests(unittest.TestCase):
    def setUp(self):
        api = FastAPI()
        api.include_router(router)
        api.dependency_overrides[require_recruiter] = lambda: SimpleNamespace(id=RECRUITER_ID)
        self.api = api
        self.client = TestClient(api)
        self.addCleanup(self.client.close)
        self.path = f"/api/staff/recruiter/vacancies/{VACANCY_ID}/criteria-approval"
        self.connection = MagicMock()
        database = patch("vacancy_criteria.db_connection", return_value=nullcontext(self.connection))
        self.database = database.start()
        self.addCleanup(database.stop)

    def query_results(self, *rows):
        self.connection.execute.side_effect = [
            row if isinstance(row, Exception) else MagicMock(**{"fetchone.return_value": row})
            for row in rows
        ]

    def approve(self, expected_revision=2, draft_id=DRAFT_ID):
        return self.client.post(
            self.path, json={"draft_id": str(draft_id), "expected_revision": expected_revision}
        )

    def test_get_before_drafting_or_approval_returns_empty_state(self):
        self.query_results((DESCRIPTION,), None, None)
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.assertEqual(
            response.json(), {"status": "not_approved", "current_draft": None, "approval": None}
        )
        self.assertEqual(
            self.connection.execute.call_args_list[0].args, (READ_VACANCY_SQL, (RECRUITER_ID, VACANCY_ID))
        )

    def test_get_with_an_unapproved_draft_returns_its_id_and_revision(self):
        self.query_results((DESCRIPTION,), EDITED_ROW, None)
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "status": "not_approved",
            "current_draft": {"id": str(DRAFT_ID), "revision": 2},
            "approval": None,
        })

    def test_approval_rejects_existing_draft_with_equivalent_aliases(self):
        duplicate = [
            {"name": "Kubernetes", "priority": "must_have", "source_excerpt": ""},
            {"name": "K8s", "priority": "nice_to_have", "source_excerpt": ""},
        ]
        self.query_results((DESCRIPTION,), (DRAFT_ID, SKILLS, duplicate, 2))
        self.assertEqual(self.approve().status_code, 422)
        self.assertEqual(self.connection.execute.call_count, 2)

    def test_first_approval_copies_effective_skills_and_records_recruiter(self):
        self.query_results((DESCRIPTION,), EDITED_ROW, None, VERSION_ONE)
        response = self.approve()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        saved = response.json()
        self.assertEqual(saved["status"], "approved")
        self.assertEqual(saved["current_draft"], {"id": str(DRAFT_ID), "revision": 2})
        self.assertEqual(saved["approval"], {
            "id": str(VERSION_ONE_ID),
            "version": 1,
            "draft_id": str(DRAFT_ID),
            "draft_revision": 2,
            "approved_at": "2026-12-16T12:00:00Z",
            "criteria": EDITED_SKILLS,
        })
        calls = self.connection.execute.call_args_list
        self.assertEqual(calls[0].args, (LOCK_VACANCY_FOR_APPROVAL_SQL, (RECRUITER_ID, VACANCY_ID)))
        self.assertEqual(calls[1].args[1], criteria_key(VACANCY_ID, DESCRIPTION))
        self.assertEqual(calls[2].args, (READ_LATEST_VERSION_SQL, (VACANCY_ID,)))
        self.assertEqual(calls[3].args[0], INSERT_VERSION_SQL)
        vacancy_id, version, draft_id, revision, snapshot, approver = calls[3].args[1]
        self.assertEqual((vacancy_id, version, draft_id, revision), (VACANCY_ID, 1, DRAFT_ID, 2))
        self.assertEqual(snapshot.obj, [
            {**skill, "weight_bps": weight}
            for skill, weight in zip(EDITED_SKILLS, [4000, 4000, 2000], strict=True)
        ])
        self.assertEqual(approver, RECRUITER_ID)

    def test_first_approval_uses_generated_skills_when_there_are_no_edits(self):
        generated = (DRAFT_ID, SKILLS, None, 1)
        version = (VERSION_ONE_ID, 1, DRAFT_ID, 1, APPROVED_AT, SKILLS)
        self.query_results((DESCRIPTION,), generated, None, version)
        response = self.approve(expected_revision=1)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["approval"]["criteria"], SKILLS)
        self.assertEqual(self.connection.execute.call_args.args[1][4].obj, [
            {**skill, "weight_bps": weight}
            for skill, weight in zip(SKILLS, [4000, 4000, 2000], strict=True)
        ])

    def test_retry_or_second_click_reuses_the_latest_version(self):
        self.query_results((DESCRIPTION,), EDITED_ROW, VERSION_ONE)
        response = self.approve()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["approval"]["id"], str(VERSION_ONE_ID))
        self.assertEqual(self.connection.execute.call_count, 3)

    def test_get_returns_the_current_approved_version(self):
        self.query_results((DESCRIPTION,), EDITED_ROW, VERSION_ONE)
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "approved")
        self.assertEqual(response.json()["approval"]["criteria"], EDITED_SKILLS)

    def test_an_edit_requires_approval_and_approving_creates_the_next_version(self):
        self.query_results(
            (DESCRIPTION,), NEXT_DRAFT, VERSION_ONE,
            (DESCRIPTION,), NEXT_DRAFT, VERSION_ONE, VERSION_TWO,
        )
        before = self.client.get(self.path).json()
        self.assertEqual(before["status"], "needs_approval")
        self.assertEqual(before["current_draft"]["revision"], 3)
        self.assertEqual(before["approval"]["criteria"], EDITED_SKILLS)
        after = self.approve(expected_revision=3)
        self.assertEqual(after.status_code, 200)
        self.assertEqual(after.json()["status"], "approved")
        self.assertEqual(after.json()["approval"]["id"], str(VERSION_TWO_ID))
        self.assertEqual(after.json()["approval"]["version"], 2)
        self.assertEqual(after.json()["approval"]["criteria"], NEXT_SKILLS)

    def test_a_new_description_makes_the_previous_version_historical(self):
        description = "Required skills: TypeScript."
        self.query_results((description,), None, VERSION_ONE)
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["current_draft"])
        self.assertEqual(response.json()["status"], "needs_approval")
        self.assertEqual(response.json()["approval"]["id"], str(VERSION_ONE_ID))
        self.assertEqual(self.connection.execute.call_args_list[1].args[1], criteria_key(VACANCY_ID, description))

    def test_stale_id_missing_draft_and_stale_revision_return_409(self):
        other_draft = UUID("14000000-0000-4000-8000-000000000005")
        for row, draft_id in ((None, DRAFT_ID), (NEXT_DRAFT, DRAFT_ID), (EDITED_ROW, other_draft)):
            with self.subTest(row=row, draft_id=draft_id):
                self.connection.execute.reset_mock()
                self.query_results((DESCRIPTION,), row)
                response = self.approve(draft_id=draft_id)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(self.connection.execute.call_count, 2)

    def test_unassigned_recruiter_cannot_read_or_approve(self):
        self.query_results(None, None)
        self.assertEqual(self.client.get(self.path).status_code, 404)
        self.assertEqual(self.approve().status_code, 404)
        self.assertEqual(self.connection.execute.call_count, 2)

    def test_candidate_cannot_approve(self):
        self.api.dependency_overrides.pop(require_recruiter)
        self.api.dependency_overrides[get_my_account] = lambda: SimpleNamespace(id=RECRUITER_ID)
        role_query = MagicMock()
        role_query.execute.return_value.fetchone.return_value = None
        with patch("staff.db_connection", return_value=nullcontext(role_query)):
            response = self.approve()
        self.assertEqual(response.status_code, 403)
        self.database.assert_not_called()

    def test_payload_requires_an_integer_revision_and_rejects_client_supplied_criteria(self):
        payload = {"draft_id": str(DRAFT_ID), "expected_revision": 2}
        for changes in ({"expected_revision": "2"}, {"expected_revision": 0}, {"criteria": SKILLS}):
            with self.subTest(changes=changes):
                response = self.client.post(self.path, json={**payload, **changes})
                self.assertEqual(response.status_code, 422)
        self.database.assert_not_called()

    def test_database_error_returns_safe_retryable_response(self):
        self.query_results((DESCRIPTION,), EDITED_ROW, None, psycopg.OperationalError("Private details"))
        response = self.approve()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "Could not load or save the criteria approval.")
