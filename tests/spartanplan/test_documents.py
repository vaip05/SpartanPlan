import unittest

from spartanplan.catalog import reset_overrides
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
