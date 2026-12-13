import io
import logging
import os
from pathlib import PurePosixPath
from uuid import UUID, uuid4

import httpx
import psycopg
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from pypdf import PdfReader
from account import Account, get_my_account

from urllib.parse import quote

router = APIRouter()
logger = logging.getLogger(__name__)

MAX_BYTES = 5 * 1024 * 1024
BUCKET = "candidate-cvs"


class UploadResult(BaseModel):
    upload_id: UUID
    filename: str


def db_connection():
    return psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5)


def check_vacancy(connection, vacancy_id: UUID):
    row = connection.execute(
        """
        select status
        from hirewise.public_vacancy_details
        where id = %s
        """,
        (vacancy_id,),
    ).fetchone()

    if row is None:
        raise HTTPException(404, "Vacancy not found.")

    if row[0] != "open":
        raise HTTPException(409, "This vacancy has closed.")


def read_pdf(cv: UploadFile) -> tuple[str, bytes]:
    filename = PurePosixPath((cv.filename or "").replace("\\", "/")).name

    if not filename.lower().endswith(".pdf") or len(filename) > 255:
        raise HTTPException(415, "Choose a PDF with a valid filename.")

    data = cv.file.read(MAX_BYTES + 1)

    if not data:
        raise HTTPException(422, "The PDF is empty.")

    if len(data) > MAX_BYTES:
        raise HTTPException(413, "The PDF exceeds 5 MiB.")

    if not data.startswith(b"%PDF-"):
        raise HTTPException(415, "Choose a valid PDF.")

    try:
        reader = PdfReader(io.BytesIO(data))
        readable = not reader.is_encrypted and len(reader.pages) > 0
    except Exception:
        # Malformed PDF input can raise several parser exceptions.
        readable = False

    if not readable:
        raise HTTPException(422, "Choose a readable, unencrypted PDF.")

    return filename, data


def storage_request(method: str, key: str, data: bytes | None = None):
    base = os.environ["SUPABASE_URL"].rstrip("/")
    secret = os.environ["SUPABASE_STORAGE_KEY"]
    headers = {"apikey": secret, "Authorization": f"Bearer {secret}"}

    if data is not None:
        headers["Content-Type"] = "application/pdf"

    result = httpx.request(
        method,
        f"{base}/storage/v1/object/{BUCKET}/{key}",
        headers=headers,
        content=data,
        timeout=20,
    )

    if method == "DELETE" and result.status_code == 404:
        return

    result.raise_for_status()

def read_candidate_cv_pdf(object_path: str) -> bytes:
    base_url = os.environ["SUPABASE_URL"].rstrip("/")
    storage_key = os.environ["SUPABASE_STORAGE_KEY"]
    encoded_path = quote(object_path, safe="/")

    response = httpx.get(
        f"{base_url}/storage/v1/object/authenticated/{BUCKET}/{encoded_path}",
        headers={
            "apikey": storage_key,
            "Authorization": f"Bearer {storage_key}",
        },
        timeout=10.0,
    )
    response.raise_for_status()

    if not response.content.startswith(b"%PDF-"):
        raise ValueError("Stored CV is not a PDF.")

    return response.content

def save_upload(
    vacancy_id: UUID, filename: str, data: bytes, candidate_id: UUID
) -> UUID:
    upload_id = uuid4()
    key = f"{vacancy_id}/{upload_id}.pdf"

    with db_connection() as connection:
        check_vacancy(connection, vacancy_id)

    storage_request("POST", key, data)

    try:
        with db_connection() as connection:
            # Serialize this final check with a recruiter closing the vacancy.
            connection.execute(
                "select id from hirewise.vacancies where id = %s for share",
                (vacancy_id,),
            )
            saved = connection.execute(
                """
                insert into hirewise.cv_uploads
                    (id, vacancy_id, candidate_id, storage_key,
                     original_filename, size_bytes)
                select %s, id, %s, %s, %s, %s
                from hirewise.open_vacancies
                where id = %s and deadline > clock_timestamp()
                returning id
                """,
                (upload_id, candidate_id, key, filename, len(data), vacancy_id),
            ).fetchone()

            if saved is None:
                raise HTTPException(409, "This vacancy has closed.")
    except Exception:
        try:
            storage_request("DELETE", key)
        except (httpx.HTTPError, KeyError):
            logger.error("Cleanup required for CV storage key %s", key)
        raise

    return upload_id


@router.post(
    "/api/vacancies/{vacancy_id}/cv-uploads",
    status_code=201,
    response_model=UploadResult,
)
def upload_cv(
    vacancy_id: UUID,
    account: Account = Depends(get_my_account),
    cv: UploadFile = File(...),
) -> UploadResult:
    try:
        filename, data = read_pdf(cv)
        upload_id = save_upload(vacancy_id, filename, data, account.id)
    except (psycopg.Error, httpx.HTTPError, KeyError) as exc:
        logger.error("CV upload failed (%s)", type(exc).__name__)
        raise HTTPException(503, "Uploads are temporarily unavailable.") from exc

    return UploadResult(upload_id=upload_id, filename=filename)


def purge_expired_uploads():
    removed = 0

    while True:
        with db_connection() as connection:
            row = connection.execute(
                """
                select id, storage_key
                from hirewise.cv_uploads
                where expires_at <= now()
                and consumed_at is null
                order by expires_at
                limit 1
                for update skip locked
                """
            ).fetchone()

            if row is None:
                break

            upload_id, key = row
            storage_request("DELETE", key)
            connection.execute(
                "delete from hirewise.cv_uploads where id = %s",
                (upload_id,),
            )
            removed += 1

    return removed