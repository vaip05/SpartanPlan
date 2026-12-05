import unittest

from spartanplan.chat_commands import parse_chat_command, schedule_id_for_rank


class ChatCommandTests(unittest.TestCase):
    def test_plan_demo_matches_the_desk_defaults(self):
        command = parse_chat_command("@spartanplan plan demo")
        self.assertEqual(command["type"], "plan")
        self.assertEqual(command["mode"], "browser")
        self.assertEqual(command["preferences"]["term"], "Spring 2027")
        self.assertEqual(command["preferences"]["units"], 15)

    def test_plan_demo_can_name_a_semester_or_stay_on_the_mock_cart(self):
        fall = parse_chat_command("plan demo Fall 2026")
        self.assertEqual(fall["preferences"]["term"], "Fall 2026")
        self.assertEqual(fall["mode"], "browser")
        winter = parse_chat_command("plan demo Winter Session 2027")
        self.assertEqual(winter["preferences"]["term"], "Winter 2027")
        mock = parse_chat_command("plan demo mock")
        self.assertEqual(mock["mode"], "mock")
        self.assertEqual(mock["preferences"]["term"], "Spring 2027")

    def test_select_and_approve_are_desk_actions(self):
        self.assertEqual(parse_chat_command("select 1"), {"type": "select", "rank": 1})
        self.assertEqual(
            parse_chat_command('{"action": "select", "rank": 2}'),
            {"type": "select", "rank": 2},
        )
        self.assertEqual(parse_chat_command("The user picked rank 3"), {"type": "select", "rank": 3})
        self.assertEqual(parse_chat_command("pick rank 2"), {"type": "select", "rank": 2})
        self.assertEqual(parse_chat_command('{"action": "approve"}'), {"type": "approve"})
        self.assertEqual(parse_chat_command('{"action": "cancel"}'), {"type": "cancel"})
        self.assertEqual(parse_chat_command("approve"), {"type": "approve"})
        self.assertEqual(parse_chat_command("add to cart"), {"type": "approve"})
        self.assertEqual(parse_chat_command("cancel"), {"type": "cancel"})
        self.assertEqual(parse_chat_command("recheck seats"), {"type": "monitor"})
        self.assertEqual(parse_chat_command("what's left?"), {"type": "message", "text": "what's left?"})

    def test_rank_resolves_to_the_schedule_id(self):
        schedules = [{"id": "sch-1", "rank": 1}, {"id": "sch-2", "rank": 2}]
        self.assertEqual(schedule_id_for_rank(schedules, 2), "sch-2")
        self.assertIsNone(schedule_id_for_rank(schedules, 3))
        self.assertIsNone(schedule_id_for_rank([], 1))


if __name__ == "__main__":
    unittest.main()
