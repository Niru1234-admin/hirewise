"""Bounded, local document extraction for HireWise CV processing v2."""

import math
import os
import re
import shutil
import struct
import subprocess
import time
import zlib
from io import BytesIO
from threading import Lock
from typing import Literal

from pypdf import PdfReader

MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_PAGE_STREAM_BYTES = 2 * 1024 * 1024
MAX_PAGES = 20
MAX_TEXT_CHARS = 100_000
MAX_OCR_PIXELS = 9_000_000
MAX_OCR_DIMENSION = 4_200
OCR_TIMEOUT_SECONDS = 45
SPARSE_TEXT_CHARS = 80

INSTRUCTION_LIKE_TEXT = re.compile(
    r"\b(?:ignore|disregard|override)\b.{0,70}\b(?:instructions?|prompts?)\b"
    r"|\b(?:rank|score)\s+(?:me|this (?:candidate|applicant|cv|resume))\b",
    re.IGNORECASE,
)
ReviewReason = Literal[
    "unreadable_pdf", "no_text", "limits_exceeded", "instruction_like_text",
    "unverified_details", "no_details",
]


class CvNeedsReview(Exception):
    def __init__(self, reason: ReviewReason):
        super().__init__(reason)
        self.reason = reason


class CvProcessingUnavailable(ValueError):
    """Temporary processing failure; never persist it as a completed CV profile."""


# PDFium is not safe to call concurrently from multiple threads.
_render_lock = Lock()


def normalize_text(text: str) -> str:
    return " ".join(text.split())


def clean_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\x00", "")
    # Keep line breaks and column separation, but remove huge layout padding.
    text = re.sub(r"[ \t]{2,}", "  ", text)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def _alnum_count(text: str) -> int:
    return sum(char.isalnum() for char in text)


def _open_pdf(pdf: bytes) -> PdfReader:
    if len(pdf) > MAX_PDF_BYTES:
        raise CvNeedsReview("limits_exceeded")
    try:
        reader = PdfReader(BytesIO(pdf))
        if reader.is_encrypted or not reader.pages:
            raise CvNeedsReview("unreadable_pdf")
        if len(reader.pages) > MAX_PAGES:
            raise CvNeedsReview("limits_exceeded")
        return reader
    except CvNeedsReview:
        raise
    except Exception as error:
        raise CvNeedsReview("unreadable_pdf") from error


def read_cv_page_count(pdf: bytes) -> int:
    """Correction only needs the original page count, not a second OCR run."""
    return len(_open_pdf(pdf).pages)


def _encode_rgb_png(width: int, height: int, pixels: memoryview) -> bytes:
    """Encode packed, top-down RGB rows as a lossless PNG for Tesseract."""
    row_size = width * 3
    compressor = zlib.compressobj(level=1)
    compressed = bytearray()
    for offset in range(0, height * row_size, row_size):
        compressed.extend(compressor.compress(b"\x00"))  # PNG filter 0
        compressed.extend(compressor.compress(pixels[offset:offset + row_size]))
    compressed.extend(compressor.flush())

    png = BytesIO()
    png.write(b"\x89PNG\r\n\x1a\n")
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    for kind, data in ((b"IHDR", header), (b"IDAT", compressed), (b"IEND", b"")):
        png.write(struct.pack(">I", len(data)))
        png.write(kind)
        png.write(data)
        png.write(struct.pack(">I", zlib.crc32(data, zlib.crc32(kind))))
    return png.getvalue()


def _render_pdf_page(pdf: bytes, page_number: int) -> bytes:
    try:
        import pypdfium2 as pdfium
    except ImportError as error:
        raise CvProcessingUnavailable("PDF rendering dependency unavailable.") from error

    try:
        with _render_lock:
            document = pdfium.PdfDocument(pdf)
            try:
                page = document[page_number - 1]
                try:
                    width, height = page.get_size()
                    if not all(math.isfinite(n) and n > 0 for n in (width, height)):
                        raise CvNeedsReview("unreadable_pdf")
                    # Keep the raster bounded, including unusually large page sizes.
                    scale = min(
                        250 / 72,
                        math.sqrt(MAX_OCR_PIXELS / (width * height)) * 0.98,
                        MAX_OCR_DIMENSION / max(width, height) * 0.98,
                    )
                    bitmap = page.render(
                        scale=scale,
                        force_bitmap_format=pdfium.raw.FPDFBitmap_BGR,
                        rev_byteorder=True,
                    )
                    try:
                        if (
                            bitmap.width * bitmap.height > MAX_OCR_PIXELS
                            or max(bitmap.width, bitmap.height) > MAX_OCR_DIMENSION
                        ):
                            raise CvNeedsReview("limits_exceeded")
                        # PDFium's native bitmap packs the RGB rows.
                        pixels = memoryview(bitmap.buffer).cast("B")
                        return _encode_rgb_png(bitmap.width, bitmap.height, pixels)
                    finally:
                        bitmap.close()
                finally:
                    page.close()
            finally:
                document.close()
    except (CvNeedsReview, CvProcessingUnavailable):
        raise
    except Exception as error:
        raise CvProcessingUnavailable("PDF page rendering failed.") from error


