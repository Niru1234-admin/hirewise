"""Fail-closed local malware scanning and isolated PDF validation."""
import logging
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
from threading import BoundedSemaphore
import time

from cv_documents import MAX_PDF_BYTES

logger = logging.getLogger(__name__)
PDF_WORKER = Path(__file__).with_name("cv_pdf_worker.py")
_slots = BoundedSemaphore(2)


class UnsafeCv(ValueError):
    pass


class CvVerificationUnavailable(RuntimeError):
    pass


def scan_cv(data: bytes) -> None:
    """Stream only to clamd on loopback or a local Unix domain socket."""
    socket_path = os.getenv("HIREWISE_CLAMD_SOCKET")
    port = os.getenv("HIREWISE_CLAMD_PORT")
    deadline = time.monotonic() + 10
    try:
        if bool(socket_path) == bool(port):
            raise ValueError("Set exactly one local scanner endpoint.")
        family = socket.AF_UNIX if socket_path else socket.AF_INET
        address = socket_path if socket_path else ("127.0.0.1", int(port))
        with socket.socket(family, socket.SOCK_STREAM) as scanner:
            def set_deadline():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError()
                scanner.settimeout(remaining)

            set_deadline()
            scanner.connect(address)
            scanner.sendall(b"zINSTREAM\0")
            for offset in range(0, len(data), 65536):
                set_deadline()
                chunk = data[offset:offset + 65536]
                scanner.sendall(struct.pack("!I", len(chunk)) + chunk)
            set_deadline()
            scanner.sendall(b"\0" * 4)
            result = bytearray()
            # A non-session scan returns one record and closes the connection.
            # Check the entire response, including any later or oversized data.
            while len(result) <= 1024:
                set_deadline()
                chunk = scanner.recv(1025 - len(result))
                if not chunk:
                    break
                result.extend(chunk)
            if len(result) > 1024:
                raise ValueError("Scanner reply exceeded its size limit.")
    except (OSError, ValueError, OverflowError, AttributeError) as error:
        logger.warning("Local CV scanner unavailable (%s)", type(error).__name__)
        raise CvVerificationUnavailable() from error

    if result == b"stream: OK\0":
        return
    if re.fullmatch(rb"stream: [^\x00\r\n]+ FOUND\0", result):
        logger.info("Local CV scanner rejected a document")
        raise UnsafeCv()
    logger.warning("Local CV scanner returned an unverifiable result")
    raise CvVerificationUnavailable()


def check_pdf_envelope(data: bytes) -> None:
    if (
        not 0 < len(data) <= MAX_PDF_BYTES
        or not re.match(rb"%PDF-(?:1\.[0-7]|2\.0)[\r\n]", data)
        or not data.rstrip(b" \t\r\n").endswith(b"%%EOF")
    ):
        raise UnsafeCv()


def pdf_worker(data: bytes, operation: str, page: int = 1) -> bytes:
    if not _slots.acquire(blocking=False):
        raise CvVerificationUnavailable()
    try:
        env = {
            key: value for key, value in os.environ.items()
            if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP",
                               "TMPDIR", "TESSERACT_CMD", "TESSDATA_PREFIX"}
        }
        try:
            result = subprocess.run(
                [sys.executable, "-E", "-s", str(PDF_WORKER), operation, str(page)],
                input=data,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=65 if operation == "text" else 12,
                env=env,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise UnsafeCv() from error
        except OSError as error:
            raise CvVerificationUnavailable() from error
        if result.returncode == 2:
            raise UnsafeCv()
        if result.returncode != 0:
            raise CvVerificationUnavailable()
        return result.stdout
    finally:
        _slots.release()


def verify_pdf(data: bytes) -> int:
    check_pdf_envelope(data)
    scan_cv(data)
    return int(pdf_worker(data, "inspect"))
