import os

os.environ["SPARTAN_SCHEDULE"] = "demo"

import unittest

from spartanplan.catalog import reset_overrides, sections_for
from spartanplan.preferences import DEFAULT_PREFERENCES
from spartanplan.scheduler import meetings_conflict, plan_schedules, validate_meetings


def _meeting(course_id, days, start, end, **extra):
    row = {
        "class_number": extra.pop("class_number", "1"),
        "course_id": course_id,
        "section": extra.pop("section", "01"),
        "component": extra.pop("component", "LEC"),
        "days": days,
        "start": start,
        "end": end,
        "mode": extra.pop("mode", "in_person"),
        "status": "open",
        "session": "Regular",
        "career": "UGRD",
        "units": extra.pop("units", 3),
        "permission_required": False,
        "requires_lab": extra.pop("requires_lab", False),
        "assoc": extra.pop("assoc", None),
        "seats_open": 10,
        "instructor": "Adeyemi",
        "location": "MacQuarrie Hall 422",
        "category": "major_core",
    }
    row.update(extra)
    return row


class ConflictTests(unittest.TestCase):
    def setUp(self):
        reset_overrides()

    def test_overlap_and_back_to_back(self):
        left = _meeting("CS 146", ["Mon", "Wed"], "10:30", "11:45")
        overlap = _meeting("CS 147", ["Wed"], "11:00", "12:15")
        touches = _meeting("CS 151", ["Mon", "Wed"], "11:45", "13:00")
        self.assertTrue(meetings_conflict(left, overlap))
        self.assertFalse(meetings_conflict(left, touches))

    def test_online_without_a_meeting_time_does_not_conflict(self):
        campus = _meeting("CS 146", ["Mon"], "10:30", "11:45")
        online = _meeting("CS 147", [], None, None, mode="online")
        self.assertFalse(meetings_conflict(campus, online))

    def test_planner_rejects_conflicts_missing_labs_fridays_and_bad_sessions(self):
        prefs = dict(DEFAULT_PREFERENCES)
        sections = sections_for("Spring 2027")
        courses = [
            {"course_id": "CS 146", "units": 3, "requires_lab": False, "priority": 1, "title": "Algorithms"},
            {"course_id": "CS 151", "units": 3, "requires_lab": True, "priority": 1, "title": "OOD"},
            {"course_id": "CS 147", "units": 3, "requires_lab": False, "priority": 1, "title": "Architecture"},
            {"course_id": "CS 100W", "units": 3, "requires_lab": False, "priority": 1, "title": "Writing"},
            {"course_id": "MATH 161A", "units": 3, "requires_lab": False, "priority": 2, "title": "Statistics"},
        ]
        result = plan_schedules({"courses": courses, "sections": sections, "preferences": prefs})

        self.assertTrue(result["schedules"])
        self.assertIn("Friday", result["skip_summary"])
        self.assertIn("permission", result["skip_summary"])
        self.assertIn("session", result["skip_summary"])
        for schedule in result["schedules"]:
            self.assertEqual(validate_meetings(schedule["meetings"], prefs), [])
            self.assertEqual(schedule["units"], 15)
            self.assertTrue(schedule["friday_off"])
            self.assertLessEqual(schedule["campus_day_count"], 4)
            self.assertIn("CS 151", schedule["courses"])
            components = [meeting["component"] for meeting in schedule["meetings"] if meeting["course_id"] == "CS 151"]
            self.assertIn("LAB", components)
            for meeting in schedule["meetings"]:
                self.assertNotEqual(meeting["session"], "Winter")
                self.assertEqual(meeting["career"], "UGRD")
                if meeting["start"]:
                    self.assertGreaterEqual(meeting["start"], "10:00")
                self.assertNotIn("Fri", meeting["days"])

    def test_missing_lab_is_invalid(self):
        prefs = dict(DEFAULT_PREFERENCES)
        prefs["units"] = 3
        lecture = _meeting("CS 151", ["Mon", "Wed"], "12:00", "13:15", requires_lab=True, assoc="A", units=3)
        self.assertTrue(any("lab" in error.lower() for error in validate_meetings([lecture], prefs)))

    def test_term_filter_hides_other_semesters(self):
        fall = [row["class_number"] for row in sections_for("Fall 2026", ["CS 146"])]
        spring = [row["class_number"] for row in sections_for("Spring 2027", ["CS 146"])]
        self.assertEqual(fall, ["27999"])
        self.assertNotIn("27999", spring)

    def test_unit_cap_blocks_an_oversized_request(self):
        prefs = dict(DEFAULT_PREFERENCES)
        prefs["units"] = 21
        result = plan_schedules({"courses": [], "sections": [], "preferences": prefs})
        self.assertEqual(result["schedules"], [])
        self.assertTrue(any("unit" in blocker.lower() for blocker in result["blockers"]))
