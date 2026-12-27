import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from cv_match_scoring import SCORER_VERSION
from cv_profiles import ExtractedCv
from cv_uploads import MAX_BYTES, db_connection
from interview_test_support import ROOT, SchedulingFixture, isolated_database
from main import app
from screening_consent import AI_NOTICE_VERSION
from screening_test_support import (
    SYNTHETIC_CRITERIA, private_storage_stub, scanner_stub, seed_screening, synthetic_pdf,
)

from vacancy_criteria import criteria_key


@unittest.skipUnless(os.getenv("INTERVIEW_TEST_DATABASE_URL"), "Requires disposable PostgreSQL")
class SecureScreeningPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dsn = cls.enterClassContext(isolated_database(os.environ["INTERVIEW_TEST_DATABASE_URL"]))
        cls.enterClassContext(patch.dict(os.environ, {
            "DATABASE_URL": cls.dsn, "SUPABASE_URL": "http://127.0.0.1:1",
            "SUPABASE_PUBLISHABLE_KEY": "synthetic",
        }))

    def setUp(self):
        with db_connection() as connection:
            self.fixture = SchedulingFixture(connection)
            self.drafts = seed_screening(connection, self.fixture)
        self.enterContext(patch("account.httpx.get", side_effect=self.fixture.fake_auth))
        self.objects = self.enterContext(private_storage_stub())
        self.client = self.enterContext(TestClient(app))
        self.vacancy = self.fixture.vacancies["engineering"]
        self.public = f"/api/vacancies/{self.vacancy}"
        self.staff = f"/api/staff/recruiter/vacancies/{self.vacancy}"

    @staticmethod
    def auth(identity):
        return {"Authorization": f"Bearer {identity}"}

    def upload(self, identity, name="synthetic.pdf", data=None):
        return self.client.post(self.public + "/cv-uploads", headers=self.auth(identity), files={
            "cv": (name, synthetic_pdf() if data is None else data, "application/pdf"),
        })

    def apply(self, identity, upload_id, choice, **fields):
        payload = {
            "first_name": "Synthetic", "last_name": identity,
            "email": f"{identity}@example.com", "upload_id": upload_id,
            "ai_notice_version": AI_NOTICE_VERSION, **fields,
        }
        if choice is not None:
            payload["ai_consent"] = choice
        return self.client.post(self.public + "/applications", headers=self.auth(identity), json=payload)

    def submit(self, identity, choice):
        with scanner_stub():
            uploaded = self.upload(identity)
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        response = self.apply(identity, uploaded.json()["upload_id"], choice)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["application_id"]

    def approve(self, vacancy="engineering", revision=1):
        path = f"/api/staff/recruiter/vacancies/{self.fixture.vacancies[vacancy]}/criteria-approval"
        response = self.client.post(path, headers=self.auth("recruiter"),
            json={"draft_id": str(self.drafts[vacancy]), "expected_revision": revision})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["approval"]

    def test_scrum_258_submission_consent_and_direct_ai_routes(self):
        accepted = self.submit("screening-accept", "accepted")
        with scanner_stub():
            upload = self.upload("screening-decline").json()["upload_id"]
        self.assertEqual(self.apply("screening-decline", upload, None).status_code, 422)
        self.assertEqual(self.apply("screening-decline", upload, "accepted", ai_notice_version="obsolete").status_code, 422)
        declined = self.apply("screening-decline", upload, "declined").json()["application_id"]
        self.assertEqual(self.apply("screening-decline", upload, "accepted").status_code, 409)
        self.assertEqual(self.apply("screening-decline", upload, "declined").status_code, 200)

        legacy = self.fixture.applications["engineering", "candidate"]
        with db_connection() as connection:
            for application_id, choice in ((accepted, "accepted"), (declined, "declined"), (legacy, None)):
                row = connection.execute(
                    """select ai_consent, ai_notice_version, ai_consent_at
                       from hirewise.applications where id = %s""",
                    (application_id,),
                ).fetchone()
                self.assertEqual(row[:2], (choice, AI_NOTICE_VERSION if choice else None))
                self.assertEqual(row[2] is not None, bool(choice))
        headers = self.auth("recruiter")
        with (
            patch("cv_profiles.extract_cv", return_value=ExtractedCv(skills=[], qualifications=[], experience=[])) as model,
            scanner_stub(),
        ):
            for application_id in (declined, legacy):
                path = self.staff + f"/applicants/{application_id}/cv-profile"
                with (
                    patch("cv_profiles.read_candidate_cv_pdf") as read,
                    patch("cv_match_scores.score_cv_skills") as score,
                ):
                    self.assertEqual(self.client.get(path, headers=headers).status_code, 409)
                    for query in ("", "?retry_failed=true"):
                        self.assertEqual(self.client.post(path + query, headers=headers).status_code, 409)
                    self.assertEqual(self.client.patch(path, headers=headers, json={
                        "expected_revision": str(uuid4()), "skills_reviewed": True,
                        "profile": {"skills": [], "qualifications": [], "experience": []},
                    }).status_code, 409)
                    for request in (self.client.get, self.client.post):
                        self.assertEqual(request(path + "/match-score", headers=headers).json()["status"],
                            "manual_screening")
                    evidence_path = path + "/match-score/evidence"
                    self.assertEqual(self.client.get(evidence_path, headers=headers).json()["status"],
                        "manual_screening")
                    self.assertEqual(self.client.patch(evidence_path, headers=headers, json={
                        "cv_revision": str(uuid4()), "criteria_version_id": str(uuid4()),
                        "scorer_version": SCORER_VERSION, "criterion": "Python",
                        "expected_basis": None, "basis": "candidate_confirmation",
                    }).status_code, 409)
                    read.assert_not_called()
                    score.assert_not_called()
            model.assert_not_called()
            path = self.staff + f"/applicants/{accepted}/cv-profile"
            self.assertEqual(self.client.post(path, headers=self.auth("outside-recruiter")).status_code, 404)
            self.assertEqual(self.client.post(path, headers=self.auth("recruiter")).status_code, 200)
            model.assert_called_once()
        rows = self.client.get(self.staff + "/ranked-applicants", headers=self.auth("recruiter")).json()
        results = {row["application_id"]: row for row in rows}
        for application_id in (str(legacy), declined):
            row = results[application_id]
            self.assertEqual((row["match_status"], row["match_rank"], row["match_score"]),
                ("manual_screening", None, None))

    def test_scrum_259_manual_evidence_audit_and_stage_progression(self):
        application_id = self.submit("screening-decline", "declined")
        approval = self.approve()
        application_path = self.staff + f"/applicants/{application_id}"
        path = application_path + "/manual-screening"
        evidence = [
            {"criterion": skill["name"], "finding": "supported", "evidence": "Synthetic CV page 1"}
            for skill in SYNTHETIC_CRITERIA
        ]
        review = {"criteria_version_id": approval["id"], "expected_review_id": None,
                  "evidence": evidence, "notes": "Manual evidence reviewed."}
        self.assertEqual(self.client.post(path, headers=self.auth("outside-recruiter"), json=review).status_code, 404)
        self.assertEqual(self.client.post(path, headers=self.auth("screening-decline"), json=review).status_code, 403)
        self.assertEqual(self.client.post(path, headers=self.auth("recruiter"),
            json={**review, "criteria_version_id": str(uuid4())}).status_code, 409)
        self.assertEqual(self.client.post(path, headers=self.auth("recruiter"),
            json={**review, "evidence": evidence[:1]}).status_code, 422)
        result = self.client.post(path, headers=self.auth("recruiter"), json=review)
        self.assertEqual(result.status_code, 201, result.text)
        self.assertEqual(result.json()["reviews"][0]["evidence"], evidence)
        self.assertEqual(self.client.get(application_path, headers=self.auth("recruiter")).json()["status"],
            "submitted")
        self.assertEqual(self.client.post(path, headers=self.auth("recruiter"), json=review).status_code, 409)
        legacy_path = self.staff + f"/applicants/{self.fixture.applications['engineering', 'candidate']}/manual-screening"
        self.assertEqual(self.client.post(legacy_path, headers=self.auth("recruiter"), json=review).status_code, 201)
        for old, new in (("submitted", "screening"), ("screening", "shortlisted"), ("shortlisted", "rejected")):
            result = self.client.patch(application_path + "/stage", headers=self.auth("recruiter"),
                json={"expected_status": old, "status": new, "reason": f"Human decision for {new}"})
            self.assertEqual(result.status_code, 200, result.text)
        after = self.client.get(path, headers=self.auth("recruiter")).json()
        self.assertFalse(after["can_review"])
        self.assertEqual(after["reviews"][0]["notes"], review["notes"])
        with db_connection() as connection:
            reasons = connection.execute(
                "select reason from hirewise.application_stage_history where application_id = %s",
                (application_id,),
            ).fetchall()
            self.assertEqual({row[0] for row in reasons},
                {"Human decision for screening", "Human decision for shortlisted", "Human decision for rejected"})

    def test_scrum_259_can_create_and_approve_criteria_without_ai(self):
        with db_connection() as connection:
            connection.execute(
                "delete from hirewise.vacancy_criteria_drafts where id = %s",
                (self.drafts["engineering"],),
            )
        path = self.staff + "/criteria-draft/manual"
        payload = {"criteria": [
            {"name": "Python", "priority": "must_have", "weight_bps": 10000}
        ]}
        self.assertEqual(self.client.post(path, headers=self.auth("outside-recruiter"), json=payload).status_code, 404)
        with patch("vacancy_criteria.generate_criteria") as model:
            result = self.client.post(path, headers=self.auth("recruiter"), json=payload)
            self.assertEqual(result.status_code, 201, result.text)
            self.drafts["engineering"] = result.json()["draft"]["id"]
            self.assertEqual(self.approve()["criteria"][0]["weight_bps"], 10000)
            model.assert_not_called()
        self.assertEqual(self.client.post(path, headers=self.auth("recruiter"), json=payload).status_code, 409)

    def test_scrum_262_scanner_failure_and_unsafe_uploads_never_reach_storage(self):
        with patch("cv_file_security.pdf_worker") as parser:
            with patch.dict(os.environ, {"HIREWISE_CLAMD_SOCKET": "", "HIREWISE_CLAMD_PORT": ""}):
                self.assertEqual(self.upload("screening-accept").status_code, 503)
            for reply, status in ((b"stream: OK", 503), (b"stream: Fixture-Signature FOUND\0", 422)):
                with self.subTest(reply=reply), scanner_stub(reply):
                    self.assertEqual(self.upload("screening-accept").status_code, status)
            parser.assert_not_called()
        with scanner_stub():
            for name, data, expected in (
                ("document.txt", synthetic_pdf(), 415), ("active.pdf", synthetic_pdf(active=True), 422),
                ("corrupt.pdf", b"%PDF-1.7\n%%EOF\n", 422), ("large.pdf", b"x" * (MAX_BYTES + 1), 413),
            ):
                with self.subTest(name=name):
                    self.assertEqual(self.upload("screening-accept", name, data).status_code, expected)
        self.assertFalse(self.objects)

    def test_scrum_256_preview_ownership_and_only_replacement_is_attached(self):
        identity = "screening-decline"
        with scanner_stub():
            original = self.upload(identity, "original.pdf").json()["upload_id"]
            preview = self.public + f"/cv-uploads/{original}/preview/1"
            result = self.client.get(preview, headers=self.auth(identity))
            self.assertEqual(result.status_code, 200, result.text if result.status_code != 200 else "")
            self.assertEqual(result.headers["content-type"], "image/png")
            self.assertEqual(result.headers["cache-control"], "private, no-store")
            self.assertEqual(self.client.get(preview).status_code, 401)
            self.assertEqual(self.client.get(preview, headers=self.auth("screening-accept")).status_code, 404)
            self.assertEqual(self.apply("screening-accept", original, "accepted").status_code, 409)
            replacement_pdf = synthetic_pdf(2)
            replacement = self.upload(identity, "replacement.pdf", replacement_pdf).json()["upload_id"]
            result = self.apply(identity, replacement, "declined")
            self.assertEqual(result.status_code, 201, result.text)
            application_id = result.json()["application_id"]
            self.assertEqual(self.client.get(self.public + f"/cv-uploads/{replacement}/preview/1",
                headers=self.auth(identity)).status_code, 404)
            self.assertEqual(self.apply(identity, original, "declined").status_code, 409)
            response = self.client.get(self.staff + f"/applicants/{application_id}/cv",
                headers=self.auth("recruiter"))
            self.assertEqual(response.content, replacement_pdf)
        with db_connection() as connection:
            attached, prior_consumed, saved_key = connection.execute(
                """select application.upload_id, prior.consumed_at, final.storage_key
                   from hirewise.applications as application
                   join hirewise.cv_uploads as final on final.id = application.upload_id
                   join hirewise.cv_uploads as prior on prior.id = %s where application.id = %s""",
                (original, application_id),
            ).fetchone()
            self.assertEqual(str(attached), replacement)
            self.assertIsNone(prior_consumed)
        self.objects[saved_key] = synthetic_pdf(3)
        with scanner_stub():
            self.assertEqual(self.client.get(self.staff + f"/applicants/{application_id}/cv",
                headers=self.auth("recruiter")).status_code, 422)
        for sql, values in (
            ("update hirewise.applications set upload_id = %s where id = %s", (original, application_id)),
            ("update hirewise.applications set ai_consent = %s where id = %s", ("accepted", application_id)),
        ):
            with self.assertRaises(psycopg.errors.CheckViolation), db_connection() as connection:
                connection.execute(sql, values)

    def test_scrum_260_known_contributions_versions_and_vacancy_isolation(self):
        application_id = self.submit("screening-accept", "accepted")
        first = self.approve()
        other = self.approve("design")
        path = self.staff + f"/applicants/{application_id}/cv-profile"
        headers = self.auth("recruiter")
        verified = ExtractedCv(skills=[{"text": "Python", "page": 1}], qualifications=[], experience=[])
        verified._skills_verified = True
        with scanner_stub(), patch("cv_profiles.extract_cv", return_value=verified):
            self.assertEqual(self.client.post(path, headers=headers).status_code, 200)
        score_path = path + "/match-score"
        score = self.client.post(score_path, headers=headers).json()
        self.assertEqual((score["score"], score["matched_weight"], score["total_weight"]), (70.25, 7025, 10000))
        evidence = self.client.get(score_path + "/evidence", headers=headers).json()["evidence"]
        self.assertEqual([(item["criterion"], item["matched_weight"], item["weight"]) for item in evidence],
            [("Python", 7025, 7025), ("SQL", 0, 2975)])
        other_applicant = self.fixture.applications["engineering", "candidate"]
        interview_path = self.staff + f"/applicants/{other_applicant}/interviews"
        booking = self.client.post(interview_path, headers=headers,
            json={**self.fixture.booking(), "plan_version": 1, "round_number": 1})
        self.assertIn(booking.status_code, (200, 201), booking.text)
        schedule = self.client.get(interview_path, headers=headers).json()
        skills = [{key: item[key] for key in ("name", "priority")} for item in SYNTHETIC_CRITERIA]
        for weights in ((5000, 4999), (-1, 10001), (6000.5, 3999.5), (True, 9999), ("NaN", 10000), (None, 10000)):
            criteria = [{**skill, "weight_bps": weight} for skill, weight in zip(skills, weights, strict=True)]
            result = self.client.patch(self.staff + "/criteria-draft", headers=headers,
                json={"draft_id": str(self.drafts["engineering"]), "expected_revision": 1, "criteria": criteria})
            self.assertEqual(result.status_code, 422, result.text)
        criteria = [{**skill, "weight_bps": weight} for skill, weight in zip(skills, (2500, 7500), strict=True)]
        edit = self.client.patch(self.staff + "/criteria-draft", headers=headers,
            json={"draft_id": str(self.drafts["engineering"]), "expected_revision": 1, "criteria": criteria})
        self.assertEqual(edit.status_code, 200, edit.text)
        self.assertEqual(self.client.post(score_path, headers=headers).json(),
            {"status": "outdated", "can_calculate": False})
        second = self.approve(revision=2)
        self.assertNotEqual(first["id"], second["id"])
        previous = self.client.get(score_path, headers=headers).json()
        self.assertEqual((previous["status"], previous["can_calculate"]), ("outdated", True))
        self.assertEqual(self.client.post(score_path, headers=headers).json()["score"], 25)
        self.assertEqual(self.approve("design"), other)
        self.assertEqual(self.client.get(interview_path, headers=headers).json(), schedule)
        with db_connection() as connection:
            stages = connection.execute(
                "select status from hirewise.applications where id in (%s, %s) order by status",
                (application_id, other_applicant),
            ).fetchall()
            self.assertEqual(stages, [("shortlisted",), ("submitted",)])
            history = connection.execute(
                "select revision, criteria from hirewise.vacancy_criteria_edit_history where draft_id = %s",
                (self.drafts["engineering"],),
            ).fetchone()
            self.assertEqual((history[0], history[1][0]["weight_bps"]), (2, 2500))

    def test_screening_tables_and_weights_enforce_database_integrity(self):
        with self.assertRaises(psycopg.errors.CheckViolation), db_connection() as connection:
            connection.execute(
                "update hirewise.vacancy_criteria_drafts set criteria = %s where id = %s",
                (Jsonb([SYNTHETIC_CRITERIA[0]]), self.drafts["engineering"]),
            )
        for role in ("anon", "authenticated"):
            for table in ("applications", "cv_uploads", "application_manual_screening_reviews",
                          "vacancy_criteria_edit_history"):
                with self.assertRaises(psycopg.errors.InsufficientPrivilege), db_connection() as connection:
                    connection.execute(sql.SQL("set local role {}").format(sql.Identifier(role)))
                    connection.execute(sql.SQL("select 1 from hirewise.{} limit 1").format(sql.Identifier(table)))


