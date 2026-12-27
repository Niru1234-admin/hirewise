"""Synthetic scanner protocol and private storage fixtures for tests only."""
from contextlib import contextmanager
import io
import os
import socketserver
import struct
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

import httpx
from psycopg.types.json import Jsonb
from pypdf import PdfWriter
from pypdf.actions import JavaScript

from vacancy_criteria import criteria_key

SYNTHETIC_CRITERIA = [
    {"name": "Python", "priority": "must_have", "source_excerpt": "", "weight_bps": 7025},
    {"name": "SQL", "priority": "nice_to_have", "source_excerpt": "", "weight_bps": 2975},
]


def synthetic_pdf(pages=1, *, active=False):
    document = PdfWriter()
    for _ in range(pages):
        document.add_blank_page(width=612, height=792)
    if active:
        document.add_open_action(JavaScript("void 0"))
    target = io.BytesIO()
    document.write(target)
    return target.getvalue()


def seed_screening(connection, fixture):
    for name in ("screening-accept", "screening-decline"):
        user_id = uuid4()
        fixture.users[name] = user_id
        connection.execute("insert into auth.users (id, email) values (%s, %s)", (user_id, fixture.email(name)))
    drafts = {}
    for name, vacancy_id in fixture.vacancies.items():
        connection.execute("update hirewise.vacancies set status = 'published' where id = %s", (vacancy_id,))
        key = criteria_key(vacancy_id, "Synthetic fixture")
        drafts[name] = connection.execute(
            """
            insert into hirewise.vacancy_criteria_drafts (vacancy_id, description_sha256, criteria, created_by)
            values (%s, %s, %s, %s) returning id
            """,
            (*key, Jsonb(SYNTHETIC_CRITERIA), fixture.users["recruiter"]),
        ).fetchone()[0]
    return drafts


@contextmanager
def scanner_stub(reply=b"stream: OK\0"):
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.request.settimeout(3)
            if self.rfile.read(10) != b"zINSTREAM\0":
                return
            while True:
                size, = struct.unpack("!I", self.rfile.read(4))
                if size == 0:
                    break
                self.rfile.read(size)
            self.wfile.write(reply)

    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            with patch.dict(os.environ, {
                "HIREWISE_CLAMD_SOCKET": "",
                "HIREWISE_CLAMD_PORT": str(server.server_address[1]),
            }):
                yield
        finally:
            server.shutdown()
            thread.join()


@contextmanager
def private_storage_stub():
    objects = {}

    def write_object(method, key, data=None):
        if method == "POST":
            assert key not in objects
            objects[key] = data
        elif method == "DELETE":
            objects.pop(key, None)
        else:
            raise AssertionError("Unexpected storage method")

    @contextmanager
    def stream_object(method, url, **kwargs):
        request = httpx.Request(method, url)
        prefix = "/storage/v1/object/authenticated/candidate-cvs/"
        assert request.url.path.startswith(prefix)
        assert kwargs["headers"]["Authorization"] == "Bearer synthetic-storage"
        data = objects.get(request.url.path.removeprefix(prefix))
        yield httpx.Response(
            404 if data is None else 200, request=request, stream=httpx.ByteStream(data or b""),
        )

    with (
        patch.dict(os.environ, {"SUPABASE_URL": "http://127.0.0.1:1", "SUPABASE_STORAGE_KEY": "synthetic-storage"}),
        patch("cv_uploads.storage_request", side_effect=write_object),
        patch("cv_uploads.httpx.stream", side_effect=stream_object),
    ):
        yield objects
