"""Disposable PostgreSQL and synthetic identities for the scheduling tests."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

ROOT = Path(__file__).resolve().parents[1]
TEST_DATABASE = "hirewise_sprint2_test"


@contextmanager
def isolated_database(dsn, *, through: int | None = None):
    options = conninfo_to_dict(dsn)
    if (
        options.get("host") not in ("127.0.0.1", "::1", "localhost")
        or options.get("dbname") != TEST_DATABASE
        or options.get("hostaddr") or options.get("service")
    ):
        raise ValueError(f"Set INTERVIEW_TEST_DATABASE_URL to a disposable loopback {TEST_DATABASE} database.")
    db_name = f"{TEST_DATABASE}_{uuid4().hex}"
    with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as admin:
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(db_name)))
        try:
            test_dsn = make_conninfo(dsn, dbname=db_name)
            with psycopg.connect(test_dsn, autocommit=True) as connection:
                connection.execute("""
                    do $$
                    begin
                        if not exists (select from pg_roles where rolname = 'anon') then
                            create role anon nologin;
                        end if;
                        if not exists (select from pg_roles where rolname = 'authenticated') then
                            create role authenticated nologin;
                        end if;
                    end $$;
                    create schema auth;
                    create table auth.users (id uuid primary key, email text);
                """)
                for migration in sorted((ROOT / "supabase" / "migrations").glob("*.sql")):
                    if through is not None and int(migration.name.split("_", 1)[0]) > through:
                        break
                    if migration.name.startswith("022_"):
                        connection.execute("""
                            grant usage on schema hirewise to anon, authenticated;
                            alter default privileges in schema hirewise
                                grant select, insert, update, delete on tables to anon, authenticated;
                        """)
                    connection.execute(migration.read_text(encoding="utf-8"))
            yield test_dsn
        finally:
            admin.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(db_name)))


class SchedulingFixture:
    def __init__(self, connection, *, engineering_consent=None):
        self.users = {}
        self.vacancies = {}
        self.applications = {}
        self.start = datetime.now(UTC).replace(second=0, microsecond=0) + timedelta(days=2)
        for name in ("recruiter", "outside-recruiter", "interviewer", "other-interviewer", "inactive", "candidate", "other"):
            user_id = uuid4()
            self.users[name] = user_id
            connection.execute("insert into auth.users (id, email) values (%s, %s)", (user_id, self.email(name)))
            if name in ("candidate", "other"):
                continue
            role = "recruiter" if "recruiter" in name else "interviewer"
            if name != "inactive":
                connection.execute("insert into hirewise.staff_roles (user_id, role) values (%s, %s)", (user_id, role))
            connection.execute(
                """insert into hirewise.staff_account_directory (user_id, display_name, last_role, deactivated_at)
                   values (%s, %s, %s, %s)""",
                (user_id, name.title(), role, datetime.now(UTC) if name == "inactive" else None),
            )
        for vacancy in ("engineering", "design"):
            vacancy_id = uuid4()
            self.vacancies[vacancy] = vacancy_id
            connection.execute(
                "insert into hirewise.vacancies (id, title, description, closes_at) values (%s, %s, %s, %s)",
                (vacancy_id, vacancy.title(), "Synthetic fixture", self.start + timedelta(days=30)),
            )
            connection.execute(
                "insert into hirewise.recruiter_vacancy_assignments (vacancy_id, recruiter_id) values (%s, %s)",
                (vacancy_id, self.users["recruiter"]),
            )
            self.seed_plan(connection, vacancy_id, 1)
        self.seed_application(connection, "engineering", "candidate", ai_consent=engineering_consent)
        self.seed_application(connection, "design", "candidate")
        self.seed_application(connection, "design", "other")
        self.seed_application(connection, "engineering", "other", "screening")

    @staticmethod
    def email(name):
        return f"{name}@example.test"

    def fake_auth(self, url, *, headers, timeout):
        if url != "http://127.0.0.1:1/auth/v1/user":
            raise AssertionError("Expected the isolated test auth endpoint")
        _, _, name = headers["Authorization"].partition(" ")
        if name not in self.users:
            return httpx.Response(401)
        return httpx.Response(200, json={"id": str(self.users[name]), "email": self.email(name)})

    def seed_plan(self, connection, vacancy_id, version):
        (plan_id,) = connection.execute(
            """insert into hirewise.vacancy_interview_plan_versions (vacancy_id, version, created_by)
               values (%s, %s, %s) returning id""",
            (vacancy_id, version, self.users["recruiter"]),
        ).fetchone()
        connection.execute(
            """insert into hirewise.vacancy_interview_rounds (plan_version_id, round_number, title, kind, required)
               values (%s, 1, %s, 'interview', true), (%s, 2, 'Practical task', 'practical_assessment', false)""",
            (plan_id, f"Technical conversation v{version}", plan_id),
        )

    def seed_application(self, connection, vacancy, name, stage="shortlisted", *, ai_consent=None):
        vacancy_id = self.vacancies[vacancy]
        candidate_id = self.users[name]
        upload_id, application_id = uuid4(), uuid4()
        connection.execute(
            """insert into hirewise.cv_uploads
                 (id, vacancy_id, candidate_id, storage_key, original_filename, size_bytes)
               values (%s, %s, %s, %s, 'synthetic.pdf', 20)""",
            (upload_id, vacancy_id, candidate_id, str(upload_id)),
        )
        values = (application_id, vacancy_id, upload_id, candidate_id, name.title(), self.email(name), stage)
        if ai_consent is None:
            connection.execute(
                """insert into hirewise.applications
                     (id, vacancy_id, upload_id, candidate_id, first_name, last_name, email, status)
                   values (%s, %s, %s, %s, %s, 'Example', %s, %s)""", values,
            )
        else:
            connection.execute(
                """insert into hirewise.applications
                     (id, vacancy_id, upload_id, candidate_id, first_name, last_name, email, status,
                      ai_consent, ai_consent_at, ai_notice_version)
                   values (%s, %s, %s, %s, %s, 'Example', %s, %s, %s, now(), '2026-12-27-v1')""",
                (*values, ai_consent),
            )
        self.applications[vacancy, name] = application_id

    def booking(self, *, minutes=0, interviewer="interviewer", **updates):
        start = self.start + timedelta(minutes=minutes)
        return {
            "interviewer_id": str(self.users[interviewer]),
            "starts_at": start.isoformat(), "ends_at": (start + timedelta(minutes=30)).isoformat(),
            "meeting_url": "https://meet.google.com/abc-defg-hij", **updates,
        }

    def recruiter_path(self, vacancy="engineering", name="candidate"):
        return (
            f"/api/staff/recruiter/vacancies/{self.vacancies[vacancy]}/"
            f"applicants/{self.applications[vacancy, name]}/interviews"
        )

    def candidate_path(self, vacancy="engineering", name="candidate"):
        return f"/api/me/applications/{self.applications[vacancy, name]}/interviews"


class FakeEmailProvider:
    def __init__(self):
        self.calls = []
        self.delivered = {}
        self.failure = None

    def send(self, *, idempotency_key, **email):
        self.calls.append(idempotency_key)
        if self.failure is not None:
            raise self.failure
        self.delivered.setdefault(idempotency_key, email)
