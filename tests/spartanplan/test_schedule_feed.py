import tempfile
import unittest
from pathlib import Path

from spartanplan.schedule_db import read_term, replace_term
from spartanplan.schedule_feed import meeting_patterns, parse_schedule_html

HTML = """
<table id="classSchedule">
  <tr><th>Section</th><th>Class Number</th><th>Mode of Instruction</th><th>Course Title</th><th>Satisfies</th><th>Units</th><th>Type</th><th>Days</th><th>Times</th><th>Instructor</th><th>Location</th><th>Dates</th><th>Open Seats</th><th>Notes</th></tr>
  <tr>
    <td><a href="https://catalog.sjsu.edu/">CS 146 (Section 01)</a></td>
    <td>29688</td><td>In Person</td><td>Data Structures and Algorithms</td><td></td><td> 3.0</td><td>DIS</td>
    <td>MW</td><td>03:00PM-04:15PM</td>
    <td><a href="mailto:preethi.natarajan@sjsu.edu">Preethi Natarajan</a></td>
    <td>DH318</td><td>01/27/27-05/17/27</td><td>   1</td><td>&nbsp;</td>
  </tr>
  <tr>
    <td>CS 146 (Section 02)</td><td>29689</td><td>In Person</td><td>Data Structures and Algorithms</td><td></td><td>3.0</td><td>DIS</td>
    <td>MW</td><td>09:00AM-10:15AM</td><td>Ben Poon</td><td>MH223</td><td>01/27/27-05/17/27</td><td>0</td><td></td>
  </tr>
  <tr>
    <td>CS 157A (Section 05)</td><td>30824</td><td>In Person</td><td>Introduction to Database Management Systems</td><td></td><td>3.0</td><td>DIS</td>
    <td>MW</td><td>04:30PM-05:45PM</td><td>Frank Butt</td><td>MH423</td><td>01/27/27-05/17/27</td><td>35</td>
    <td>Requires department release of permission number.</td>
  </tr>
  <tr>
    <td>AE 157 (Section 02)</td><td>26231</td><td>In Person</td><td>Aerospace Automatic Control Systems Design</td><td></td><td>3.0</td><td>LAB</td>
    <td>T <br> T</td><td>T <br> 10:30AM-11:20AM <br> <br> T <br> 11:30AM-01:30PM</td>
    <td>Jorge Robles / Jorge Robles</td><td>ENG339 <br> ENG240</td><td>01/27/27-05/17/27</td><td>7</td><td></td>
  </tr>
  <tr>
    <td>CS 46A (Section 01)</td><td>23290</td><td>Fully Online</td><td>Introduction to Programming</td><td></td><td>4.0</td><td>LEC</td>
    <td>TBA</td><td>TBA</td><td>Staff</td><td>ONLINE</td><td>01/27/27-05/17/27</td><td>13</td><td></td>
  </tr>
</table>
"""


class ScheduleFeedTests(unittest.TestCase):
    def test_meeting_patterns_merge_same_clock_time(self):
        patterns = meeting_patterns("T \n R", "T \n 10:30AM-11:45AM \n \n R \n 10:30AM-11:45AM")
        self.assertEqual(patterns, [{"days": ["Tue", "Thu"], "start": "10:30", "end": "11:45"}])

    def test_published_rows_keep_real_class_numbers(self):
        rows = {row["class_number"]: row for row in parse_schedule_html(HTML, "Spring 2027", "https://www.sjsu.edu/classes/schedules/spring-2027.php")}
        live = rows["29688"]
        self.assertEqual(live["course_id"], "CS 146")
        self.assertEqual(live["section"], "01")
        self.assertEqual(live["component"], "DIS")
        self.assertEqual(live["days"], ["Mon", "Wed"])
        self.assertEqual(live["start"], "15:00")
        self.assertEqual(live["end"], "16:15")
        self.assertEqual(live["instructor"], "Preethi Natarajan")
        self.assertEqual(live["location"], "DH318")
        self.assertEqual(live["status"], "open")
        self.assertEqual(live["seats_open"], 1)
        self.assertEqual(rows["29689"]["status"], "closed")
        self.assertTrue(rows["30824"]["permission_required"])
        lab = rows["26231"]
        self.assertEqual(lab["role"], "lab")
        self.assertEqual(lab["units"], 0)
        self.assertEqual(lab["days"], ["Tue"])
        self.assertEqual(lab["start"], "10:30")
        self.assertEqual(lab["extra_meetings"], [{"days": ["Tue"], "start": "11:30", "end": "13:30"}])
        self.assertEqual(lab["instructor"], "Jorge Robles")
        online = rows["23290"]
        self.assertEqual(online["mode"], "online")
        self.assertEqual(online["days"], [])
        self.assertIsNone(online["start"])

    def test_sqlite_stores_the_schedule_for_later_reads(self):
        parsed = parse_schedule_html(HTML, "Spring 2027", "https://www.sjsu.edu/classes/schedules/spring-2027.php")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sjsu.sqlite"
            self.assertEqual(replace_term("Spring 2027", parsed, source=parsed[0]["source"], path=path), len(parsed))
            stored = {row["class_number"]: row for row in read_term("Spring 2027", ["CS 146"], path=path)}
        self.assertEqual(stored["29688"]["instructor"], "Preethi Natarajan")
        self.assertEqual(stored["29688"]["days"], ["Mon", "Wed"])
        self.assertEqual(stored["29688"]["start"], "15:00")
        self.assertNotIn("26231", stored)
