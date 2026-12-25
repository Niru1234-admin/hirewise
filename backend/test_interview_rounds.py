from contextlib import contextmanager, nullcontext
from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import interview_rounds as api
import staff
import vacancy_criteria
from account import Account, get_my_account

RECRUITER = UUID(int=10)
OTHER_RECRUITER = UUID(int=11)
VACANCY = UUID(int=100)
OTHER_VACANCY = UUID(int=101)
UNASSIGNED_VACANCY = UUID(int=102)


def path(vacancy_id=VACANCY):
    return f"/api/staff/recruiter/vacancies/{vacancy_id}/interview-rounds"


class RoundStore:
    def __init__(self):
        self.assignments = {
            (RECRUITER, VACANCY),
            (RECRUITER, OTHER_VACANCY),
            (OTHER_RECRUITER, VACANCY),
        }
        self.active_recruiters = {RECRUITER, OTHER_RECRUITER}
        self.plans = {}
        self.rounds = {}
        self.queries = []
        self.fail_round_insert = False

    @contextmanager
    def transaction(self):
        plans, rounds = deepcopy((self.plans, self.rounds))
        try:
            yield
        except Exception:
            self.plans, self.rounds = plans, rounds
            raise

    def cursor(self):
        return nullcontext(self)

    def execute(self, sql, args):
        self.queries.append((sql, args))
        if sql in (vacancy_criteria.READ_VACANCY_SQL, vacancy_criteria.LOCK_VACANCY_FOR_APPROVAL_SQL):
            assigned = args in self.assignments and args[0] in self.active_recruiters
            return Mock(**{"fetchone.return_value": ("Vacancy description",) if assigned else None})
        if sql == api.LATEST_PLAN_SQL:
            plans = self.plans.get(args[0], [])
            latest = plans[-1][:2] if plans else None
            return Mock(**{"fetchone.return_value": latest})
        if sql == api.PLAN_ROUNDS_SQL:
            return Mock(**{"fetchall.return_value": list(self.rounds[args[0]])})
        if sql == api.INSERT_PLAN_SQL:
            vacancy_id, version, recruiter_id = args
            plan_id = uuid4()
            self.plans.setdefault(vacancy_id, []).append((plan_id, version, recruiter_id))
            self.rounds[plan_id] = []
            return Mock(**{"fetchone.return_value": (plan_id,)})
        raise AssertionError(f"Unexpected query: {sql}")

    def executemany(self, sql, rows):
        if sql != api.INSERT_ROUND_SQL:
            raise AssertionError(f"Unexpected query: {sql}")
        for plan_id, *round_fields in rows:
            self.rounds[plan_id].append(tuple(round_fields))
            if self.fail_round_insert:
                raise psycopg.OperationalError("Database details that must stay private")


