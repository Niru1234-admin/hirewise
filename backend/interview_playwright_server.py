"""Loopback test server for browser tests against the real API and fresh PostgreSQL."""

import os
from uuid import UUID

import uvicorn

from interview_notifications import DeliveryError, deliver_one
from interview_test_support import FakeEmailProvider, SchedulingFixture, isolated_database
from screening_test_support import private_storage_stub, scanner_stub, seed_screening


def main():
    dsn = os.environ["INTERVIEW_TEST_DATABASE_URL"]
    with isolated_database(dsn) as database_url:
        os.environ.update({
            "DATABASE_URL": database_url,
            "SUPABASE_URL": "http://127.0.0.1:1",
            "SUPABASE_PUBLISHABLE_KEY": "synthetic",
            "PYTHON_DOTENV_DISABLED": "1",
        })
        from main import app
        from unittest.mock import patch

        import account
        from cv_uploads import db_connection

        def seed_fixtures():
            with db_connection() as connection:
                connection.execute("truncate auth.users, hirewise.vacancies cascade")
                seeded = SchedulingFixture(connection)
                seed_screening(connection, seeded)
            return seeded

        fixture = seed_fixtures()

        @app.get("/__playwright/fixtures", include_in_schema=False)
        def test_fixtures():
            return {
                "users": fixture.users,
                "applicationId": fixture.applications["engineering", "candidate"],
                "vacancyId": fixture.vacancies["engineering"],
                "preparationApplicationId": fixture.applications["design", "candidate"],
                "preparationVacancyId": fixture.vacancies["design"],
                "evaluationApplicationId": fixture.applications["design", "other"],
                "starts": fixture.start.isoformat(),
            }

        @app.post("/__playwright/reset", include_in_schema=False)
        def reset_fixtures():
            nonlocal fixture
            fixture = seed_fixtures()
            return test_fixtures()

        def fake_auth(url, **kwargs):
            return fixture.fake_auth(url, **kwargs)

        @app.post("/__playwright/interviews/{interview_id}/record-start", include_in_schema=False)
        def record_test_interview_start(interview_id: UUID):
            with db_connection() as connection:
                (changed,) = connection.execute("""
                    with updated as (
                        update hirewise.interviews set starts_at = now() - interval '1 hour',
                            ends_at = now() - interval '30 minutes' where id = %s returning id
                    )
                    select count(*) from updated
                """, (interview_id,)).fetchone()
            return {"updated": changed == 1}

        @app.post("/__playwright/fail-next-delivery", include_in_schema=False)
        def fail_next_delivery():
            provider = FakeEmailProvider()
            provider.failure = DeliveryError(retryable=False)
            return {"processed": deliver_one(provider)}

        with (
            patch.object(account.httpx, "get", side_effect=fake_auth),
            private_storage_stub(),
            scanner_stub(),
        ):
            uvicorn.run(app, host="127.0.0.1", port=8017, access_log=False)


if __name__ == "__main__":
    main()
