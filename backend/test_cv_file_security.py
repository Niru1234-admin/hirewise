import os
from pathlib import Path
import shutil
import time
import unittest
from unittest.mock import patch

from cv_documents import MAX_PAGES
from cv_file_security import CvVerificationUnavailable, UnsafeCv, pdf_worker, scan_cv, verify_pdf
from cv_profiles import isolated_cv_pages
from screening_test_support import scanner_stub, synthetic_pdf


class SecureCvFileTests(unittest.TestCase):
    def test_scrum_262_scanner_protocol_accepts_only_explicit_clean_verdict(self):
        for verdict, error in (
            (b"stream: Fixture-Signature FOUND\0", UnsafeCv),
            (b"INSTREAM size limit exceeded. ERROR\0", CvVerificationUnavailable),
            (b"stream: OK", CvVerificationUnavailable),
        ):
            with self.subTest(verdict=verdict), scanner_stub(verdict), self.assertRaises(error):
                scan_cv(synthetic_pdf())
        with scanner_stub():
            scan_cv(synthetic_pdf())

    def test_scrum_262_rejects_additional_reply_data_after_clean_record(self):
        with (
            patch.dict(os.environ, {"HIREWISE_CLAMD_PORT": "3310", "HIREWISE_CLAMD_SOCKET": ""}),
            patch("cv_file_security.socket.socket") as socket,
            patch("cv_file_security.pdf_worker") as parser,
        ):
            connection = socket.return_value.__enter__.return_value
            connection.recv.side_effect = [b"stream: OK\0", b"unexpected extra data\0", b""]
            with self.assertRaises(CvVerificationUnavailable):
                verify_pdf(synthetic_pdf())
        parser.assert_not_called()

    def test_scrum_262_unconfigured_scanner_stops_before_parser(self):
        with (
            patch.dict(os.environ, {"HIREWISE_CLAMD_PORT": "", "HIREWISE_CLAMD_SOCKET": ""}),
            patch("cv_file_security.pdf_worker") as parser,
            self.assertRaises(CvVerificationUnavailable),
        ):
            verify_pdf(synthetic_pdf())
        parser.assert_not_called()

    def test_scrum_262_worker_rejects_active_malformed_and_page_limit(self):
        for data in (
            synthetic_pdf(active=True), synthetic_pdf(MAX_PAGES + 1),
            b"%PDF-1.7\ninvalid\n%%EOF\n", synthetic_pdf() + b"x",
        ):
            with self.subTest(length=len(data)), scanner_stub(), self.assertRaises(UnsafeCv):
                verify_pdf(data)

    def test_scrum_262_worker_validates_a_real_scan_and_keeps_pillow_free_ocr(self):
        if not (os.getenv("TESSERACT_CMD") or shutil.which("tesseract")):
            self.skipTest("Tesseract is required for the isolated OCR regression")
        pdf = Path(__file__).with_name("test_fixtures").joinpath("synthetic_scanned_cv.pdf").read_bytes()
        with scanner_stub():
            self.assertEqual(verify_pdf(pdf), 1)
            self.assertTrue(pdf_worker(pdf, "preview").startswith(b"\x89PNG\r\n\x1a\n"))
            pages = isolated_cv_pages(pdf, deadline=time.monotonic() + 65)
        self.assertIn("Python", pages[0])

    def test_scrum_262_real_clamav_accepts_clean_and_rejects_eicar(self):
        port = os.getenv("HIREWISE_TEST_CLAMD_PORT")
        if not port:
            self.skipTest("Set HIREWISE_TEST_CLAMD_PORT to a fresh local ClamAV daemon")
        # Standard harmless antivirus test signature, streamed from memory.
        sample = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}" + b"$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
        with patch.dict(os.environ, {"HIREWISE_CLAMD_PORT": port, "HIREWISE_CLAMD_SOCKET": ""}):
            self.assertEqual(verify_pdf(synthetic_pdf()), 1)
            with self.assertRaises(UnsafeCv):
                scan_cv(sample)
