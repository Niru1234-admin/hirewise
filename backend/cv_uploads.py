import asyncio
from hashlib import sha256
import logging
import os
import time
from threading import BoundedSemaphore
from unicodedata import category
from pathlib import PurePosixPath
from uuid import UUID, uuid4

import httpx
import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from pydantic import BaseModel
from cv_documents import MAX_PDF_BYTES
from cv_file_security import (
    CvVerificationUnavailable, UnsafeCv, check_pdf_envelope, pdf_worker, scan_cv, verify_pdf,
)
from screening_consent import PRIVATE_HEADERS
from account import Account, get_my_account

from urllib.parse import quote

router = APIRouter()
logger = logging.getLogger(__name__)

MAX_BYTES = MAX_PDF_BYTES
MAX_MULTIPART_BYTES = MAX_BYTES + 16 * 1024
_upload_slots = BoundedSemaphore(4)
BUCKET = "candidate-cvs"


class UploadResult(BaseModel):
    upload_id: UUID
    filename: str
    page_count: int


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

    if (
        not filename.lower().endswith(".pdf") or len(filename) > 255
        or any(category(char).startswith("C") for char in filename)
        or cv.content_type not in {None, "application/pdf", "application/octet-stream"}
    ):
        raise HTTPException(415, "Choose a PDF with a valid filename.")

    data = cv.file.read(MAX_BYTES + 1)

    if not data:
        raise HTTPException(422, "The PDF is empty.")

    if len(data) > MAX_BYTES:
        raise HTTPException(413, "The PDF exceeds 5 MiB.")

    if not data.startswith(b"%PDF-"):
        raise HTTPException(415, "Choose a valid PDF.")

    return filename, data


def storage_request(method: str, key: str, data: bytes | None = None):
    base = os.environ["SUPABASE_URL"].rstrip("/")
    secret = os.environ["SUPABASE_STORAGE_KEY"]
    headers = {"apikey": secret, "Authorization": f"Bearer {secret}"}

    if data is not None:
        headers["Content-Type"] = "application/pdf"
        headers["x-upsert"] = "false"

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

def read_candidate_cv_pdf(object_path: str, verified_sha256: bytes | None = None) -> bytes:
    base_url = os.environ["SUPABASE_URL"].rstrip("/")
    storage_key = os.environ["SUPABASE_STORAGE_KEY"]
    encoded_path = quote(object_path, safe="/")

    deadline = time.monotonic() + 15
    data = bytearray()
    with httpx.stream(
        "GET", f"{base_url}/storage/v1/object/authenticated/{BUCKET}/{encoded_path}",
        headers={
            "apikey": storage_key,
            "Authorization": f"Bearer {storage_key}",
            "Accept-Encoding": "identity",
        },
        timeout=5.0,
    ) as response:
        response.raise_for_status()
        if response.headers.get("Content-Encoding", "identity") != "identity":
            raise UnsafeCv()
        for chunk in response.iter_raw(chunk_size=65536):
            if len(data) + len(chunk) > MAX_BYTES:
                raise UnsafeCv()
            if time.monotonic() > deadline:
                raise CvVerificationUnavailable()
            data.extend(chunk)

    pdf = bytes(data)
    if verified_sha256 is None:
        verify_pdf(pdf)
    else:
        check_pdf_envelope(pdf)
        if sha256(pdf).digest() != verified_sha256:
            raise UnsafeCv()
        scan_cv(pdf)
    return pdf

