import json
import unittest
from contextlib import nullcontext
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

import httpx
import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient

from account import get_my_account
from staff import require_recruiter
from vacancy_criteria import DraftSkill, generate_criteria, router

RECRUITER_ID = UUID("10000000-0000-4000-8000-000000000001")
VACANCY_ID = UUID("10000000-0000-4000-8000-000000000002")
DRAFT_ID = UUID("10000000-0000-4000-8000-000000000003")
DESCRIPTION = "Required skills: Python and SQL. Nice-to-have skill: Git."
SKILLS = [
    {"name": "Python", "priority": "must_have", "source_excerpt": "Required skills: Python and SQL."},
    {"name": "SQL", "priority": "must_have", "source_excerpt": "Required skills: Python and SQL."},
    {"name": "Git", "priority": "nice_to_have", "source_excerpt": "Nice-to-have skill: Git."},
]
DRAFT_ROW = (DRAFT_ID, SKILLS, None, 1)
EDITED_SKILLS = [
    {"name": "Python", "priority": "must_have", "source_excerpt": SKILLS[0]["source_excerpt"]},
    {"name": "Git", "priority": "must_have", "source_excerpt": ""},
    {"name": "PostgreSQL", "priority": "nice_to_have", "source_excerpt": ""},
]
EDITED_ROW = (DRAFT_ID, SKILLS, EDITED_SKILLS, 2)


def edit_payload():
    return {
        "draft_id": str(DRAFT_ID),
        "expected_revision": 1,
        "criteria": [
            {"name": skill["name"], "priority": skill["priority"]}
            for skill in EDITED_SKILLS
        ],
    }


def model_response(skills, done_reason="stop"):
    request = httpx.Request("POST", "http://127.0.0.1:11434/api/chat")
    return httpx.Response(
        200,
        request=request,
        json={
            "done": True,
            "done_reason": done_reason,
            "message": {"content": json.dumps({"criteria": skills})},
        },
    )


class CriteriaGenerationTests(unittest.TestCase):
    def test_uses_local_ollama_and_validates_the_skill_quotes(self):
        with patch("vacancy_criteria.httpx.post", return_value=model_response(SKILLS)) as post:
            result = generate_criteria(DESCRIPTION)

        self.assertEqual([skill.model_dump() for skill in result], SKILLS)
        self.assertEqual(post.call_args.args[0], "http://127.0.0.1:11434/api/chat")
        request = post.call_args.kwargs["json"]
        self.assertEqual(request["model"], "qwen3:4b")
        self.assertFalse(request["stream"])
        self.assertIn("criteria", request["format"]["properties"])
        self.assertEqual(json.loads(request["messages"][-1]["content"]), {"description": DESCRIPTION})

    def test_does_not_treat_sql_as_a_skill_in_postgresql(self):
        skills = [
            {
                "name": "SQL",
                "priority": "must_have",
                "source_excerpt": "Required skills: PostgreSQL.",
            }
        ]
        with patch("vacancy_criteria.httpx.post", return_value=model_response(skills)):
            with self.assertRaisesRegex(ValueError, "unsupported"):
                generate_criteria("Required skills: PostgreSQL.")

    def test_deduplicates_skill_labels_ignoring_case_and_spacing(self):
        skills = [SKILLS[0], {**SKILLS[0], "name": " python "}]
        with patch("vacancy_criteria.httpx.post", return_value=model_response(skills)):
            result = generate_criteria(DESCRIPTION)
        self.assertEqual([skill.name for skill in result], ["Python"])

    def test_rejects_conflicting_priorities(self):
        skills = [SKILLS[0], {**SKILLS[0], "priority": "nice_to_have"}]
        with patch("vacancy_criteria.httpx.post", return_value=model_response(skills)):
            with self.assertRaisesRegex(ValueError, "conflicting"):
                generate_criteria(DESCRIPTION)

    def test_rejects_an_incomplete_model_response(self):
        with patch("vacancy_criteria.httpx.post", return_value=model_response(SKILLS, "length")):
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                generate_criteria(DESCRIPTION)

    def test_rejects_invalid_priorities(self):
        skills = [{**SKILLS[0], "priority": "mandatory"}]
        with patch("vacancy_criteria.httpx.post", return_value=model_response(skills)):
            with self.assertRaises(ValueError):
                generate_criteria(DESCRIPTION)