class InterviewRoundsTests(TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(api.router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.account = Account(id=RECRUITER, email="recruiter@example.test")
        self.roles = Mock()
        self.roles.execute.return_value.fetchone.return_value = (1,)
        self.db = RoundStore()
        for patcher in (
            patch.object(staff, "db_connection", return_value=nullcontext(self.roles)),
            patch.object(vacancy_criteria, "db_connection", return_value=nullcontext(self.db)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        app.dependency_overrides[get_my_account] = self.authenticated_account
        self.rounds = [
            {"round_number": 1, "title": "Technical interview", "kind": "interview", "required": True},
            {"round_number": 2, "title": "Work sample", "kind": "practical_assessment", "required": False},
        ]

    def authenticated_account(self):
        if self.account is None:
            raise HTTPException(401, "Please sign in.")
        return self.account

    def save(self, expected_version=0, rounds=None, vacancy_id=VACANCY):
        return self.client.put(path(vacancy_id), json={
            "expected_version": expected_version,
            "rounds": self.rounds if rounds is None else rounds,
        })

    def test_unconfigured_vacancy_returns_version_zero(self):
        response = self.client.get(path())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"version": 0, "rounds": []})
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(self.db.queries[0], (vacancy_criteria.READ_VACANCY_SQL, (RECRUITER, VACANCY)))

    def test_first_save_persists_both_kinds_and_returns_ordered_rounds(self):
        rounds = [{**self.rounds[0], "title": "  Technical interview  "}, self.rounds[1]]
        response = self.save(rounds=rounds)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        expected = {"version": 1, "rounds": self.rounds}
        self.assertEqual(response.json(), expected)
        self.assertEqual(self.client.get(path()).json(), expected)
        self.assertEqual(self.db.plans[VACANCY][0][1:], (1, RECRUITER))
        self.assertEqual(
            self.db.queries[0], (vacancy_criteria.LOCK_VACANCY_FOR_APPROVAL_SQL, (RECRUITER, VACANCY))
        )

    def test_replacement_preserves_rounds_from_earlier_versions(self):
        self.assertEqual(self.save().status_code, 200)
        original_plan = self.db.plans[VACANCY][0][0]
        replacement = [
            {**self.rounds[1], "round_number": 1, "required": True},
            {**self.rounds[0], "round_number": 2, "title": "Panel interview"},
        ]
        response = self.save(expected_version=1, rounds=replacement)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"version": 2, "rounds": replacement})
        self.assertEqual(self.client.get(path()).json(), response.json())
        self.assertEqual([entry[1] for entry in self.db.plans[VACANCY]], [1, 2])
        self.assertEqual(self.db.rounds[original_plan], [
            (1, "Technical interview", "interview", True),
            (2, "Work sample", "practical_assessment", False),
        ])

    def test_empty_replacement_clears_the_current_plan_and_keeps_history(self):
        self.assertEqual(self.save().status_code, 200)
        response = self.save(expected_version=1, rounds=[])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"version": 2, "rounds": []})
        self.assertEqual(self.client.get(path()).json(), response.json())
        original_plan = self.db.plans[VACANCY][0][0]
        self.assertEqual(len(self.db.rounds[original_plan]), 2)

    def test_stale_save_from_another_assigned_recruiter_does_not_append_a_version(self):
        self.assertEqual(self.save().status_code, 200)
        self.account = Account(id=OTHER_RECRUITER, email="another@example.test")
        self.db.queries.clear()
        response = self.save(rounds=[])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual([query for query, _ in self.db.queries], [
            vacancy_criteria.LOCK_VACANCY_FOR_APPROVAL_SQL, api.LATEST_PLAN_SQL,
        ])
        self.assertEqual(len(self.db.plans[VACANCY]), 1)
        self.assertEqual(self.client.get(path()).json(), {"version": 1, "rounds": self.rounds})

    def test_versions_and_rounds_are_scoped_to_each_vacancy(self):
        self.assertEqual(self.save().status_code, 200)
        self.assertEqual(self.client.get(path(OTHER_VACANCY)).json(), {"version": 0, "rounds": []})
        other_rounds = [{**self.rounds[0], "title": "Design discussion"}]
        response = self.save(rounds=other_rounds, vacancy_id=OTHER_VACANCY)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"version": 1, "rounds": other_rounds})
        self.assertEqual(self.client.get(path()).json(), {"version": 1, "rounds": self.rounds})
        self.assertEqual(self.client.get(path(OTHER_VACANCY)).json(), response.json())

    def test_invalid_round_fields_are_rejected(self):
        for change in (
            {"title": ""},
            {"title": " \t "},
            {"title": "a" * 201},
            {"title": "Null\x00character"},
            {"kind": "screening"},
            {"round_number": 0},
            {"round_number": "1"},
            {"required": "true"},
            {"required": 1},
            {"id": str(UUID(int=1))},
        ):
            with self.subTest(change=change):
                self.assertEqual(self.save(rounds=[{**self.rounds[0], **change}]).status_code, 422)
        missing_required = dict(self.rounds[0])
        del missing_required["required"]
        self.assertEqual(self.save(rounds=[missing_required]).status_code, 422)
        self.assertEqual(self.db.queries, [])

    def test_round_numbers_must_start_at_one_and_have_no_gaps_duplicates_or_reordering(self):
        for numbers in ((2,), (1, 3), (1, 1), (2, 1)):
            with self.subTest(numbers=numbers):
                rounds = [{**self.rounds[0], "round_number": number} for number in numbers]
                self.assertEqual(self.save(rounds=rounds).status_code, 422)
        self.assertEqual(self.db.queries, [])

    def test_invalid_update_fields_are_rejected(self):
        for payload in (
            {"rounds": self.rounds},
            {"expected_version": -1, "rounds": self.rounds},
            {"expected_version": True, "rounds": self.rounds},
            {"expected_version": 0},
            {"expected_version": 0, "rounds": None},
            {"expected_version": 0, "rounds": [], "version": 1},
        ):
            with self.subTest(payload=payload):
                self.assertEqual(self.client.put(path(), json=payload).status_code, 422)
        self.assertEqual(self.db.queries, [])

    def test_signed_out_user_is_denied(self):
        self.account = None
        self.assertEqual(self.client.get(path()).status_code, 401)
        self.assertEqual(self.save().status_code, 401)
        self.roles.execute.assert_not_called()
        self.assertEqual(self.db.queries, [])

    def test_staff_without_active_recruiter_role_is_denied(self):
        self.roles.execute.return_value.fetchone.return_value = None
        self.assertEqual(self.client.get(path()).status_code, 403)
        self.assertEqual(self.save().status_code, 403)
        self.assertEqual(self.db.queries, [])

    def test_unassigned_vacancy_is_not_disclosed(self):
        self.assertEqual(self.save().status_code, 200)
        self.db.queries.clear()
        self.db.assignments.remove((RECRUITER, VACANCY))
        for vacancy_id in (VACANCY, UNASSIGNED_VACANCY):
            with self.subTest(vacancy_id=vacancy_id):
                self.assertEqual(self.client.get(path(vacancy_id)).status_code, 404)
                self.assertEqual(self.save(vacancy_id=vacancy_id).status_code, 404)
        self.assertEqual([query for query, _ in self.db.queries], [
            vacancy_criteria.READ_VACANCY_SQL, vacancy_criteria.LOCK_VACANCY_FOR_APPROVAL_SQL,
        ] * 2)

    def test_role_is_rechecked_after_the_initial_dependency(self):
        self.db.active_recruiters.remove(RECRUITER)
        self.assertEqual(self.client.get(path()).status_code, 404)
        self.assertEqual(self.save().status_code, 404)
        self.assertEqual(self.db.plans, {})

    def test_round_insert_failure_rolls_back_the_plan_and_all_rounds(self):
        self.assertEqual(self.save().status_code, 200)
        self.db.fail_round_insert = True
        response = self.save(expected_version=1)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("Database details", response.text)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(len(self.db.plans[VACANCY]), 1)
        self.assertEqual(len(self.db.rounds), 1)
        self.assertEqual(self.client.get(path()).json(), {"version": 1, "rounds": self.rounds})
