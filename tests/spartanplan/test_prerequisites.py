import unittest

from spartanplan.audit import audit_degree
from spartanplan.catalog import reset_overrides, search_courses
from spartanplan.documents import load_sample_documents, read_documents
from spartanplan.eligibility import check_prerequisites


class PrerequisiteTests(unittest.TestCase):
    def setUp(self):
        reset_overrides()
        facts = read_documents({"documents": load_sample_documents()})
        audit = audit_degree({"facts": facts})
        courses = search_courses([row["course_id"] for row in audit["remaining"]], "Spring 2027")
        self.result = check_prerequisites(
            {
                "courses": courses,
                "completed": facts["completed"] + facts["transfer"] + facts["ap_credits"],
                "in_progress": facts["in_progress"],
            }
        )

    def test_missing_prerequisites_are_named_and_eligible_courses_pass(self):
        eligible = {row["course_id"] for row in self.result["eligible"]}
        reasons = {row["course_id"]: row["reason"] for row in self.result["rejected"]}

        self.assertEqual(eligible, {"CS 100W", "CS 146", "CS 147", "CS 151", "MATH 161A"})
        self.assertEqual(
            reasons["CS 157A"],
            "PrerequisiteCheckerAgent rejected CS 157A because CS 146 was not found.",
        )
        self.assertEqual(
            reasons["CS 149"],
            "PrerequisiteCheckerAgent rejected CS 149 because CS 146 and CS 147 were not found.",
        )
        self.assertIn("CS 151", reasons["CS 152"])
        self.assertGreaterEqual(reasons["CS 146"] if False else self.result["eligible"][0]["confidence"], 0.9)
        self.assertTrue(all(row["confidence"] >= 0.9 for row in self.result["rejected"]))

    def test_in_progress_course_does_not_satisfy_a_prerequisite(self):
        result = check_prerequisites(
            {
                "courses": search_courses(["CS 152"], "Spring 2027"),
                "completed": [{"course_id": "CS 46B", "grade": "A", "source": "transcript"}],
                "in_progress": [{"course_id": "CS 151", "grade": "IP", "source": "transcript"}],
            }
        )
        self.assertEqual(result["eligible"], [])
        self.assertIn("CS 151", result["rejected"][0]["reason"])
