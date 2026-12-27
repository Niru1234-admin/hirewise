"""Drain the interview outbox with an injected idempotent email provider."""

import argparse
from datetime import timedelta
import logging
import os
from typing import Protocol

import httpx
import psycopg

from cv_uploads import db_connection

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 6
CLAIM_SQL = """
    select event.id, recipient, subject, message, attempts,
           event.created_at <= now() - interval '23 hours' as expired
    from hirewise.interview_notification_outbox event
    where event.state = 'pending' and event.available_at <= now()
      and not exists (
        select 1 from hirewise.interview_notification_outbox previous
        where previous.interview_id = event.interview_id
          and previous.version < event.version and previous.state = 'pending'
      )
    order by event.available_at, event.id
    limit 1 for update of event skip locked
"""


class DeliveryError(Exception):
    def __init__(self, *, retryable: bool):
        super().__init__("Email provider did not accept delivery.")
        self.retryable = retryable


class EmailProvider(Protocol):
    def send(self, *, recipient: str, subject: str, message: str, idempotency_key: str) -> None: ...


def deliver_one(provider: EmailProvider, *, connect=db_connection) -> bool:
    """Hold a row lock for one bounded provider request, then commit its outcome."""
    with connect() as connection, connection.transaction():
        row = connection.execute(CLAIM_SQL).fetchone()
        if row is None:
            return False
        event_id, recipient, subject, message, attempts, expired = row
        if expired:
            state = "failed"
            delay = timedelta()
        else:
            attempts += 1
            try:
                provider.send(
                    recipient=recipient, subject=subject, message=message,
                    idempotency_key=f"hirewise/interviews/{event_id}",
                )
            except DeliveryError as error:
                state = "pending" if error.retryable and attempts < MAX_ATTEMPTS else "failed"
                delay = timedelta(seconds=30 * 2 ** (attempts - 1))
            else:
                state = "sent"
                delay = timedelta()
        connection.execute(
            """update hirewise.interview_notification_outbox
               set state = %s, attempts = %s, available_at = now() + %s,
                   sent_at = case when %s = 'sent' then now() end
               where id = %s""",
            (state, attempts, delay, state, event_id),
        )
    log = logger.info if state == "sent" else logger.warning
    log("Interview email event=%s state=%s attempts=%s", event_id, state, attempts)
    return True


class ResendEmailProvider:
    def __init__(self, client: httpx.Client, *, sender: str):
        self.client = client
        self.sender = sender

    def send(self, *, recipient: str, subject: str, message: str, idempotency_key: str) -> None:
        try:
            response = self.client.post(
                "https://api.resend.com/emails",
                headers={"Idempotency-Key": idempotency_key},
                json={"from": self.sender, "to": [recipient], "subject": subject, "text": message},
            )
        except httpx.RequestError:
            raise DeliveryError(retryable=True) from None
        if not response.is_success:
            raise DeliveryError(retryable=response.status_code in (408, 409, 429) or response.status_code >= 500)


def main() -> None:
    parser = argparse.ArgumentParser(description="Send queued HireWise candidate interview emails.")
    parser.add_argument("--send-live", action="store_true", help="Explicitly authorize live email delivery.")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    if not args.send_live or not 1 <= args.limit <= 100:
        parser.error("Live delivery requires --send-live and a limit between 1 and 100.")
    sender = os.getenv("INTERVIEW_EMAIL_FROM")
    api_key = os.getenv("RESEND_API_KEY")
    if not sender or not api_key or not os.getenv("DATABASE_URL"):
        parser.error("Set INTERVIEW_EMAIL_FROM, RESEND_API_KEY, and DATABASE_URL in the worker environment.")
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    with httpx.Client(
        headers={"Authorization": f"Bearer {api_key}"}, timeout=8, follow_redirects=False,
    ) as client:
        provider = ResendEmailProvider(client, sender=sender)
        try:
            for _ in range(args.limit):
                if not deliver_one(provider):
                    break
        except (psycopg.Error, KeyError) as error:
            logger.error("Interview outbox unavailable (%s)", type(error).__name__)
            raise SystemExit(1) from None


if __name__ == "__main__":
    main()
