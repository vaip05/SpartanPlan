import unittest

from spartanplan.browser_cart import assert_click_allowed, button_allowed, decide_action, host_ok, page_matches_cart
from spartanplan.cart import place_cart
from spartanplan.catalog import close_section, reset_overrides, sections_for
from spartanplan.preferences import DEFAULT_PREFERENCES
from spartanplan.scheduler import plan_schedules


class CartTests(unittest.TestCase):
    def setUp(self):
        reset_overrides()
        prefs = dict(DEFAULT_PREFERENCES)
        courses = [
            {"course_id": "CS 146", "units": 3, "requires_lab": False, "priority": 1},
            {"course_id": "CS 151", "units": 3, "requires_lab": True, "priority": 1},
            {"course_id": "CS 147", "units": 3, "requires_lab": False, "priority": 1},
            {"course_id": "CS 100W", "units": 3, "requires_lab": False, "priority": 1},
            {"course_id": "MATH 161A", "units": 3, "requires_lab": False, "priority": 2},
        ]
        self.prefs = prefs
        self.schedule = plan_schedules(
            {"courses": courses, "sections": sections_for("Spring 2027"), "preferences": prefs}
        )["schedules"][0]

    def _payload(self, **extra):
        payload = {
            "approved": True,
            "click_finish": False,
            "finish_enrolling": False,
            "class_numbers": self.schedule["class_numbers"],
            "meetings": self.schedule["meetings"],
            "mode": "mock",
            "term": "Spring 2027",
            "student_name": "Maya Chen",
            "preferences": self.prefs,
        }
        payload.update(extra)
        return payload

    def test_approved_classes_land_in_the_cart_without_enrollment(self):
        result = place_cart(self._payload())

        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "in_shopping_cart")
        self.assertFalse(result["enrolled"])
        self.assertFalse(result["finish_enrolling_clicked"])
        self.assertEqual(result["count"], len(self.schedule["class_numbers"]))
        self.assertEqual(result["class_numbers"], self.schedule["class_numbers"])
        self.assertIn("Finish Enrolling", result["stopped_before"])
        self.assertIn("shopping cart", result["message"])

    def test_finish_enrolling_is_refused(self):
        result = place_cart(self._payload(click_finish=True))

        self.assertFalse(result["ok"])
        self.assertFalse(result["enrolled"])
        self.assertFalse(result["finish_enrolling_clicked"])
        self.assertEqual(result["classes"], [])
        self.assertIn("Finish Enrolling", result["error"])

    def test_missing_approval_and_mismatched_class_list_do_not_add_anything(self):
        unapproved = place_cart(self._payload(approved=False))
        mismatched = place_cart(self._payload(class_numbers=["99999"]))

        self.assertFalse(unapproved["ok"])
        self.assertFalse(mismatched["ok"])
        self.assertFalse(unapproved["enrolled"])
        self.assertFalse(mismatched["enrolled"])

    def test_a_section_that_closes_is_not_added(self):
        close_section(self.schedule["class_numbers"][0])
        result = place_cart(self._payload())

        self.assertFalse(result["ok"])
        self.assertFalse(result["enrolled"])
        self.assertEqual(result["status"], "not_changed")

    def test_browser_controls_cannot_finish_enrollment(self):
        self.assertFalse(button_allowed("Finish Enrolling"))
        self.assertFalse(button_allowed("Submit Enrollment"))
        self.assertFalse(button_allowed("Enroll"))
        self.assertTrue(button_allowed("Add to Cart"))
        self.assertTrue(button_allowed("Add to Shopping Cart"))
        with self.assertRaises(RuntimeError):
            assert_click_allowed("Finish Enrolling")
        self.assertTrue(host_ok("https://one.sjsu.edu/psp/class"))
        self.assertFalse(host_ok("https://example.com/cart"))
        self.assertTrue(page_matches_cart("Enrollment Shopping Cart\nClass Nbr"))
        decision = decide_action(
            "Finish Enrolling\nConfirm your classes\nSubmit",
            ["Finish Enrolling", "Submit"],
            "28011",
            [],
        )
        self.assertEqual(decision["action"], "stop")
        add = decide_action("Enrollment Shopping Cart\nClass Nbr", ["Finish Enrolling", "Add to Cart"], "28011", [])
        self.assertEqual(add["action"], "add")
        self.assertEqual(add["button"], "Add to Cart")
