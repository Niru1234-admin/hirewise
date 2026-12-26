from datetime import UTC, datetime, timedelta
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints
from pydantic import field_validator, model_validator

from interview_rounds import InterviewRound

InterviewStatus = Literal["scheduled", "invited", "cancelled"]
MeetingURL = Annotated[str, StringConstraints(min_length=1, max_length=2048)]
Location = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]


def safe_meeting_url(value: str) -> str:
    """Validate direct join links using provider-specific URL rules."""
    error = "Use a direct HTTPS join link from Google Meet, Zoom, or Microsoft Teams."
    if any(ord(character) < 33 or ord(character) > 126 for character in value) or "\\" in value:
        raise ValueError(error)
    parts = urlsplit(value)
    host = parts.hostname or ""
    if parts.scheme != "https" or parts.netloc.lower() != host or "#" in value:
        raise ValueError(error)
    if host == "meet.google.com":
        if re.fullmatch(r"/[a-z]{3}-[a-z]{4}-[a-z]{3}", parts.path) and not parts.query:
            return value
    if re.fullmatch(r"(?:[a-z0-9-]+\.)?zoom\.us", host):
        if re.fullmatch(r"/j/[0-9]{9,11}", parts.path) and re.fullmatch(
            r"(?:pwd=[A-Za-z0-9_-]+)?", parts.query
        ):
            return value
    if host in ("teams.microsoft.com", "teams.live.com"):
        if re.fullmatch(r"/(?:l/meetup-join/[A-Za-z0-9_.:%@+=-]+/0|meet/[0-9]+)", parts.path):
            if re.fullmatch(r"(?:(?:context|p)=[A-Za-z0-9_.%~+=-]+)?", parts.query):
                return value
    raise ValueError(error)


def reject_controls(value: str | None) -> str | None:
    if value is not None and any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValueError("Text cannot contain control characters.")
    return value


class Booking(BaseModel):
    model_config = ConfigDict(extra="forbid")
    interviewer_id: UUID
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    meeting_url: MeetingURL | None = None
    location: Location | None = None

    @field_validator("starts_at", "ends_at", mode="before")
    @classmethod
    def require_iso_timestamp(cls, value):
        if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}T", value):
            raise ValueError("Enter a date and time with a UTC offset.")
        return value

    @field_validator("meeting_url")
    @classmethod
    def validate_link(cls, value: str | None) -> str | None:
        return safe_meeting_url(value) if value is not None else None

    @field_validator("location")
    @classmethod
    def validate_location(cls, value: str | None) -> str | None:
        return reject_controls(value)

    @model_validator(mode="after")
    def validate_arrangements(self):
        try:
            self.starts_at = self.starts_at.astimezone(UTC)
            self.ends_at = self.ends_at.astimezone(UTC)
        except OverflowError:
            raise ValueError("Enter a supported calendar date.") from None
        if not timedelta(minutes=1) <= self.ends_at - self.starts_at <= timedelta(hours=8):
            raise ValueError("Interviews must last between 1 minute and 8 hours.")
        if (self.meeting_url is None) == (self.location is None):
            raise ValueError("Enter a meeting link or an in-person location.")
        return self


class VersionedChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(strict=True, ge=1, le=2147483647)


class ScheduleInterview(Booking):
    plan_version: int = Field(strict=True, ge=1, le=2147483647)
    round_number: int = Field(strict=True, ge=1, le=2147483647)


class RescheduleInterview(Booking, VersionedChange):
    pass


class CancelInterview(VersionedChange):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        reject_controls(value)
        return value


class InterviewDetails(BaseModel):
    id: UUID
    vacancy_title: str
    round_number: int
    round_title: str
    round_kind: Literal["interview", "practical_assessment"]
    starts_at: datetime
    ends_at: datetime
    meeting_url: str | None
    location: str | None
    status: InterviewStatus
    cancellation_reason: str | None


class AssignedInterview(InterviewDetails):
    candidate_name: str


class RecruiterInterview(InterviewDetails):
    interviewer_id: UUID
    version: int
    plan_version: int
    notification_status: Literal["pending", "sent", "failed"] | None


class InterviewerOption(BaseModel):
    id: UUID
    name: str


class InterviewWorkspace(BaseModel):
    interviews: list[RecruiterInterview]
    interviewers: list[InterviewerOption]
    plan_version: int
    rounds: list[InterviewRound]
    can_schedule: bool
