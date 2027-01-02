"""Loopback test server for browser tests against the real API and fresh PostgreSQL."""

import asyncio
import os
from threading import Event
from uuid import UUID, uuid4

import uvicorn

from interview_ai import DraftTimedOut
from interview_materials_models import SharedContent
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
        import interview_materials
        from cv_uploads import db_connection

        generation_ready = Event()
        generation_outcome = "succeeded"

        async def generate_synthetic_shared(*_):
            while not generation_ready.is_set():
                await asyncio.sleep(0.01)
            if generation_outcome == "timeout":
                raise DraftTimedOut()
            criterion_id = uuid4()
            return SharedContent(
                questions=[{"id": uuid4(), "text": "How did you test the hypothesis?", "criterion_ids": [criterion_id]}],
                criteria=[{
                    "id": criterion_id, "label": "Generated evidence", "description": "Tests a claim with observations.",
                    "anchors": [{"value": score, "descriptor": f"Observable behavior at score {score}."}
                                for score in range(6)],
                }],
            ), "synthetic"

        @app.post("/__playwright/shared-generation/{outcome}", include_in_schema=False)
        def finish_shared_generation(outcome: str):
            nonlocal generation_outcome
            if outcome == "wait":
                generation_ready.clear()
            elif outcome in {"succeeded", "timeout"}:
                generation_outcome = outcome
                generation_ready.set()
            else:
                raise ValueError("Unsupported synthetic generation outcome")
            return {"outcome": outcome}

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
            generation_ready.clear()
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
            patch.object(interview_materials, "generate_shared", side_effect=generate_synthetic_shared),
            private_storage_stub(),
            scanner_stub(),
        ):
            uvicorn.run(app, host="127.0.0.1", port=8017, access_log=False)


if __name__ == "__main__":
    main()