@unittest.skipUnless(os.getenv("INTERVIEW_TEST_DATABASE_URL"), "Requires disposable PostgreSQL")
class ScreeningMigrationUpgradeTests(unittest.TestCase):
    def test_populated_upgrade_preserves_guest_accounts_criteria_and_interview_history(self):
        dsn = self.enterContext(isolated_database(os.environ["INTERVIEW_TEST_DATABASE_URL"], through=22))
        self.enterContext(patch.dict(os.environ, {
            "DATABASE_URL": dsn, "SUPABASE_URL": "http://127.0.0.1:1", "SUPABASE_PUBLISHABLE_KEY": "synthetic",
        }))
        objects = self.enterContext(private_storage_stub())
        client = self.enterContext(TestClient(app))
        guest_id, guest_upload = uuid4(), uuid4()
        guest_key = f"legacy/{guest_upload}.pdf"
        objects[guest_key] = synthetic_pdf()
        with db_connection() as connection:
            fixture = SchedulingFixture(connection)
            vacancy = fixture.vacancies["engineering"]
            linked = fixture.applications["engineering", "candidate"]
            recruiter = fixture.users["recruiter"]
            connection.execute("update hirewise.vacancies set status = 'published' where id = %s", (vacancy,))
            linked_upload, = connection.execute(
                "update hirewise.applications set email = 'candidate@example.com' where id = %s returning upload_id",
                (linked,),
            ).fetchone()
            connection.execute("update hirewise.cv_uploads set consumed_at = now() where id = %s", (linked_upload,))
            connection.execute(
                """
                insert into hirewise.cv_uploads
                    (id, vacancy_id, guest_session_hash, storage_key, original_filename, size_bytes, consumed_at)
                values (%s, %s, 'synthetic-guest-owner', %s, 'legacy.pdf', %s, now())
                """,
                (guest_upload, vacancy, guest_key, len(objects[guest_key])),
            )
            connection.execute(
                """
                insert into hirewise.applications (id, vacancy_id, upload_id, first_name, last_name, email)
                values (%s, %s, %s, 'Legacy', 'Guest', 'guest@example.com')
                """,
                (guest_id, vacancy, guest_upload),
            )
            criteria = Jsonb([
                {"name": "Python", "priority": "must_have", "source_excerpt": ""},
                {"name": "SQL", "priority": "nice_to_have", "source_excerpt": ""},
            ])
            draft_id, = connection.execute(
                """
                insert into hirewise.vacancy_criteria_drafts
                    (vacancy_id, description_sha256, criteria, created_by, edited_criteria, edited_by, edited_at, revision)
                values (%s, %s, %s, %s, %s, %s, now(), 2) returning id
                """,
                (*criteria_key(vacancy, "Synthetic fixture"), criteria, recruiter, criteria, recruiter),
            ).fetchone()
            for version in (1, 2):
                approval_id, = connection.execute(
                    """
                    insert into hirewise.vacancy_criteria_versions
                        (vacancy_id, version, draft_id, draft_revision, criteria, approved_by)
                    values (%s, %s, %s, %s, %s, %s) returning id
                    """,
                    (vacancy, version, draft_id, version, criteria, recruiter),
                ).fetchone()
            revision, = connection.execute(
                """
                insert into hirewise.application_cv_profiles (application_id, upload_id, status, profile, skills_verified)
                values (%s, %s, 'parsed', %s, true) returning revision
                """,
                (guest_id, guest_upload, Jsonb({
                    "skills": [{"text": "Python", "page": 1}], "qualifications": [], "experience": [],
                })),
            ).fetchone()
            match_key = (guest_id, revision, approval_id, SCORER_VERSION)
            connection.execute(
                """
                insert into hirewise.application_cv_matches
                    (application_id, cv_revision, criteria_version_id, scorer_version, result)
                values (%s, %s, %s, %s, %s)
                """,
                (*match_key, Jsonb({"score": 67, "matched_weight": 2, "total_weight": 3})),
            )
            connection.execute(
                """
                insert into hirewise.application_cv_skill_gap_reviews
                    (application_id, cv_revision, criteria_version_id, scorer_version, criterion, basis, confirmed_by)
                values (%s, %s, %s, %s, 'SQL', 'candidate_confirmation', %s)
                """,
                (*match_key, recruiter),
            )
            connection.execute(
                """
                insert into hirewise.application_stage_history (application_id, changed_by, previous_status, new_status, reason)
                values (%s, %s, 'screening', 'shortlisted', 'Historical human decision')
                """,
                (linked, recruiter),
            )
        self.enterContext(patch("account.httpx.get", side_effect=fixture.fake_auth))
        staff = {"Authorization": "Bearer recruiter"}
        interview = fixture.recruiter_path()
        booking = client.post(interview, headers=staff, json={**fixture.booking(), "plan_version": 1, "round_number": 1})
        self.assertEqual(booking.status_code, 201, booking.text)
        invitation = client.post(f"{interview}/{booking.json()['id']}/invite", headers=staff,
            json={"expected_version": 1})
        self.assertEqual(invitation.status_code, 200, invitation.text)
        schedule = client.get(interview, headers=staff).json()

        historical_tables = {
            "applications": ["ai_consent", "ai_consent_at", "ai_notice_version"],
            "cv_uploads": ["verified_sha256", "verified_page_count"],
            **dict.fromkeys((
                "application_stage_history", "application_cv_profiles", "application_cv_matches",
                "application_cv_skill_gap_reviews", "vacancy_criteria_drafts", "vacancy_criteria_versions",
                "vacancy_interview_plan_versions", "vacancy_interview_rounds", "interviews",
                "interview_audit", "interview_notification_outbox",
            ), []),
        }
        with psycopg.connect(dsn, autocommit=True) as connection:
            def historical_rows():
                return {
                    table: connection.execute(
                        sql.SQL("select to_jsonb(entry) - %s::text[] from hirewise.{} as entry order by 1")
                            .format(sql.Identifier(table)),
                        (columns,),
                    ).fetchall()
                    for table, columns in historical_tables.items()
                }

            before = historical_rows()
            self.assertTrue(all(before.values()))
            for pattern in ("023_*.sql", "024_*.sql"):
                migration, = (ROOT / "supabase" / "migrations").glob(pattern)
                connection.execute(migration.read_text(encoding="utf-8"))
            self.assertEqual(historical_rows(), before)
            self.assertEqual(connection.execute(
                "select distinct ai_consent, ai_consent_at, ai_notice_version from hirewise.applications",
            ).fetchall(), [(None, None, None)])
            self.assertEqual(connection.execute(
                "select distinct verified_sha256, verified_page_count from hirewise.cv_uploads",
            ).fetchall(), [(None, None)])

        replay = client.post(f"/api/vacancies/{vacancy}/applications",
            headers={"Authorization": "Bearer candidate"}, json={
                "first_name": "Candidate", "last_name": "Example", "email": "candidate@example.com",
                "upload_id": str(linked_upload), "ai_consent": "accepted", "ai_notice_version": AI_NOTICE_VERSION,
            })
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["application_id"], str(linked))
        self.assertEqual(client.get(interview, headers=staff).json(), schedule)

        root = f"/api/staff/recruiter/vacancies/{vacancy}/applicants"
        legacy = f"{root}/{guest_id}"
        self.assertIsNone(client.get(f"{root}/{linked}", headers=staff).json()["ai_consent"])
        self.assertEqual(client.get(legacy + "/cv-profile", headers=staff).status_code, 409)
        self.assertEqual(client.get(legacy + "/cv-profile/match-score", headers=staff).json()["status"], "manual_screening")
        self.assertTrue(client.get(legacy + "/manual-screening", headers=staff).json()["can_review"])
        with scanner_stub():
            doc = client.get(legacy + "/cv", headers=staff)
        self.assertEqual(doc.status_code, 200)
        self.assertEqual(doc.content, objects[guest_key])
