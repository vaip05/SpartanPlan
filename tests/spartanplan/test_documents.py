import base64
import unittest
from pathlib import Path

from spartanplan.attachments import (
    asset_id,
    bytes_from_payload,
    describe_resource,
    document_from_bytes,
    read_chat_attachment,
    storage_url,
)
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

    def test_chat_pdf_attachment_decodes_into_the_same_transcript(self):
        path = Path(SAMPLES) / "SpartanPlan_Demo_Transcript_With_Major.pdf"
        raw = path.read_bytes()
        self.assertEqual(asset_id("ignored", "agent-storage://storage.agentverse.ai/asset-9"), "asset-9")
        self.assertEqual(asset_id("resource-1", ""), "resource-1")
        document = document_from_bytes(
            "SpartanPlan_Demo_Transcript.pdf",
            "application/pdf",
            bytes_from_payload({"contents": base64.b64encode(raw).decode("ascii"), "mime_type": "application/pdf"}),
        )
        facts = read_documents({"documents": [document]})
        self.assertTrue(facts["ok"])
        self.assertEqual(facts["student_name"], "Alex Morgan")
        self.assertEqual(facts["major"], "BS Data Science")

    def test_storage_url_matches_the_endpoint_this_uagents_build_exposes(self):
        from uagents_core.config import AgentverseConfig

        config = AgentverseConfig()
        self.assertEqual(storage_url(), config.storage_api)
        self.assertFalse(hasattr(config, "storage_endpoint"))

    def test_chat_pdf_asset_id_drops_the_extension(self):
        uri = "agent-storage://storage.agentverse.ai/d1o2nkqwclgryn7kgtlk.pdf"
        self.assertEqual(asset_id("ignored", uri), "d1o2nkqwclgryn7kgtlk")
        path = Path(SAMPLES) / "SpartanPlan_Demo_Transcript_With_Major.pdf"
        raw = path.read_bytes()
        calls = []

        def download(asset):
            calls.append(asset)
            if asset.endswith(".pdf"):
                raise RuntimeError("missing")
            return {"contents": base64.b64encode(raw).decode("ascii"), "mime_type": "application/pdf"}

        entry = describe_resource("ignored", uri, {"mime_type": "application/pdf"})
        body, mime = read_chat_attachment(entry, download, http_get=lambda _uri: None)
        document = document_from_bytes(entry["name"], mime, body)
        facts = read_documents({"documents": [document]})
        self.assertEqual(calls[0], "d1o2nkqwclgryn7kgtlk")
        self.assertEqual(mime, "application/pdf")
        self.assertTrue(facts["ok"])
        self.assertEqual(facts["student_name"], "Alex Morgan")

    def test_https_resource_url_is_read_when_storage_has_no_asset(self):
        raw = b"%PDF-1.4 transcript"
        entry = describe_resource(
            "11111111-1111-1111-1111-111111111111",
            "https://cdn.example/files/transcript.pdf",
            {"mime_type": "application/pdf"},
        )

        def download(_asset):
            raise RuntimeError("no storage")

        body, mime = read_chat_attachment(
            entry,
            download,
            http_get=lambda uri: (raw, "application/pdf") if uri.endswith("transcript.pdf") else None,
        )
        document = document_from_bytes(entry["name"], mime, body)
        self.assertEqual(document["mime"], "application/pdf")
        self.assertTrue(document["b64"])