def ocr_pdf_page(pdf: bytes, page_number: int, deadline: float | None = None) -> str:
    """OCR via an installed Tesseract executable; no hosted service or disk image."""
    executable = os.environ.get("TESSERACT_CMD") or shutil.which("tesseract")
    if not executable:
        raise CvProcessingUnavailable("Local OCR executable unavailable.")

    image = _render_pdf_page(pdf, page_number)
    timeout = float(OCR_TIMEOUT_SECONDS)
    if deadline is not None:
        timeout = min(timeout, deadline - time.monotonic())
        if timeout <= 0:
            raise CvProcessingUnavailable("CV processing budget exceeded.")
    # Do not propagate the database/storage credentials to the OCR child process.
    environment = {
        key: value for key, value in os.environ.items()
        if key.upper() in {
            "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR",
            "TESSDATA_PREFIX", "LANG", "LC_ALL",
        }
    }
    environment["OMP_THREAD_LIMIT"] = "1"
    try:
        result = subprocess.run(
            [executable, "stdin", "stdout", "-l", "eng", "--psm", "3", "quiet"],
            input=image,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=True,
            env=environment,
        )
        return clean_text(result.stdout.decode("utf-8", errors="replace"))
    except (OSError, subprocess.SubprocessError) as error:
        # Never expose raw OCR stderr, which could include document information.
        raise CvProcessingUnavailable("Local OCR failed or timed out.") from error


def read_cv_pages(pdf: bytes, *, deadline: float | None = None) -> list[str]:
    """Preserve 1-based PDF page provenance; refuse incomplete extraction."""
    reader = _open_pdf(pdf)
    pages: list[str] = []
    total_chars = 0
    try:
        for number, page in enumerate(reader.pages, start=1):
            if deadline is not None and time.monotonic() >= deadline:
                raise CvProcessingUnavailable("CV processing budget exceeded.")
            contents = page.get_contents()
            if contents is not None and len(contents.get_data()) > MAX_PAGE_STREAM_BYTES:
                raise CvNeedsReview("limits_exceeded")
            native = clean_text(page.extract_text() or "")
            if INSTRUCTION_LIKE_TEXT.search(normalize_text(native)):
                raise CvNeedsReview("instruction_like_text")
            if _alnum_count(native):
                # Layout mode can preserve columns. Fall back if it drops text,
                # e.g. rotated text or difficult font encodings.
                try:
                    layout = clean_text(page.extract_text(
                        extraction_mode="layout", layout_mode_space_vertically=False
                    ) or "")
                    if _alnum_count(layout) >= _alnum_count(native) * 0.98:
                        native = layout
                except Exception:
                    pass
            # Blank pages with no content are harmless. Sparse pages with images,
            # or textless non-blank pages, require OCR before trusting the profile.
            text_chars = _alnum_count(native)
            requires_ocr = (
                (text_chars == 0 and (contents is not None or len(page.images) > 0))
                or (0 < text_chars < SPARSE_TEXT_CHARS and len(page.images) > 0)
            )
            if requires_ocr:
                # A non-empty native layer may be only a scanned page's header.
                # Prefer a complete rendered-page OCR result rather than joining
                # unrelated text and duplicating it.
                native = ocr_pdf_page(pdf, number, deadline)
                if not _alnum_count(native):
                    raise CvNeedsReview("no_text")
            total_chars += len(native)
            if total_chars > MAX_TEXT_CHARS:
                raise CvNeedsReview("limits_exceeded")
            pages.append(native)
    except (CvNeedsReview, CvProcessingUnavailable):
        raise
    except Exception as error:
        raise CvNeedsReview("unreadable_pdf") from error

    if not any(_alnum_count(page) for page in pages):
        raise CvNeedsReview("no_text")
    if INSTRUCTION_LIKE_TEXT.search(normalize_text(" ".join(pages))):
        raise CvNeedsReview("instruction_like_text")
    return pages
