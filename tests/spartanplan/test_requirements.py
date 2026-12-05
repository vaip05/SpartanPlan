import unittest

from spartanplan.audit import audit_degree
from spartanplan.catalog import reset_overrides
from spartanplan.documents import load_sample_documents, read_documents


class RequirementMatchingTests(unittest.TestCase):
    def setUp(self):
        reset_overrides()
        self.facts = read_documents({"documents": load_sample_documents()})
        self.audit = audit_degree({"facts": self.facts})

    def test_completed_courses_satisfy_preparation_and_leave_upper_division(self):
        self.assertTrue(self.audit["ok"])
        satisfied = {row["course_id"] for row in self.audit["satisfied"]}
        remaining = [row["course_id"] for row in self.audit["remaining"]]

        self.assertTrue({"CS 46A", "CS 46B", "CS 47", "MATH 30", "MATH 31", "ENGL 1B"} <= satisfied)
        self.assertEqual(
            remaining,
            ["CS 100W", "CS 146", "CS 147", "CS 149", "CS 151", "CS 152", "CS 154", "CS 157A", "CS 160", "MATH 161A"],
        )
        self.assertNotIn("PHIL 186", satisfied)
        self.assertEqual(self.audit["in_progress"], [])

    def test_ambiguous_elective_is_flagged_and_not_scheduled(self):
        self.assertEqual(len(self.audit["ambiguous"]), 1)
        elective = self.audit["ambiguous"][0]
        self.assertIn("CS 166", elective["options"])
        self.assertLess(elective["confidence"], 0.5)
        self.assertNotIn("CS 166", [row["course_id"] for row in self.audit["remaining"]])
        self.assertNotIn("CS 185C", [row["course_id"] for row in self.audit["remaining"]])

    def test_other_major_is_not_guessed(self):
        facts = dict(self.facts)
        facts["major"] = "Biology, BS"
        audit = audit_degree({"facts": facts})

        self.assertFalse(audit["ok"])
        self.assertEqual(audit["remaining"], [])
        self.assertIn("Biology", audit["error"])

    def test_failing_grade_does_not_satisfy(self):
        facts = {
            "ok": True,
            "major": "Computer Science, BS",
            "student_name": "Maya Chen",
            "completed": [{"course_id": "CS 46A", "title": "Intro", "units": 3, "grade": "F", "source": "transcript"}],
            "transfer": [],
            "ap_credits": [],
            "in_progress": [],
            "remaining_stated": [],
            "ge_satisfied": [],
            "ge_remaining": [],
            "ge_in_progress": [],
            "unclear": [],
            "roadmap": [],
        }
        audit = audit_degree({"facts": facts})
        satisfied = {row["course_id"] for row in audit["satisfied"]}
        self.assertNotIn("CS 46A", satisfied)
        self.assertIn("CS 46A", [row["course_id"] for row in audit["remaining"]])