class CriteriaDraftRouteTests(unittest.TestCase):
    def setUp(self):
        self.api = FastAPI()
        self.api.include_router(router)
        self.api.dependency_overrides[require_recruiter] = lambda: SimpleNamespace(id=RECRUITER_ID)
        self.client = TestClient(self.api)
        self.path = f"/api/staff/recruiter/vacancies/{VACANCY_ID}/criteria-draft"
        self.connection = MagicMock()

        database = patch("vacancy_criteria.db_connection", return_value=nullcontext(self.connection))
        model = patch(
            "vacancy_criteria.generate_criteria",
            return_value=[DraftSkill.model_validate(skill) for skill in SKILLS],
        )
        self.database = database.start()
        self.model = model.start()
        self.addCleanup(database.stop)
        self.addCleanup(model.stop)

    def query_results(self, *rows):
        self.connection.execute.side_effect = [MagicMock(**{"fetchone.return_value": row}) for row in rows]

    def test_get_before_generation_returns_not_started(self):
        self.query_results((DESCRIPTION,), None)
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "not_started", "draft": None})
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.model.assert_not_called()

    def test_post_uses_saved_description_and_persists_the_draft(self):
        self.query_results((DESCRIPTION,), None, (DESCRIPTION,), DRAFT_ROW)
        response = self.client.post(self.path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "status": "drafted",
                "draft": {"id": str(DRAFT_ID), "revision": 1, "edited": False, "criteria": SKILLS},
            },
        )
        self.model.assert_called_once_with(DESCRIPTION)
        save_sql, values = self.connection.execute.call_args.args
        self.assertIn("insert into hirewise.vacancy_criteria_drafts", save_sql)
        self.assertEqual(values[0], VACANCY_ID)
        self.assertEqual(values[1], sha256(DESCRIPTION.encode()).hexdigest())
        self.assertEqual(values[2].obj, SKILLS)
        self.assertEqual(values[3], RECRUITER_ID)

    def test_get_and_repeat_post_use_the_same_saved_draft(self):
        self.query_results((DESCRIPTION,), DRAFT_ROW, (DESCRIPTION,), DRAFT_ROW)
        for method in ("GET", "POST"):
            response = self.client.request(method, self.path)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["draft"]["id"], str(DRAFT_ID))
        self.model.assert_not_called()

    def test_recruiter_without_assignment_cannot_generate(self):
        self.query_results(None)
        response = self.client.post(self.path)
        self.assertEqual(response.status_code, 404)
        self.model.assert_not_called()
        self.connection.execute.assert_called_once()

    def test_candidate_is_denied_by_the_staff_dependency(self):
        self.api.dependency_overrides.pop(require_recruiter)
        self.api.dependency_overrides[get_my_account] = lambda: SimpleNamespace(id=RECRUITER_ID)
        role_query = MagicMock()
        role_query.execute.return_value.fetchone.return_value = None
        with patch("staff.db_connection", return_value=nullcontext(role_query)):
            response = self.client.get(self.path)
        self.assertEqual(response.status_code, 403)
        self.database.assert_not_called()
        self.model.assert_not_called()

    def test_description_changes_during_generation_are_rejected(self):
        self.query_results((DESCRIPTION,), None, ("Required skills: React.",))
        response = self.client.post(self.path)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.connection.execute.call_count, 3)

    def test_assignment_is_checked_again_before_saving(self):
        self.query_results((DESCRIPTION,), None, None)
        response = self.client.post(self.path)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.connection.execute.call_count, 3)

    def test_concurrent_save_returns_the_existing_draft(self):
        self.query_results((DESCRIPTION,), None, (DESCRIPTION,), None, DRAFT_ROW)
        response = self.client.post(self.path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["draft"]["id"], str(DRAFT_ID))

    def test_model_unavailable_returns_retryable_error_without_a_write(self):
        self.query_results((DESCRIPTION,), None)
        self.model.side_effect = httpx.ConnectError("Local Ollama is unavailable.")
        response = self.client.post(self.path)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.connection.execute.call_count, 2)

    def test_no_skills_found_does_not_persist_an_empty_draft(self):
        self.query_results(("Join our friendly team.",), None)
        self.model.return_value = []
        response = self.client.post(self.path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "no_skills_found", "draft": None})
        self.assertEqual(self.connection.execute.call_count, 2)

    def test_blank_description_cannot_trigger_inference(self):
        self.query_results((" \n",), None)
        response = self.client.post(self.path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "description_required", "draft": None})
        self.model.assert_not_called()

    def test_oversized_description_cannot_trigger_inference(self):
        self.query_results(("a" * 12_001,), None)
        response = self.client.post(self.path)
        self.assertEqual(response.status_code, 422)
        self.model.assert_not_called()

    def test_patch_saves_revised_skills_and_reuses_only_applicable_quotes(self):
        self.query_results((DESCRIPTION,), DRAFT_ROW, EDITED_ROW)
        payload = edit_payload()
        payload["criteria"][0]["name"] = "  Python  "
        response = self.client.patch(self.path, json=payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.assertEqual(
            response.json(),
            {
                "status": "drafted",
                "draft": {
                    "id": str(DRAFT_ID), "revision": 2, "edited": True, "criteria": EDITED_SKILLS,
                },
            },
        )
        update_sql, params = self.connection.execute.call_args.args
        self.assertIn("set edited_criteria", update_sql)
        self.assertEqual(params[0].obj, EDITED_SKILLS)
        self.assertEqual(
            params[1:],
            (RECRUITER_ID, VACANCY_ID, sha256(DESCRIPTION.encode()).hexdigest(), DRAFT_ID, 1),
        )
        self.model.assert_not_called()

    def test_get_and_repeat_post_return_the_recruiter_edits(self):
        self.query_results((DESCRIPTION,), EDITED_ROW, (DESCRIPTION,), EDITED_ROW)
        for method in ("GET", "POST"):
            with self.subTest(method=method):
                response = self.client.request(method, self.path)
                self.assertEqual(response.status_code, 200)
                draft = response.json()["draft"]
                self.assertEqual(draft["id"], str(DRAFT_ID))
                self.assertEqual(draft["revision"], 2)
                self.assertTrue(draft["edited"])
                self.assertEqual(draft["criteria"], EDITED_SKILLS)
        self.model.assert_not_called()

    def test_patch_rejects_a_stale_revision(self):
        self.query_results((DESCRIPTION,), EDITED_ROW)
        response = self.client.patch(self.path, json=edit_payload())
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.connection.execute.call_count, 2)

    def test_patch_checks_the_current_description_and_draft_id(self):
        newer_id = UUID("10000000-0000-4000-8000-000000000004")
        updated_description = "Required skills: Python and Git. Nice-to-have skill: Docker."
        for row in (None, (newer_id, SKILLS, None, 1)):
            with self.subTest(current_draft=row):
                self.connection.execute.reset_mock()
                self.query_results((updated_description,), row)
                response = self.client.patch(self.path, json=edit_payload())
                self.assertEqual(response.status_code, 409)
                self.assertEqual(self.connection.execute.call_count, 2)
                self.assertEqual(
                    self.connection.execute.call_args.args[1],
                    (VACANCY_ID, sha256(updated_description.encode()).hexdigest()),
                )

    def test_patch_detects_a_write_that_won_after_the_read(self):
        self.query_results((DESCRIPTION,), DRAFT_ROW, None)
        response = self.client.patch(self.path, json=edit_payload())
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.connection.execute.call_count, 3)

    def test_unassigned_recruiter_cannot_edit(self):
        self.query_results(None)
        response = self.client.patch(self.path, json=edit_payload())
        self.assertEqual(response.status_code, 404)
        self.connection.execute.assert_called_once()

    def test_candidate_cannot_edit(self):
        self.api.dependency_overrides.pop(require_recruiter)
        self.api.dependency_overrides[get_my_account] = lambda: SimpleNamespace(id=RECRUITER_ID)
        role_query = MagicMock()
        role_query.execute.return_value.fetchone.return_value = None
        with patch("staff.db_connection", return_value=nullcontext(role_query)):
            response = self.client.patch(self.path, json=edit_payload())
        self.assertEqual(response.status_code, 403)
        self.database.assert_not_called()

    def test_patch_validates_labels_priorities_and_list_size(self):
        invalid_lists = {
            "no skills": [],
            "too many skills": [{"name": f"Skill {i}", "priority": "must_have"} for i in range(17)],
            "blank label": [{"name": "  ", "priority": "must_have"}],
            "punctuation only": [{"name": "++", "priority": "must_have"}],
            "label too long": [{"name": "a" * 81, "priority": "must_have"}],
            "unknown priority": [{"name": "Python", "priority": "sometimes"}],
            "client quote": [{"name": "Python", "priority": "must_have", "source_excerpt": "Python"}],
            "duplicate in both groups": [
                {"name": "Cloud   Platform", "priority": "must_have"},
                {"name": " ｃｌｏｕｄ platform ", "priority": "nice_to_have"},
            ],
        }
        for case, criteria in invalid_lists.items():
            with self.subTest(case=case):
                response = self.client.patch(self.path, json={**edit_payload(), "criteria": criteria})
                self.assertEqual(response.status_code, 422)
        self.database.assert_not_called()
        self.model.assert_not_called()

    def test_patch_requires_an_integer_revision(self):
        for revision in (True, "1", 0):
            with self.subTest(revision=revision):
                response = self.client.patch(
                    self.path, json={**edit_payload(), "expected_revision": revision}
                )
                self.assertEqual(response.status_code, 422)
        self.database.assert_not_called()

    def test_patch_returns_retryable_error_on_database_failure(self):
        self.query_results((DESCRIPTION,), DRAFT_ROW)
        self.connection.execute.side_effect = [
            *self.connection.execute.side_effect,
            psycopg.OperationalError("Database unavailable"),
        ]
        response = self.client.patch(self.path, json=edit_payload())
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "Could not load or save the criteria draft.")
        self.model.assert_not_called()


if __name__ == "__main__":
    unittest.main()
