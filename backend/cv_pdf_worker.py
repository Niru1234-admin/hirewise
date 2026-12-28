"""CV parser subprocess. Raw parser diagnostics stay inside the worker."""
from io import BytesIO
import json
import math
import os
import sys
import time

from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, StreamObject

from cv_documents import (
    CvNeedsReview, CvProcessingUnavailable, MAX_PAGES, MAX_PDF_BYTES,
    _render_pdf_page, read_cv_pages,
)

# Reject document actions, external streams, forms, embedded files and rich media.
ACTIVE_KEYS = frozenset({
    "/A", "/AA", "/OpenAction", "/JavaScript", "/JS", "/Launch", "/RichMedia",
    "/AcroForm", "/XFA", "/EmbeddedFiles", "/EF", "/AF", "/Collection",
    "/SubmitForm", "/GoToR", "/GoToE", "/Movie", "/Sound", "/Rendition", "/3D",
})
ACTIVE_TYPES = frozenset({
    "/Action", "/Filespec", "/EmbeddedFile", "/RichMedia", "/Screen", "/FileAttachment",
    "/Widget", "/Movie", "/Sound", "/3D",
})
MAX_OBJECTS = 30_000
MAX_STREAM_DATA = 32 * 1024 * 1024


def _limit_process() -> None:
    if os.name != "nt":
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
        resource.setrlimit(resource.RLIMIT_CPU, (10, 12))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def inspect_pdf(data: bytes) -> int:
    reader = PdfReader(BytesIO(data), strict=True)
    if reader.is_encrypted:
        raise ValueError("Encrypted PDF")
    objects = [
        IndirectObject(number, generation, reader)
        for generation, offsets in reader.xref.items() if generation != 65535
        for number in offsets if number
    ]
    objects.extend(IndirectObject(number, 0, reader) for number in reader.xref_objStm)
    stack = [reader.trailer, *objects]
    seen_containers = {}
    seen_references = set()
    size = 0
    while stack:
        if len(seen_containers) + len(seen_references) + len(stack) > MAX_OBJECTS:
            raise ValueError("PDF object budget exceeded")
        item = stack.pop()
        if isinstance(item, IndirectObject):
            key = (item.idnum, item.generation)
            if key not in seen_references:
                seen_references.add(key)
                stack.append(item.get_object())
        elif isinstance(item, (DictionaryObject, ArrayObject)) and id(item) not in seen_containers:
            # Retain each container so Python cannot reuse its identity during traversal.
            seen_containers[id(item)] = item
            if isinstance(item, DictionaryObject):
                if ACTIVE_KEYS.intersection(item) or any(
                    str(item.get(field)) in ACTIVE_TYPES for field in ("/Type", "/Subtype")
                ):
                    raise ValueError("Active PDF content")
                if isinstance(item, StreamObject):
                    if "/F" in item or "/FFilter" in item:
                        raise ValueError("External PDF stream")
                    size += len(item.get_data())
                    if size > MAX_STREAM_DATA:
                        raise ValueError("PDF stream budget exceeded")
                stack.extend(item.values())
            else:
                stack.extend(item)
    page_count = len(reader.pages)
    if not 1 <= page_count <= MAX_PAGES:
        raise ValueError("PDF page budget exceeded")
    for page in reader.pages:
        box = page.mediabox
        if not all(math.isfinite(float(v)) and 0 < float(v) <= 14400 for v in (box.width, box.height)):
            raise ValueError("PDF page dimensions exceeded")
    return page_count


def main() -> int:
    _limit_process()
    operation, page = sys.argv[1:]
    data = sys.stdin.buffer.read(MAX_PDF_BYTES + 1)
    if not 0 < len(data) <= MAX_PDF_BYTES:
        return 2
    try:
        if operation == "inspect":
            output = str(inspect_pdf(data)).encode("ascii")
        elif operation == "preview":
            output = _render_pdf_page(data, int(page))
        elif operation == "text":
            try:
                output = json.dumps({"pages": read_cv_pages(data, deadline=time.monotonic() + 60)}).encode()
            except CvNeedsReview as error:
                output = json.dumps({"review_reason": error.reason}).encode()
        else:
            return 3
    except (CvProcessingUnavailable, ImportError):
        return 3
    except Exception:
        return 2
    sys.stdout.buffer.write(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
