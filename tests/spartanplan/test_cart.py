import os

os.environ["SPARTAN_SCHEDULE"] = "demo"

import unittest

from spartanplan.browser_cart import (
    _added_to_cart_banner,
    assert_click_allowed,
    button_allowed,
    cart_enter_control,
    cart_step_allowed,
    decide_action,
    decorative_pushbutton,
    host_ok,
    looks_like_auth_page,
    page_matches_cart,
    shopping_cart_nav_allowed,
    term_change_allowed,
    _on_shopping_cart,
    _on_term_picker,
    _term_label,
    _term_row_matches,
)
from spartanplan.cart import place_cart
from spartanplan.catalog import close_section, reset_overrides, sections_for
from spartanplan.execution import build_execution_request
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
            "semester": "Spring 2027",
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
        self.assertEqual(result["summary"]["successful_count"], len(self.schedule["class_numbers"]))
        self.assertEqual(result["summary"]["failed_count"], 0)
        self.assertEqual(result["summary"]["skipped_count"], 0)
        self.assertIn("Finish Enrolling", result["stopped_before"])
        self.assertIn("successful", result["message"])
        self.assertEqual(result["semester"], "Spring 2027")
        self.assertFalse(result["live_automation"])

    def test_finish_enrolling_is_refused(self):
        result = place_cart(self._payload(click_finish=True))

        self.assertFalse(result["ok"])
        self.assertFalse(result["enrolled"])
        self.assertFalse(result["finish_enrolling_clicked"])
        self.assertEqual(result["classes"], [])
        self.assertIn("Finish Enrolling", result["error"])

    def test_drop_and_swap_are_refused(self):
        dropped = place_cart(self._payload(allow_drop=True))
        swapped = place_cart(self._payload(allow_swap=True))

        self.assertFalse(dropped["ok"])
        self.assertFalse(swapped["ok"])
        self.assertIn("drop or swap", dropped["error"])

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

    def test_an_already_full_section_does_not_block_the_open_ones(self):
        meetings = [dict(row) for row in self.schedule["meetings"]]
        meetings[0]["status"] = "closed"
        meetings[0]["seats_open"] = 0
        close_section(meetings[0]["class_number"])
        numbers = [str(row["class_number"]) for row in meetings]
        result = place_cart(self._payload(meetings=meetings, class_numbers=numbers))

        self.assertFalse(result["enrolled"])
        self.assertNotIn(str(meetings[0]["class_number"]), result["class_numbers"])
        self.assertIn(str(meetings[1]["class_number"]), result["class_numbers"])
        self.assertEqual(result["summary"]["failed_count"], 1)

    def test_duplicate_class_numbers_are_skipped_in_mock(self):
        meetings = list(self.schedule["meetings"])
        meetings.append(dict(meetings[0]))
        numbers = [str(row["class_number"]) for row in meetings]
        result = place_cart(self._payload(meetings=meetings, class_numbers=numbers))

        self.assertTrue(result["ok"])
        self.assertEqual(result["summary"]["skipped_count"], 1)
        self.assertEqual(result["count"], len(self.schedule["class_numbers"]))

    def test_execution_request_never_carries_credentials(self):
        request = build_execution_request(
            self._payload(password="secret", cookies={"sid": "abc"}, credential="nope")
        )

        self.assertTrue(request["approved"])
        self.assertEqual(request["semester"], "Spring 2027")
        self.assertNotIn("password", request)
        self.assertNotIn("cookies", request)
        self.assertNotIn("credential", request)
        self.assertFalse(request["allow_enroll"])
        self.assertTrue(request["replacement_requires_approval"])

    def test_success_banner_is_tied_to_the_current_class(self):
        banner = "CS 151 has been added to your Shopping Cart."
        self.assertTrue(_added_to_cart_banner(banner, "29771", "CS 151"))
        self.assertTrue(_added_to_cart_banner(banner, None, "CS 151"))
        self.assertFalse(_added_to_cart_banner(banner, "29728", "MATH 161A"))
        self.assertFalse(_added_to_cart_banner("Enter Class Number", "29771", "CS 151"))

    def test_browser_controls_cannot_finish_enrollment(self):
        self.assertFalse(button_allowed("Finish Enrolling"))
        self.assertFalse(button_allowed("Submit Enrollment"))
        self.assertFalse(button_allowed("Enroll"))
        self.assertTrue(button_allowed("Add to Cart"))
        self.assertTrue(button_allowed("Add to Shopping Cart"))
        self.assertTrue(cart_step_allowed("Enter"))
        self.assertTrue(cart_step_allowed("Next"))
        self.assertTrue(cart_step_allowed("Continue"))
        self.assertFalse(cart_step_allowed("Proceed to Step 2 of 3"))
        self.assertFalse(cart_step_allowed("Finish Enrolling"))
        self.assertTrue(decorative_pushbutton("PSPUSHBUTTON Left"))
        self.assertFalse(decorative_pushbutton("PSPUSHBUTTON"))
        self.assertTrue(cart_enter_control("DERIVED_REGFRM1_SSR_PB_ADDTOLIST"))
        self.assertFalse(cart_enter_control("DERIVED_REGFRM1_SSR_PB_SUBMIT"))
        with self.assertRaises(RuntimeError):
            assert_click_allowed("Finish Enrolling")
        self.assertTrue(host_ok("https://one.sjsu.edu/psp/class"))
        self.assertFalse(host_ok("https://example.com/cart"))
        self.assertTrue(page_matches_cart("Enrollment Shopping Cart\nClass Nbr"))
        self.assertTrue(looks_like_auth_page("https://login.sjsu.edu/", "Enter password"))
        self.assertTrue(looks_like_auth_page("https://api-123.duosecurity.com/frame"))
        self.assertFalse(looks_like_auth_page("https://one.sjsu.edu/psp/cs90prd/EMPLOYEE/SA/c/SA_LEARNER_SERVICES.SSR_SSENRL_CART.GBL", "Shopping Cart"))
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

    def test_term_choice_targets_the_shopping_cart_semester(self):
        self.assertTrue(shopping_cart_nav_allowed("Enrollment Shopping Cart"))
        self.assertTrue(shopping_cart_nav_allowed("Shopping Cart"))
        self.assertFalse(shopping_cart_nav_allowed("Finish Enrolling"))
        self.assertFalse(shopping_cart_nav_allowed("Add to Shopping Cart"))
        self.assertTrue(term_change_allowed("Change Term"))
        self.assertFalse(term_change_allowed("Continue"))
        self.assertTrue(_term_label("Spring 2027", "Spring 2027"))
        self.assertTrue(_term_label("2027 Spring", "Spring 2027"))
        self.assertFalse(_term_label("Spring 2027 Finish Enrolling", "Spring 2027"))
        self.assertTrue(_on_term_picker("Select Term\nSelect a term then select Continue.\nSpring 2027"))
        self.assertFalse(_on_term_picker("Enter Class Number\nSelect Term"))
        self.assertFalse(_on_shopping_cart("Student Center\nEnrollment Shopping Cart"))
        self.assertTrue(_on_shopping_cart("Enrollment Shopping Cart\nChange Term\nSpring 2027"))
        self.assertTrue(_on_shopping_cart("Enter Class Number\nClass Nbr"))
        row = "Spring 2027\nUndergraduate\nSan Jose State University"
        self.assertTrue(_term_row_matches(row, "Spring 2027"))
        self.assertFalse(_term_row_matches("Fall 2026\nUndergraduate\nSan Jose State University", "Spring 2027"))
        self.assertTrue(_term_row_matches("Winter Session 2027\nUndergraduate", "Winter 2027"))
        self.assertFalse(
            _term_row_matches(
                "Fall 2026\nUndergraduate\nWinter Session 2027\nSpring 2027",
                "Spring 2027",
            )
        )
