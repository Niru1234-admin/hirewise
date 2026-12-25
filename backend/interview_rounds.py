from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from account import Account
from staff import require_recruiter
from vacancy_criteria import PRIVATE_HEADERS, criteria_transaction, read_assigned_description

router = APIRouter(prefix="/api/staff/recruiter/vacancies/{vacancy_id}/interview-rounds")

LATEST_PLAN_SQL = """
    select id, version
    from hirewise.vacancy_interview_plan_versions
    where vacancy_id = %s
    order by version desc
    limit 1
"""

PLAN_ROUNDS_SQL = """
    select round_number, title, kind, required
    from hirewise.vacancy_interview_rounds
    where plan_version_id = %s
    order by round_number
"""

INSERT_PLAN_SQL = """
    insert into hirewise.vacancy_interview_plan_versions (vacancy_id, version, created_by)
    values (%s, %s, %s)
    returning id
"""

INSERT_ROUND_SQL = """
    insert into hirewise.vacancy_interview_rounds (plan_version_id, round_number, title, kind, required)
    values (%s, %s, %s, %s, %s)
"""


class InterviewRound(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    round_number: int = Field(gt=0)
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    kind: Literal["interview", "practical_assessment"]
    required: bool

    @field_validator("title")
    @classmethod
    def valid_title(cls, title: str) -> str:
        if "\x00" in title:
            raise ValueError("Round titles cannot contain a null character.")
        return title


class InterviewPlanUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    expected_version: int = Field(ge=0)
    rounds: list[InterviewRound]

    @field_validator("rounds")
    @classmethod
    def consecutive_rounds(cls, rounds: list[InterviewRound]) -> list[InterviewRound]:
        if any(round.round_number != number for number, round in enumerate(rounds, start=1)):
            raise ValueError("Submit rounds in order with consecutive round numbers starting at 1.")
        return rounds


class InterviewPlan(BaseModel):
    version: int
    rounds: list[InterviewRound]


@router.get("", response_model=InterviewPlan)
def get_interview_rounds(
    vacancy_id: UUID,
    response: Response,
    recruiter: Account = Depends(require_recruiter),
) -> InterviewPlan:
    response.headers.update(PRIVATE_HEADERS)
    with criteria_transaction("interview rounds") as connection:
        read_assigned_description(connection, recruiter.id, vacancy_id)
        plan = connection.execute(LATEST_PLAN_SQL, (vacancy_id,)).fetchone()
        if plan is None:
            return InterviewPlan(version=0, rounds=[])

        plan_id, version = plan
        rows = connection.execute(PLAN_ROUNDS_SQL, (plan_id,)).fetchall()
        return InterviewPlan(
            version=version,
            rounds=[
                InterviewRound(round_number=number, title=title, kind=kind, required=required)
                for number, title, kind, required in rows
            ],
        )


@router.put("", response_model=InterviewPlan)
def replace_interview_rounds(
    vacancy_id: UUID,
    change: InterviewPlanUpdate,
    response: Response,
    recruiter: Account = Depends(require_recruiter),
) -> InterviewPlan:
    response.headers.update(PRIVATE_HEADERS)
    with criteria_transaction("interview rounds") as connection:
        # Lock the vacancy before reading the version, including the first save.
        # The same query locks the active role and assignment through commit.
        read_assigned_description(connection, recruiter.id, vacancy_id, lock_for_approval=True)
        current = connection.execute(LATEST_PLAN_SQL, (vacancy_id,)).fetchone()
        version = current[1] if current else 0
        if change.expected_version != version:
            raise HTTPException(
                409, "Interview rounds changed. Reload before saving.", headers=PRIVATE_HEADERS
            )

        next_version = version + 1
        (plan_id,) = connection.execute(
            INSERT_PLAN_SQL, (vacancy_id, next_version, recruiter.id)
        ).fetchone()
        if change.rounds:
            with connection.cursor() as cursor:
                cursor.executemany(
                    INSERT_ROUND_SQL,
                    [
                        (plan_id, round.round_number, round.title, round.kind, round.required)
                        for round in change.rounds
                    ],
                )

        return InterviewPlan(version=next_version, rounds=change.rounds)
