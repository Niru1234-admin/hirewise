"""US-009: administrator-only staff provisioning and active role management."""

import logging
import os
import re
from contextlib import contextmanager
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

import httpx
import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError, field_validator

from account import Account
from cv_uploads import db_connection
from staff_role_access import require_staff_role

router = APIRouter(prefix="/api/staff/admin/accounts", tags=["staff-account-admin"])
logger = logging.getLogger(__name__)
PRIVATE = {"Cache-Control": "private, no-store"}
Role = Literal["recruiter", "interviewer", "hiring_manager", "management", "admin"]

ADMIN_LOCK = "select 1 from hirewise.staff_roles where user_id=%s and role='admin' for share"
# Serialize directory writes, including changes to another administrator.
WRITE_LOCK = "select pg_advisory_xact_lock(719009, 1)"
TARGET_LOCK = "select role from hirewise.staff_roles where user_id=%s for update"
BASE = """
select ids.user_id, u.email, coalesce(d.display_name, '') as display_name,
       coalesce(s.role, d.last_role) as role, s.user_id is not null as active,
       coalesce(d.revision, 0) as revision
from (select user_id from hirewise.staff_roles
      union select user_id from hirewise.staff_account_directory) ids
join auth.users u on u.id=ids.user_id
left join hirewise.staff_roles s on s.user_id=ids.user_id
left join hirewise.staff_account_directory d on d.user_id=ids.user_id
"""
LIST = BASE + " order by u.email, ids.user_id"
ONE = BASE + " where ids.user_id=%s"
EMAIL_EXISTS = "select 1 from auth.users where lower(email)=%s"
VERIFY_CREATED = "select 1 from auth.users where id=%s and lower(email)=%s"
INSERT_ROLE = "insert into hirewise.staff_roles(user_id, role) values (%s,%s)"
INSERT_DIRECTORY = """
insert into hirewise.staff_account_directory(user_id, display_name, last_role, updated_by)
values (%s,%s,%s,%s)
"""
UPDATE_ROLE = "update hirewise.staff_roles set role=%s where user_id=%s"
INSERT_AUDIT_EVENT = """
insert into hirewise.staff_account_audit
    (actor_id, target_user_id, action, previous_role, new_role)
values (%s, %s, %s, %s, %s)
"""
ROLE_DELETE_TABLE_LOCK = "lock table hirewise.staff_roles in row exclusive mode"
# DELETE acquires a table-level RowExclusiveLock; the catalog checks fail closed
# if the reviewed migration is absent, a new inbound FK appears, or a custom
# enabled DELETE trigger is introduced. Never allow accidental cascading loss.
DELETE_ROLE = """
delete from hirewise.staff_roles where user_id=%s
  and not exists (select 1 from pg_constraint
    where contype='f' and confrelid='hirewise.staff_roles'::regclass)
  and not exists (select 1 from pg_trigger
    where tgrelid='hirewise.staff_roles'::regclass and not tgisinternal
      and tgenabled<>'D' and (tgtype::integer & 8)<>0)
  and exists (select 1 from pg_constraint
    where contype='f' and conrelid=to_regclass('hirewise.recruiter_vacancy_assignments')
      and conname='recruiter_vacancy_assignments_recruiter_id_fkey'
      and confrelid='auth.users'::regclass and convalidated and confdeltype='r')
returning user_id
"""
SAVE_DIRECTORY = """
insert into hirewise.staff_account_directory
  (user_id, display_name, last_role, updated_by, deactivated_at)
values (%s,%s,%s,%s, case when %s then now() else null end)
on conflict(user_id) do update set
  display_name=excluded.display_name, last_role=excluded.last_role,
  updated_by=excluded.updated_by, updated_at=now(),
  deactivated_at=excluded.deactivated_at,
  revision=hirewise.staff_account_directory.revision+1
"""


def fail(status: int, message: str) -> HTTPException:
    return HTTPException(status, detail=message, headers=PRIVATE)


class ManagedStaff(BaseModel):
    user_id: UUID
    email: str
    display_name: str
    role: Role
    active: bool
    revision: int


class StaffFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str
    role: Role

    @field_validator("display_name")
    @classmethod
    def valid_name(cls, value: str) -> str:
        value = value.strip()
        if not 1 <= len(value) <= 120:
            raise ValueError("Enter a name of 1–120 characters.")
        return value


class StaffCreate(StaffFields):
    email: str
    password: SecretStr

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        value = value.strip().lower()
        if len(value) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+", value):
            raise ValueError("Enter a valid email.")
        return value

    @field_validator("password")
    @classmethod
    def valid_password(cls, value: SecretStr) -> SecretStr:
        if not 12 <= len(value.get_secret_value()) <= 128:
            raise ValueError("Use a password of 12–128 characters.")
        return value


class StaffSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int
    expected_role: Role


class StaffEdit(StaffFields, StaffSnapshot):
    pass


async def parse_create(request: Request) -> StaffCreate:
    # Do not let default validation echo a submitted password back to the client.
    try:
        raw = await request.body()
        if len(raw) > 8192:
            raise ValueError("Request too large")
        return StaffCreate.model_validate_json(raw)
    except (ValidationError, ValueError):
        raise fail(422, "Check the name, email, role and password (12–128 characters).") from None


@contextmanager
def transaction(admin: Account, *, write: bool = False):
    try:
        with db_connection() as connection, connection.transaction():
            if write:
                connection.execute(WRITE_LOCK)
            # Recheck the verified actor inside the same transaction.
            if connection.execute(ADMIN_LOCK, (admin.id,)).fetchone() is None:
                raise fail(403, "Access denied.")
            yield connection
    except (psycopg.Error, KeyError) as error:
        logger.warning("Staff account operation failed (%s)", type(error).__name__)
        raise fail(503, "Staff account service unavailable. Refresh before retrying.") from None


def from_row(row) -> ManagedStaff:
    return ManagedStaff(user_id=row[0], email=row[1], display_name=row[2],
                        role=row[3], active=row[4], revision=row[5])


def load_one(connection, user_id: UUID) -> ManagedStaff:
    row = connection.execute(ONE, (user_id,)).fetchone()
    if row is None:
        raise fail(404, "Staff account not found.")
    return from_row(row)


def lock_active(connection, user_id: UUID, expected: StaffSnapshot) -> ManagedStaff:
    locked = connection.execute(TARGET_LOCK, (user_id,)).fetchone()
    current = load_one(connection, user_id)
    if locked is None or not current.active:
        raise fail(409, "This account is inactive. Refresh the list.")
    if current.revision != expected.expected_revision or current.role != expected.expected_role:
        raise fail(409, "This account changed. Refresh before continuing.")
    return current


def create_auth_user(fields: StaffCreate) -> UUID:
    # Provision only on the explicitly enabled development project or local stack.
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = os.getenv("STAFF_ADMIN_SECRET_KEY", "").strip()
    if os.getenv("STAFF_ADMIN_DEV_PROVISIONING") != "true":
        raise fail(503, "Development staff provisioning is disabled.")
    parsed = urlsplit(url)
    hosted = parsed.scheme == "https" and re.fullmatch(r"[a-z0-9-]+\.supabase\.co", parsed.netloc)
    loopback = parsed.scheme == "http" and re.fullmatch(r"127\.0\.0\.1:[0-9]{1,5}", parsed.netloc)
    if (
        not (hosted or loopback)
        or parsed.path or parsed.query or parsed.fragment
        or not key.startswith(("sb_secret_", "eyJ"))
    ):
        raise fail(503, "Staff provisioning is not configured.")
    headers = {"apikey": key, "Content-Type": "application/json"}
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    try:
        response = httpx.post(
            f"{url}/auth/v1/admin/users", headers=headers,
            json={"email": fields.email, "password": fields.password.get_secret_value(),
                  "email_confirm": True},
            timeout=10, follow_redirects=False, trust_env=False,
        )
    except httpx.RequestError:
        raise fail(503, "Account creation could not be confirmed. Check Auth before retrying.") from None
    if response.status_code not in (200, 201):
        try:
            code = response.json().get("code") or response.json().get("error_code")
        except (ValueError, AttributeError):
            code = None
        if code in ("email_exists", "user_already_exists"):
            raise fail(409, "An account already uses this email address.")
        if code in ("weak_password", "email_address_invalid", "validation_failed"):
            raise fail(422, "The authentication service rejected the email or password.")
        raise fail(503, "Could not create staff account. Check Auth before retrying.")
    try:
        body = response.json()
        # Auth admin returns a user object; some client wrappers nest it.
        user = body.get("user", body)
        if user["email"].lower() != fields.email:
            raise ValueError("Unexpected email")
        return UUID(user["id"])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise fail(503, "Account creation could not be confirmed. Check Auth before retrying.") from None


