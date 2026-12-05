import os

os.environ["SPARTAN_SCHEDULE"] = "demo"

import unittest
from unittest.mock import patch

from spartanplan.brain import new_session
from spartanplan.catalog import close_section, reset_overrides
from spartanplan.documents import load_sample_documents
from spartanplan.preferences import DEFAULT_PREFERENCES
from spartanplan.scheduler import validate_meetings
from spartanplan.simulate import drive


def _texts(state):
    return [item["text"] for item in state["timeline"]]


class RoutingTests(unittest.TestCase):
    def setUp(self):
        reset_overrides()

    def _demo_preferences(self, **overrides):
        prefs = dict(DEFAULT_PREFERENCES)
        prefs.update(overrides)
        return prefs

    def test_demo_flow_plans_approves_and_stops_before_enrollment(self):
        state = new_session("demo")
        drive(
            state,
            {
                "type": "start",
                "documents": load_sample_documents(),
                "preferences": self._demo_preferences(),
                "mode": "mock",
            },
        )

        text = "\n".join(_texts(state))
        self.assertIn("DocumentReaderAgent found 4 completed CS courses.", text)
        self.assertIn("CatalogSearchAgent found 10 courses satisfying your remaining requirements.", text)
        self.assertIn("PrerequisiteCheckerAgent rejected CS 157A because CS 146 was not found.", text)
        self.assertIn("PrerequisiteCheckerAgent rejected CS 149 because CS 146 and CS 147 were not found.", text)
        self.assertIn("ScheduleRankingAgent ranked 3 schedules.", text)
        self.assertNotIn("CS 166", [course["course_id"] for course in state["catalog"]["courses"]])
        self.assertEqual(state["phase"], "review")
        self.assertEqual(len(state["schedules"]), 3)
        self.assertNotIn("place_cart", state["routes"])
        self.assertLess(
            state["routes"].index("check_prereqs"),
            state["routes"].index("plan_schedules"),
        )

        for schedule in state["schedules"]:
            self.assertEqual(validate_meetings(schedule["meetings"], state["preferences"]), [])
            self.assertEqual(schedule["units"], 15)
            self.assertTrue(schedule["friday_off"])
            self.assertGreaterEqual(schedule["earliest"] or "10:00", "10:00")
            self.assertIn("LAB", [meeting["component"] for meeting in schedule["meetings"] if meeting["course_id"] == "CS 151"])
            self.assertNotIn("CS 149", schedule["courses"])
            self.assertNotIn("CS 157A", schedule["courses"])

        chosen = state["schedules"][0]
        drive(state, {"type": "select", "schedule_id": chosen["id"]})
        self.assertEqual(state["phase"], "confirm")
        self.assertIsNone(state["cart"])

        drive(state, {"type": "approve", "confirmed": False, "class_numbers": state["confirmation"]["class_numbers"]})
        self.assertIsNone(state["cart"])
        self.assertNotIn("place_cart", state["routes"])

        drive(state, {"type": "approve", "confirmed": True, "class_numbers": ["00000"]})
        self.assertIsNone(state["cart"])

        drive(state, {"type": "approve", "confirmed": True, "class_numbers": state["confirmation"]["class_numbers"]})
        self.assertEqual(state["phase"], "monitoring")
        self.assertFalse(state["cart"]["enrolled"])
        self.assertFalse(state["cart"]["finish_enrolling_clicked"])
        self.assertEqual(state["cart"]["class_numbers"], chosen["class_numbers"])
        self.assertIn("EnrollmentCartAgent", state["cart"]["message"])
        self.assertIn("successful", state["cart"]["message"])
        self.assertGreater(state["cart"]["summary"]["successful_count"], 0)
        self.assertIn("Finish Enrolling was not clicked.", text + "\n" + "\n".join(_texts(state)))

        before = list(state["routes"])
        drive(state, {"type": "user", "text": "What classes do I still need?"})
        self.assertEqual(state["routes"], before)
        self.assertIn("CS 149", state["last_answer"])
        self.assertIn("CS 166", state["last_answer"])
        self.assertIn("Flagged", state["last_answer"])

        drive(state, {"type": "user", "text": "Why was CS 157A rejected?"})
        self.assertIn("needs CS 146 first", state["last_answer"])

        drive(state, {"type": "user", "text": "Show me the schedule with Fridays off."})
        self.assertIn("Friday", state["last_answer"])
        self.assertEqual(state["routes"], before)

        drive(state, {"type": "user", "text": "@spartanplan show me the schedule"})
        self.assertIn("Rank 1", state["last_answer"])
        self.assertIn(state["schedules"][0]["class_numbers"][0], state["last_answer"])
        self.assertIn("LAB", state["last_answer"])
        self.assertEqual(state["routes"], before)

        drive(state, {"type": "user", "text": "Did any of my selected classes fill up?"})
        self.assertEqual(state["routes"][-1], "monitor")
        self.assertTrue(any("none of your classes filled up" in item.lower() for item in _texts(state)))

    def test_unreadable_upload_does_not_call_the_audit(self):
        state = new_session("blur")
        drive(
            state,
            {
                "type": "start",
                "documents": [{"name": "scan.jpg", "mime": "image/jpeg", "b64": "zzzz"}],
                "preferences": self._demo_preferences(),
                "mode": "mock",
            },
        )
        self.assertEqual(state["phase"], "blocked")
        self.assertNotIn("degree_audit", state["routes"])
        self.assertTrue(any("clearer" in text.lower() for text in _texts(state)))

    def test_impossible_in_person_limit_relaxes_one_preference_at_a_time(self):
        state = new_session("tight")
        drive(
            state,
            {
                "type": "start",
                "documents": load_sample_documents(),
                "preferences": self._demo_preferences(instruction_mode="in_person", max_campus_days=1),
                "mode": "mock",
            },
        )
        self.assertTrue(state["schedules"])
        self.assertEqual(state["preferences"]["instruction_mode"], "in_person")
        self.assertTrue(state["preferences"]["friday_off"])
        self.assertTrue(state["relaxations"])
        self.assertTrue(all("campus-day cap" in step for step in state["relaxations"]))
        self.assertGreater(state["preferences"]["max_campus_days"], 1)
        for schedule in state["schedules"]:
            self.assertLessEqual(schedule["campus_day_count"], state["preferences"]["max_campus_days"])
            self.assertTrue(all(meeting["mode"] == "in_person" for meeting in schedule["meetings"]))

    def test_closed_section_is_replaced_before_the_cart_is_touched(self):
        state = new_session("close")
        drive(
            state,
            {
                "type": "start",
                "documents": load_sample_documents(),
                "preferences": self._demo_preferences(),
                "mode": "mock",
            },
        )
        chosen = state["schedules"][0]
        drive(state, {"type": "select", "schedule_id": chosen["id"]})
        target = next(row for row in state["confirmation"]["classes"] if row["course_id"] == "CS 146")
        close_section(target["class_number"])
        original = list(state["confirmation"]["class_numbers"])
        drive(state, {"type": "approve", "confirmed": True, "class_numbers": original})

        self.assertIsNone(state["cart"])
        self.assertEqual(state["phase"], "confirm")
        self.assertIsNone(state["explicit_approval"])
        self.assertNotIn(target["class_number"], state["confirmation"]["class_numbers"])
        self.assertIn("replacement", "\n".join(_texts(state)).lower())

        drive(
            state,
            {"type": "approve", "confirmed": True, "class_numbers": state["confirmation"]["class_numbers"]},
        )
        self.assertFalse(state["cart"]["enrolled"])
        self.assertNotIn(target["class_number"], state["cart"]["class_numbers"])
        self.assertIn("repair_schedule", state["routes"])

    def test_an_already_full_section_stays_on_the_approved_list(self):
        state = new_session("full")
        drive(
            state,
            {
                "type": "start",
                "documents": load_sample_documents(),
                "preferences": self._demo_preferences(),
                "mode": "mock",
            },
        )
        chosen = state["schedules"][0]
        drive(state, {"type": "select", "schedule_id": chosen["id"]})
        target = state["confirmation"]["classes"][0]
        target["status"] = "closed"
        target["seats_open"] = 0
        for meeting in chosen["meetings"]:
            if str(meeting["class_number"]) == str(target["class_number"]):
                meeting["status"] = "closed"
                meeting["seats_open"] = 0
        close_section(target["class_number"])
        drive(state, {"type": "approve", "confirmed": True, "class_numbers": state["confirmation"]["class_numbers"]})

        self.assertEqual(state["phase"], "monitoring")
        self.assertIsNotNone(state["cart"])
        self.assertNotIn("repair_schedule", state["routes"])
        self.assertIn(str(target["class_number"]), state["confirmation"]["class_numbers"])

    def test_follow_up_replacement_uses_the_planner_without_rereading_documents(self):
        state = new_session("swap")
        drive(
            state,
            {
                "type": "start",
                "documents": load_sample_documents(),
                "preferences": self._demo_preferences(),
                "mode": "mock",
            },
        )
        drive(state, {"type": "select", "schedule_id": state["schedules"][0]["id"]})
        routes_before = list(state["routes"])
        drive(state, {"type": "user", "text": "Find a replacement for CS 146."})
        self.assertEqual(state["routes"][: len(routes_before)], routes_before)
        self.assertEqual(state["routes"][len(routes_before) :], ["repair_schedule"])
        self.assertNotIn("document_read", state["routes"][len(routes_before) :])
        self.assertEqual(state["phase"], "confirm")
        self.assertIsNone(state["explicit_approval"])

    def test_generate_schedules_stays_in_the_formatted_plan(self):
        state = new_session("chat")
        state["student_name"] = "Maya Chen"
        state["preferences"] = self._demo_preferences()
        state["schedules"] = [
            {
                "rank": 1,
                "title": "Best match for your preferences",
                "units": 15,
                "campus_days": ["Mon", "Wed"],
                "friday_off": True,
                "meetings": [
                    {
                        "course_id": "CS 146",
                        "component": "LEC",
                        "section": "01",
                        "class_number": "29688",
                        "days": ["Mon", "Wed"],
                        "start": "15:00",
                        "end": "16:15",
                        "instructor": "Preethi Natarajan",
                        "seats_open": 1,
                        "status": "open",
                    }
                ],
            }
        ]
        with patch("spartanplan.llm.answer_question") as asked:
            drive(state, {"type": "user", "text": "@spartanplan Generate schedules for this"})
        asked.assert_not_called()
        self.assertIn("Rank 1. Best match for your preferences", state["last_answer"])
        self.assertIn("| CS 146 | LEC | 01 | 29688 |", state["last_answer"])
        self.assertIn("\n", state["last_answer"])
        self.assertNotIn("the planner has generated", state["last_answer"])

    def test_an_open_question_is_answered_by_the_model(self):
        state = new_session("chat")
        with patch("spartanplan.llm.answer_question", return_value="Campus is open until 10.") as asked:
            drive(state, {"type": "user", "text": "What time does the library close?"})
        asked.assert_called_once()
        self.assertIn("Campus is open until 10.", _texts(state))
        self.assertEqual(asked.call_args.args[0], "What time does the library close?")

    def test_an_open_question_without_a_model_says_so(self):
        state = new_session("chat")
        with patch("spartanplan.llm.api_key", return_value=""):
            drive(state, {"type": "user", "text": "What time does the library close?"})
        self.assertIn("SPARTAN_LLM_API_KEY", "\n".join(_texts(state)))

    def test_an_open_question_names_a_credit_block(self):
        state = new_session("chat")
        with patch("spartanplan.llm.answer_question", return_value=None), patch(
            "spartanplan.llm.last_failure", return_value="quota"
        ):
            drive(state, {"type": "user", "text": "What time does the library close?"})
        self.assertIn("no credits left", "\n".join(_texts(state)))
