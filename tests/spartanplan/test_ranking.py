import unittest

from spartanplan.catalog import reset_overrides
from spartanplan.scheduler import rank_schedules


def _schedule(numbers, campus_days, seats, in_person=True):
    meetings = []
    for index, number in enumerate(numbers):
        meetings.append(
            {
                "class_number": number,
                "course_id": f"CS {146 + index}",
                "component": "LEC",
                "category": "major_core",
                "mode": "in_person" if in_person else "online",
                "instructor": "Adeyemi" if index == 0 else "Brooks",
                "requires_lab": False,
                "days": campus_days,
                "start": "10:30",
                "seats_open": seats,
            }
        )
    return {
        "meetings": meetings,
        "class_numbers": numbers,
        "courses": [meeting["course_id"] for meeting in meetings],
        "units": 15,
        "campus_days": campus_days,
        "campus_day_count": len(campus_days),
        "friday_off": "Fri" not in campus_days,
        "online_count": 0 if in_person else len(meetings),
        "earliest": "10:30",
        "total_open_seats": seats * len(meetings),
        "min_open_seats": seats,
        "warnings": [],
    }


class RankingTests(unittest.TestCase):
    def setUp(self):
        reset_overrides()
        self.heavy = _schedule(["1", "2", "3", "4", "5"], ["Mon", "Tue", "Wed", "Thu"], 8, True)
        self.light = _schedule(["6", "7", "8", "9", "10"], [], 40, False)
        self.prefs = {
            "priority": "graduation",
            "preferred_professors": [],
            "friday_off": True,
        }

    def test_graduation_prefers_the_on_campus_plan(self):
        self.prefs["priority"] = "graduation"
        ranked = rank_schedules({"schedules": [self.light, self.heavy], "preferences": self.prefs})["schedules"]
        self.assertEqual(ranked[0]["class_numbers"], self.heavy["class_numbers"])
        self.assertGreater(ranked[0]["score"], ranked[1]["score"])
        self.assertTrue(any("major" in reason.lower() for reason in ranked[0]["reasons"]))

    def test_open_seats_prefers_the_section_with_more_room(self):
        self.prefs["priority"] = "open_seats"
        ranked = rank_schedules({"schedules": [self.heavy, self.light], "preferences": self.prefs})["schedules"]
        self.assertEqual(ranked[0]["class_numbers"], self.light["class_numbers"])
        self.assertIn("open seats", " ".join(ranked[0]["reasons"]).lower())

    def test_easier_prefers_fewer_campus_days_and_keeps_three_distinct_options(self):
        third = _schedule(["11", "12", "13", "14", "15"], ["Tue", "Thu"], 12, True)
        self.prefs["priority"] = "easier"
        ranked = rank_schedules(
            {"schedules": [self.heavy, self.light, third], "preferences": self.prefs}
        )["schedules"]
        self.assertEqual(ranked[0]["campus_day_count"], 0)
        self.assertEqual(len(ranked), 3)
        self.assertEqual(len({tuple(item["class_numbers"]) for item in ranked}), 3)
        self.assertTrue(ranked[0]["friday_off"])

    def test_preferred_professor_increases_the_score(self):
        self.prefs["preferred_professors"] = ["Adeyemi"]
        with_prof = rank_schedules({"schedules": [self.heavy], "preferences": self.prefs})["schedules"][0]
        self.prefs["preferred_professors"] = []
        without = rank_schedules({"schedules": [self.heavy], "preferences": self.prefs})["schedules"][0]
        self.assertGreater(with_prof["score"], without["score"])
        self.assertTrue(any("Adeyemi" in reason for reason in with_prof["reasons"]))
