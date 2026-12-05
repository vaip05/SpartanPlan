import base64
import unittest
from pathlib import Path

from spartanplan.audit import audit_degree
from spartanplan.catalog import reset_overrides
from spartanplan.config import SAMPLES
from spartanplan.documents import load_sample_documents, read_documents


class DocumentParsingTests(unittest.TestCase):
    def setUp(self):
        reset_overrides()

    def test_sample_documents_merge_courses_transfer_and_unclear_lines(self):
        facts = read_documents({"documents": load_sample_documents()})

        self.assertTrue(facts["ok"])
        self.assertEqual(facts["student_name"], "Maya Chen")
        self.assertEqual(facts["major"], "Computer Science, BS")
        self.assertEqual(facts["cs_completed_count"], 4)
        self.assertEqual(facts["cs_completed"], ["CS 46A", "CS 46B", "CS 47", "CS 49J"])
        self.assertEqual([row["course_id"] for row in facts["ap_credits"]], ["MATH 30", "MATH 31"])
        self.assertEqual(facts["in_progress"][0]["course_id"], "PHIL 186")
        self.assertEqual(facts["in_progress"][0]["grade"], "IP")
        self.assertTrue(any("department not stated" in item["detail"] for item in facts["unclear"]))
        self.assertIn("CS 146", [row["course_id"] for row in facts["remaining_stated"]])
        self.assertIn("CS 149", [row["course_id"] for row in facts["roadmap"] if row["kind"] == "stretch"])
        self.assertIn("A1", facts["ge_satisfied"])
        self.assertIn("C1", facts["ge_remaining"])
        self.assertGreaterEqual(facts["confidence"], 0.8)

    def test_unreadable_image_is_not_guessed(self):
        facts = read_documents({"documents": [{"name": "photo.jpg", "mime": "image/jpeg", "b64": "abcd"}]})

        self.assertFalse(facts["ok"])
        self.assertEqual(facts["completed"], [])
        self.assertEqual(facts["cs_completed_count"], 0)
        self.assertIn("image", facts["unreadable"][0]["reason"].lower())

    def test_unknown_text_is_unreadable(self):
        facts = read_documents({"documents": [{"name": "note.txt", "mime": "text/plain", "text": "This is a picture of my desk."}]})

        self.assertFalse(facts["ok"])
        self.assertTrue(facts["unreadable"])

    def test_unofficial_transcript_pdf_parses_and_audits_data_science(self):
        path = Path(SAMPLES) / "SpartanPlan_Demo_Transcript_With_Major.pdf"
        facts = read_documents(
            {
                "documents": [
                    {
                        "name": path.name,
                        "mime": "application/pdf",
                        "b64": base64.b64encode(path.read_bytes()).decode("ascii"),
                    }
                ]
            }
        )

        self.assertTrue(facts["ok"])
        self.assertEqual(facts["student_name"], "Alex Morgan")
        self.assertEqual(facts["major"], "BS Data Science")
        self.assertIn("CS 46A", facts["cs_completed"])
        self.assertIn("CS 146", facts["cs_completed"])
        self.assertEqual(
            {row["course_id"] for row in facts["in_progress"]},
            {"CS 100W", "CS 157C", "CS 171"},
        )

        audit = audit_degree({"facts": facts})
        self.assertTrue(audit["ok"])
        remaining = {row["course_id"] for row in audit["remaining"]}
        self.assertEqual(remaining, {"CS 151", "CS 154", "CS 166", "ENGL 1B", "MATH 32"})
