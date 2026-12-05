import json
import unittest

from spartanplan.chat_voice import format_schedule_options, render_chat, schedule_card_metadata
from spartanplan.intents import interpret


def _meeting():
    return {
        "course_id": "CS 146",
        "component": "LAB",
        "section": "02",
        "class_number": "48321",
        "days": ["Tue"],
        "start": "13:30",
        "end": "16:15",
        "instructor": "Jane Doe",
        "seats_open": 8,
        "status": "open",
    }


class ChatVoiceTests(unittest.TestCase):
    def test_planner_status_reads_like_a_person(self):
        spoken = render_chat(
            {},
            [
                {"agent": "SchedulePlannerAgent", "text": "Skipped 4 early."},
                {"agent": "SchedulePlannerAgent", "text": "12 schedules with Google OR-Tools."},
                {"agent": "ScheduleRankingAgent", "text": "Ranking schedules.", "status": "working"},
            ],
        )
        self.assertIn("I left out 4 sections that start earlier than you wanted.", spoken)
        self.assertIn("I found 12 schedules with no time conflicts.", spoken)
        self.assertIn("I'm putting the ones that fit in order.", spoken)
        self.assertNotIn("OR-Tools", spoken)
        self.assertNotIn("Skipped", spoken)

    def test_the_same_reply_includes_the_ranked_schedules(self):
        state = {
            "student_name": "Maya Chen",
            "preferences": {
                "term": "Spring 2027",
                "units": 15,
                "earliest": "10:00",
                "latest": "21:00",
                "preferred_days": ["Mon", "Tue", "Wed", "Thu"],
                "friday_off": True,
                "max_campus_days": 4,
                "instruction_mode": "any",
                "priority": "graduation",
            },
            "schedules": [
                {
                    "rank": 1,
                    "title": "Best match for your preferences",
                    "units": 15.0,
                    "campus_days": ["Mon", "Wed"],
                    "friday_off": True,
                    "meetings": [_meeting()],
                }
            ],
        }
        spoken = render_chat(
            state,
            [
                {"agent": "SchedulePlannerAgent", "text": "Skipped 4 early."},
                {"agent": "SchedulePlannerAgent", "text": "12 schedules with Google OR-Tools."},
                {"agent": "ScheduleRankingAgent", "text": "Ranking schedules.", "status": "working"},
                {"agent": "ScheduleRankingAgent", "text": "ScheduleRankingAgent ranked 1 schedules."},
                {"agent": "CoordinatorAgent", "text": "Pick a schedule. You'll confirm before anything hits the cart."},
            ],
        )
        self.assertTrue(spoken.startswith("Hi Maya,"))
        self.assertIn("| What you asked for | Choice |", spoken)
        self.assertIn("| Semester | Spring 2027 |", spoken)
        self.assertIn("| Earliest class | 10:00 |", spoken)
        self.assertIn("| Friday | Off |", spoken)
        self.assertIn("Here's the schedule that fits for Spring 2027.", spoken)
        self.assertIn("| Course | Type | Section | Class | When | Instructor | Seats |", spoken)
        self.assertIn("48321", spoken)
        self.assertNotIn("I left out 4 sections", spoken)
        self.assertNotIn("I'm putting the ones that fit in order.", spoken)
        self.assertIn("Have any potential classes filled?", spoken)

    def test_ranked_schedules_are_listed(self):
        state = {
            "preferences": {"term": "Spring 2027"},
            "schedules": [
                {
                    "rank": 1,
                    "title": "Best match for your preferences",
                    "units": 15,
                    "campus_days": ["Mon", "Tue", "Wed"],
                    "friday_off": True,
                    "explanation": "Major courses come first.",
                    "meetings": [_meeting()],
                },
                {
                    "rank": 2,
                    "title": "Light campus week",
                    "units": 12,
                    "campus_days": ["Tue"],
                    "friday_off": True,
                    "meetings": [_meeting()],
                },
            ],
        }
        spoken = render_chat(
            state,
            [
                {"agent": "ScheduleRankingAgent", "text": "ScheduleRankingAgent ranked 2 schedules."},
                {"agent": "ScheduleRankingAgent", "text": "Major courses come first."},
                {"agent": "CoordinatorAgent", "text": "Pick a schedule. You'll confirm before anything hits the cart."},
            ],
        )
        self.assertTrue(spoken.startswith("Hi,"))
        self.assertIn("| Semester | Spring 2027 |", spoken)
        self.assertEqual(spoken.count("Major courses come first."), 1)
        self.assertIn("Here are the 2 schedules that fit for Spring 2027.", spoken)
        self.assertIn("Rank 1. Best match for your preferences", spoken)
        self.assertIn("Rank 2. Light campus week", spoken)
        self.assertIn("| CS 146 | LAB | 02 | 48321 |", spoken)
        self.assertIn("select 1", spoken)
        self.assertIn("select 2", spoken)
        self.assertNotIn("Pick a schedule.", spoken)
        self.assertNotIn("Choose this one", spoken)
        self.assertNotIn("Fill this section", spoken)

    def test_asking_for_options_is_a_schedule_request(self):
        self.assertEqual(interpret("Why am I not enrolled in CS157A?"), {"intent": "why", "course": "CS 157A"})
        self.assertEqual(interpret("Have any potential classes filled?")["intent"], "monitor")
        self.assertEqual(interpret("show me the options")["intent"], "schedules")
        self.assertEqual(interpret("what are my options")["intent"], "schedules")
        self.assertEqual(interpret("@spartanplan Generate schedules for this")["intent"], "schedules")
        text = format_schedule_options(
            [{"rank": 1, "title": "Best match", "units": 15, "campus_days": ["Mon"], "meetings": [_meeting()]}],
            "Fall 2026",
        )
        self.assertIn("Rank 1", text)
        self.assertIn("48321", text)
        self.assertIn("LAB", text)
        self.assertIn("Say select 1", text)
        self.assertNotIn("Choose this one", text)
        card = schedule_card_metadata(
            [
                {"rank": 1, "title": "Best match"},
                {"rank": 2, "title": "Later start"},
                {"rank": 3, "title": "Another valid set"},
            ]
        )
        payload = json.loads(card["card_payload"])
        labels = [child["label"] for child in payload["root"]["children"]]
        self.assertEqual(labels, ["Select 1", "Select 2", "Select 3"])
        self.assertEqual(payload["root"]["children"][2]["action"]["selection"], {"action": "select", "rank": 3})


if __name__ == "__main__":
    unittest.main()
