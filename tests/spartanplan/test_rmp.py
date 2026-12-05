import unittest

from spartanplan.rmp import pick, split_name


def _row(first, last, rating, count, legacy=1, department="Computer Science"):
    return {
        "firstName": first,
        "lastName": last,
        "avgRating": rating,
        "numRatings": count,
        "legacyId": legacy,
        "department": department,
        "wouldTakeAgainPercent": 50,
    }


class RmpMatchTests(unittest.TestCase):
    def test_split_last_comma_first(self):
        self.assertEqual(split_name("Pollett, Chris"), ("Chris", "Pollett"))

    def test_split_single_last_name_and_staff(self):
        self.assertEqual(split_name("Santos"), ("", "Santos"))
        self.assertEqual(split_name("Staff"), ("", ""))

    def test_unique_last_name_gets_the_score(self):
        chosen = pick([_row("Chris", "Pollett", 3.3, 64, 214943)], "", "Pollett")
        self.assertEqual(chosen["rating"], 3.3)
        self.assertEqual(chosen["count"], 64)
        self.assertIn("214943", chosen["url"])

    def test_fuzzy_last_name_is_not_used(self):
        self.assertIsNone(pick([_row("Suzy", "Brookshire", 5, 1)], "", "Brooks"))

    def test_first_name_picks_the_right_person(self):
        rows = [
            _row("Amy", "Nguyen", 5, 33, 1),
            _row("TuAnh", "Nguyen", 4.1, 107, 2, "Mathematics"),
        ]
        chosen = pick(rows, "TuAnh", "Nguyen")
        self.assertEqual(chosen["name"], "TuAnh Nguyen")
        self.assertEqual(chosen["rating"], 4.1)

    def test_last_name_alone_does_not_guess_among_several(self):
        rows = [
            _row("Joao", "Santos", 4.6, 30),
            _row("Jocelina", "Santos", 2.5, 20),
        ]
        self.assertIsNone(pick(rows, "", "Santos"))


if __name__ == "__main__":
    unittest.main()
