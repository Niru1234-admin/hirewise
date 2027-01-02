import logging
import os
from datetime import datetime
from pathlib import Path
from uuid import UUID

import psycopg
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException
from psycopg.rows import dict_row
from pydantic import BaseModel

from typing import Literal

from cv_uploads import router as cv_upload_router

from applications import router as applications_router
from application_withdrawals import router as application_withdrawals_router
from account import get_my_account
from account import router as account_router

from manual_screening import router as manual_screening_router
from staff import router as staff_router
from staff_role_access import router as staff_role_access_router
from staff_account_admin import router as staff_account_admin_router

from cv_profiles import router as cv_profile_router
from vacancy_criteria import router as vacancy_criteria_router
from cv_match_scores import router as cv_match_scores_router
from cv_match_evidence import router as cv_match_evidence_router
from cv_match_ranking import router as cv_match_ranking_router
from vacancy_management import router as vacancy_management_router
from vacancy_lifecycle import router as vacancy_lifecycle_router
from interview_rounds import router as interview_rounds_router
from interview_scheduling import router as interview_scheduling_router
from interview_materials import router as interview_materials_router
from interview_preparation import router as interview_preparation_router
from interview_evaluation import router as interview_evaluation_router

load_dotenv(Path(__file__).with_name(".env"))

app = FastAPI(title="Hirewise API")
app.include_router(cv_upload_router)
app.include_router(applications_router)
app.include_router(application_withdrawals_router)
app.include_router(account_router)
app.include_router(staff_router)
app.include_router(manual_screening_router)
app.include_router(staff_role_access_router)
app.include_router(staff_account_admin_router)
app.include_router(cv_profile_router)
app.include_router(vacancy_criteria_router)
app.include_router(cv_match_scores_router)
app.include_router(cv_match_evidence_router)
app.include_router(cv_match_ranking_router)
app.include_router(vacancy_management_router)
app.include_router(vacancy_lifecycle_router)
app.include_router(interview_rounds_router)
app.include_router(interview_scheduling_router)
app.include_router(interview_materials_router)
app.include_router(interview_preparation_router)
app.include_router(interview_evaluation_router)
logger = logging.getLogger(__name__)


class Vacancy(BaseModel):
    id: UUID
    title: str
    description: str
    deadline: datetime


def read_open_vacancies() -> list[dict]:
    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise RuntimeError("DATABASE_URL is missing")

    with psycopg.connect(
        database_url,
        row_factory=dict_row,
        connect_timeout=5,
    ) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                select id, title, description, deadline
                from hirewise.open_vacancies
                order by deadline, id
                """
            )
            return cursor.fetchall()


@app.get(
    "/api/vacancies",
    response_model=list[Vacancy],
    dependencies=[Depends(get_my_account)],
)

def list_vacancies():
    try:
        return read_open_vacancies()
    except (psycopg.Error, RuntimeError) as error:
        logger.error("Vacancy lookup failed (%s)", type(error).__name__)
        raise HTTPException(
            status_code=503,
            detail="Vacancies are temporarily unavailable.",
        ) from error

class VacancyDetail(Vacancy):
    status: Literal["open", "closed"]


def read_public_vacancy(vacancy_id: UUID) -> dict | None:
    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise RuntimeError("DATABASE_URL is missing")

    with psycopg.connect(
        database_url,
        row_factory=dict_row,
        connect_timeout=5,
    ) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                select id, title, description, deadline, status
                from hirewise.public_vacancy_details
                where id = %s
                """,
                (vacancy_id,),
            )
            return cursor.fetchone()


@app.get(
    "/api/vacancies/{vacancy_id}",
    response_model=VacancyDetail,
    dependencies=[Depends(get_my_account)],
)

def get_vacancy(vacancy_id: UUID):
    try:
        vacancy = read_public_vacancy(vacancy_id)
    except (psycopg.Error, RuntimeError) as error:
        logger.error("Vacancy detail lookup failed (%s)", type(error).__name__)
        raise HTTPException(
            status_code=503,
            detail="Vacancy details are temporarily unavailable.",
        ) from error

    if vacancy is None:
        raise HTTPException(status_code=404, detail="Vacancy not found.")

    return vacancy
