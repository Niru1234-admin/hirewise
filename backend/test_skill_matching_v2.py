import unittest
from uuid import UUID

from pydantic import ValidationError

from cv_match_evidence import evidence_rows
from cv_match_scoring import score_cv_skills, supported_criteria
from cv_profiles import ExtractedCv, ExtractedItem
from skill_matching import canonical_skill_key, mentions_skill, recorded_skill_keys
from vacancy_criteria import DraftEdits, SavedSkill


def criteria(*names):
    return [SavedSkill(name=name, priority="must_have", source_excerpt="") for name in names]


def profile(*names):
    return [ExtractedItem(text=name, page=1) for name in names]


class SkillMatchingV2Tests(unittest.TestCase):
    def test_role_specific_labels_outside_old_catalog(self):
        for names in (
            ("Figma", "User research", "Wireframing"),
            ("Playwright", "Selenium", "Manual testing"),
            ("Machine Learning", "Power BI", "Data visualization"),
            ("Agile delivery", "Stakeholder management", "Risk management"),
            ("Photo editing", "Adobe Photoshop"),
        ):
            with self.subTest(names=names):
                score = score_cv_skills(profile(*names), supported_criteria(criteria(*names)))
                self.assertEqual(score["score"], 100)

    def test_aliases_match_once_preserving_approved_name_and_pages(self):
        approved = supported_criteria(criteria("JavaScript", "Kubernetes", "PostgreSQL"))
        result = score_cv_skills([
            ExtractedItem(text="JS, K8s", page=1),
            ExtractedItem(text="JavaScript; Postgres", page=2),
            ExtractedItem(text="JS", page=2),
        ], approved)
        self.assertEqual((result["score"], result["matched_weight"], result["total_weight"]), (100, 6, 6))
        self.assertEqual(result["evidence"][0]["criterion"], "JavaScript")
        self.assertEqual(result["evidence"][0]["pages"], [1, 2])
        self.assertEqual(result["evidence"][2]["pages"], [2])

    def test_alias_equivalence_is_bidirectional(self):
        for first, second in (
            ("JavaScript", "JS"), ("TypeScript", "TS"), ("Kubernetes", "K8s"),
            ("PostgreSQL", "Postgres"), ("Amazon Web Services", "AWS"),
            ("Power BI", "Microsoft Power BI"),
        ):
            self.assertEqual(canonical_skill_key(first), canonical_skill_key(second))
            for required, recorded in ((first, second), (second, first)):
                with self.subTest(required=required, recorded=recorded):
                    result = score_cv_skills(profile(recorded), supported_criteria(criteria(required)))
                    self.assertEqual(result["score"], 100)

    def test_related_skills_are_not_equivalent(self):
        for required, recorded in (
            ("Java", "JavaScript"), ("SQL", "PostgreSQL"),
            ("React", "React Native"), ("C", "C++"), ("C", "C#"), ("C++", "C#"),
            ("C++", "C++Builder"), ("AWS", "Azure"),
            ("Figma", "Adobe XD"), ("Python", "Python-like"),
        ):
            with self.subTest(required=required, recorded=recorded):
                result = score_cv_skills(profile(recorded), supported_criteria(criteria(required)))
                self.assertEqual(result["score"], 0)
                self.assertEqual(result["evidence"][0]["status"], "missing_evidence")

    def test_alias_duplicates_block_scoring_and_draft_edits(self):
        approved = criteria("Kubernetes", "K8s")
        self.assertIsNone(supported_criteria(approved))
        with self.assertRaises(ValidationError):
            DraftEdits(draft_id=UUID(int=1), expected_revision=1, criteria=[
                {"name": skill.name, "priority": skill.priority} for skill in approved
            ])

    def test_negative_and_ambiguous_lists_do_not_count(self):
        for text in ("No experience with SQL, Python", "Git, not Python", "Python, currently learning Docker",
                     "Python, ", "Never used SQL", "Learning to use Python", "Git, Python?"):
            with self.subTest(text=text):
                self.assertEqual(recorded_skill_keys(text), [])
        self.assertEqual(recorded_skill_keys(" Ｐｙｔｈｏｎ | PostgreSQL"), ["python", "postgresql"])

    def test_obvious_personal_attributes_cannot_be_criteria(self):
        for name in ("Age", "Gender", "Nationality", "University", "Candidate name",
                     "Male", "Photo", "Full name", "University of Example"):
            with self.subTest(name=name):
                self.assertIsNone(supported_criteria(criteria(name)))

    def test_context_is_not_scored_and_preserves_alias_reference(self):
        approved = supported_criteria(criteria("Kubernetes", "JavaScript"))
        cv = ExtractedCv(
            skills=profile("JS"),
            qualifications=profile("Kubernetes"),
            experience=profile("Worked on K8s deployment."),
        )
        result = score_cv_skills(cv.skills, approved)
        self.assertEqual(result["score"], 50)
        rows = evidence_rows(result, cv.model_dump(), {})
        self.assertEqual(rows[0]["status"], "missing_evidence")
        self.assertEqual(rows[0]["context_references"], [{"page": 1, "text": "Worked on K8s deployment."}])
        self.assertEqual(rows[1]["references"], [{"page": 1, "text": "JS"}])

    def test_context_boundaries_and_no_substring_credits(self):
        self.assertFalse(mentions_skill("PostgreSQL", canonical_skill_key("SQL")))
        self.assertFalse(mentions_skill("JavaScript", canonical_skill_key("Java")))
        self.assertFalse(mentions_skill("C++", canonical_skill_key("C")))
        self.assertTrue(mentions_skill("Implemented a project with C++.", canonical_skill_key("C++")))

    def test_context_cap_is_explicit(self):
        approved = supported_criteria(criteria("Figma"))
        cv = ExtractedCv(skills=[], qualifications=[], experience=[
            ExtractedItem(text=f"Figma project {i}", page=1) for i in range(7)
        ])
        result = score_cv_skills(cv.skills, approved)
        row = evidence_rows(result, cv.model_dump(), {})[0]
        self.assertEqual(len(row["context_references"]), 5)
        self.assertTrue(row["more_context_references"])
        self.assertEqual(row["matched_weight"], 0)


if __name__ == "__main__":
    unittest.main()