@router.get("", response_model=list[ManagedStaff])
def list_accounts(response: Response, admin: Account = Depends(require_staff_role("admin"))):
    response.headers.update(PRIVATE)
    with transaction(admin) as connection:
        return [from_row(row) for row in connection.execute(LIST).fetchall()]


@router.post("", status_code=201, response_model=ManagedStaff)
def create_account(response: Response, admin: Account = Depends(require_staff_role("admin")),
                   fields: StaffCreate = Depends(parse_create)):
    response.headers.update(PRIVATE)
    with transaction(admin, write=True) as connection:
        if connection.execute(EMAIL_EXISTS, (fields.email,)).fetchone() is not None:
            raise fail(409, "An account already uses this email address.")
        user_id = create_auth_user(fields)
        # Never grant access to an unverified/mismatched identity or another project.
        if connection.execute(VERIFY_CREATED, (user_id, fields.email)).fetchone() is None:
            raise fail(503, "New identity could not be verified. Check Auth before retrying.")
        connection.execute(INSERT_ROLE, (user_id, fields.role))
        connection.execute(INSERT_DIRECTORY, (user_id, fields.display_name, fields.role, admin.id))
        connection.execute(INSERT_AUDIT_EVENT, (admin.id, user_id, "created", None, fields.role))
        return load_one(connection, user_id)
    # Auth and Postgres are separate transactions: a failure after Auth creation
    # can leave an identity with no staff role. Never auto-grant or auto-delete it.


@router.patch("/{user_id}", response_model=ManagedStaff)
def update_account(user_id: UUID, fields: StaffEdit, response: Response,
                   admin: Account = Depends(require_staff_role("admin"))):
    response.headers.update(PRIVATE)
    with transaction(admin, write=True) as connection:
        current = lock_active(connection, user_id, fields)
        if user_id == admin.id and fields.role != current.role:
            raise fail(409, "You cannot change your own administrator role.")
        connection.execute(UPDATE_ROLE, (fields.role, user_id))
        connection.execute(SAVE_DIRECTORY, (user_id, fields.display_name, fields.role, admin.id, False))
        connection.execute(INSERT_AUDIT_EVENT, (admin.id, user_id, "updated", current.role, fields.role))
        return load_one(connection, user_id)


@router.post("/{user_id}/deactivate", response_model=ManagedStaff)
def deactivate_account(user_id: UUID, fields: StaffSnapshot, response: Response,
                       admin: Account = Depends(require_staff_role("admin"))):
    response.headers.update(PRIVATE)
    with transaction(admin, write=True) as connection:
        if user_id == admin.id:
            raise fail(409, "You cannot deactivate your own administrator account.")
        current = lock_active(connection, user_id, fields)
        connection.execute(SAVE_DIRECTORY, (user_id, current.display_name, current.role, admin.id, True))
        # Revokes the existing staff role on subsequent server authorization checks.
        # Retains auth.users, directory and recruitment history.
        connection.execute(ROLE_DELETE_TABLE_LOCK)
        revoked = connection.execute(DELETE_ROLE, (user_id,)).fetchone()
        if revoked is None:
            # Raising rolls back the directory update in this transaction too.
            raise fail(503, "Staff deactivation is disabled until the assignment-protection migration is verified.")
        connection.execute(INSERT_AUDIT_EVENT, (admin.id, user_id, "deactivated", current.role, None))
        return load_one(connection, user_id)