def save_upload(
    vacancy_id: UUID, filename: str, data: bytes, candidate_id: UUID, page_count: int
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
                     original_filename, size_bytes, verified_sha256, verified_page_count)
                select %s, id, %s, %s, %s, %s, %s, %s
                from hirewise.open_vacancies
                where id = %s and deadline > clock_timestamp()
                returning id
                """,
                (upload_id, candidate_id, key, filename, len(data), sha256(data).digest(), page_count, vacancy_id),
            ).fetchone()

            if saved is None:
                raise HTTPException(409, "This vacancy has closed.")
    except HTTPException:
        # The vacancy check found no row to commit.
        try:
            storage_request("DELETE", key)
        except (httpx.HTTPError, KeyError):
            logger.warning("CV storage cleanup required")
        raise
    except psycopg.Error:
        # A dropped connection during commit can leave a usable database record.
        logger.warning("CV storage reconciliation required after database error")
        raise

    return upload_id


class CvMultipartParser(MultiPartParser):
    # The body and number of concurrent uploads are already capped. Keep the
    # single unverified file in memory until ClamAV and PDF validation finish.
    spool_max_size = MAX_MULTIPART_BYTES


class UploadTooLarge(MultiPartException):
    pass


async def bounded_upload_body(request: Request):
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > MAX_MULTIPART_BYTES:
            raise UploadTooLarge("Upload exceeds the request limit.")
        yield chunk


def validate_and_store_upload(cv: UploadFile, vacancy_id: UUID, candidate_id: UUID) -> UploadResult:
    try:
        filename, data = read_pdf(cv)
        page_count = verify_pdf(data)
        upload_id = save_upload(vacancy_id, filename, data, candidate_id, page_count)
    except UnsafeCv as error:
        raise HTTPException(422, "Choose a readable PDF without active or unsafe content.") from error
    except (psycopg.Error, httpx.HTTPError, KeyError, CvVerificationUnavailable) as error:
        logger.warning("CV upload unavailable (%s)", type(error).__name__)
        raise HTTPException(503, "Uploads are temporarily unavailable. Please try again.") from error
    return UploadResult(upload_id=upload_id, filename=filename, page_count=page_count)


@router.post(
    "/api/vacancies/{vacancy_id}/cv-uploads",
    status_code=201,
    response_model=UploadResult,
    openapi_extra={"requestBody": {"required": True, "content": {
        "multipart/form-data": {"schema": {
            "type": "object", "required": ["cv"], "properties": {"cv": {"type": "string", "format": "binary"}},
        }},
    }}},
)
async def upload_cv(
    vacancy_id: UUID,
    request: Request,
    account: Account = Depends(get_my_account),
) -> UploadResult:
    content_type = request.headers.get("content-type", "")
    if not content_type:
        raise HTTPException(422, "Choose a PDF to upload.")
    if not content_type.lower().startswith("multipart/form-data;"):
        raise HTTPException(415, "Choose a PDF to upload.")
    if not _upload_slots.acquire(blocking=False):
        raise HTTPException(503, "Uploads are temporarily unavailable. Please try again.")
    try:
        parser = CvMultipartParser(
            request.headers, bounded_upload_body(request), max_files=1, max_fields=0,
        )
        async with asyncio.timeout(20):
            form = await parser.parse()
        try:
            cv = form.get("cv")
            if not isinstance(cv, UploadFile):
                raise HTTPException(422, "Choose a PDF to upload.")
            return await run_in_threadpool(validate_and_store_upload, cv, vacancy_id, account.id)
        finally:
            await form.close()
    except TimeoutError as error:
        raise HTTPException(408, "The upload timed out. Please try again.") from error
    except UploadTooLarge as error:
        raise HTTPException(413, "The PDF exceeds 5 MiB.") from error
    except MultiPartException as error:
        raise HTTPException(422, "Choose one PDF to upload.") from error
    finally:
        _upload_slots.release()


@router.get("/api/vacancies/{vacancy_id}/cv-uploads/{upload_id}/preview/{page}")
def preview_upload(
    vacancy_id: UUID,
    upload_id: UUID,
    page: int,
    account: Account = Depends(get_my_account),
) -> Response:
    try:
        with db_connection() as connection:
            row = connection.execute(
                """
                select storage_key, verified_sha256, verified_page_count
                from hirewise.cv_uploads
                where id = %s and vacancy_id = %s and candidate_id = %s
                  and consumed_at is null and expires_at > clock_timestamp()
                  and verified_sha256 is not null
                """,
                (upload_id, vacancy_id, account.id),
            ).fetchone()
        if row is None or not 1 <= page <= row[2]:
            raise HTTPException(404, "Preview unavailable.", headers=PRIVATE_HEADERS)
        png = pdf_worker(read_candidate_cv_pdf(row[0], row[1]), "preview", page)
    except UnsafeCv as error:
        raise HTTPException(422, "This PDF cannot be previewed.", headers=PRIVATE_HEADERS) from error
    except (psycopg.Error, httpx.HTTPError, KeyError, CvVerificationUnavailable) as error:
        logger.warning("CV preview unavailable (%s)", type(error).__name__)
        raise HTTPException(503, "Preview is temporarily unavailable.", headers=PRIVATE_HEADERS) from error
    return Response(
        png, media_type="image/png",
        headers={**PRIVATE_HEADERS, "X-Content-Type-Options": "nosniff"},
    )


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