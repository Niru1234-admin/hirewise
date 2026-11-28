import logging
import os
from datetime import datetime
from pathlib import Path
from uuid import UUID

import psycopg
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from psycopg.rows import dict_row
from pydantic import BaseModel


load_dotenv(Path(__file__).with_name(".env"))

app = FastAPI(title="Hirewise API")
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


@app.get("/api/vacancies", response_model=list[Vacancy])
def list_vacancies():
    try:
        return read_open_vacancies()
    except (psycopg.Error, RuntimeError) as error:
        logger.error("Vacancy lookup failed (%s)", type(error).__name__)
        raise HTTPException(
            status_code=503,
            detail="Vacancies are temporarily unavailable.",
        ) from error