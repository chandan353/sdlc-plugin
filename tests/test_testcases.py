"""Written test cases: template, check rules, PR body. Run: python3 -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core"))
import testcases  # noqa: E402

HEAD = "| ID | Criterion | Type | Steps | Expected result | Automated test |\n| --- | --- | --- | --- | --- | --- |\n"


class TestCheck(unittest.TestCase):
    def rows(self, *lines):
        return testcases.parse("# Test cases\n\n" + HEAD + "\n".join(lines) + "\n\nNotes after the table.\n")

    def test_complete_table_passes(self):
        ok, problems, summary = testcases.check(self.rows(
            "| TC1 | AC1 | positive | log in | dashboard shown | S1 |",
            "| TC2 | AC2 | positive | log out | login page | S2 |",
            "| TC3 | AC1, AC2 | negative | wrong password | error, no session | manual |"), ["AC1", "AC2"])
        self.assertTrue(ok, problems)
        self.assertEqual(summary, "3 test cases (2 positive, 1 negative)")

    def test_missing_criterion_empty_cells_and_no_negative(self):
        ok, problems, _ = testcases.check(self.rows(
            "| TC1 | AC1 | positive | ... | dashboard shown | S1 |",
            "| TC2 | AC1 | happy | log in | TODO | S1 |"), ["AC1", "AC2"])
        self.assertFalse(ok)
        text = "; ".join(problems)
        for want in ("TC1: steps is empty", "TC2: type must be", "TC2: expected result is empty",
                     "no test case for AC2", "at least one negative"):
            self.assertIn(want, text)

    def test_negative_case_can_be_optional(self):
        ok, _, _ = testcases.check(self.rows("| TC1 | AC1 | positive | a | b | S1 |"), ["AC1"],
                                   require_negative=False)
        self.assertTrue(ok)

    def test_regression_counts_for_bugs(self):
        ok, _, _ = testcases.check(self.rows("| TC1 | AC1 | regression | POST /orders | 201 | S1 |"), ["AC1"])
        self.assertTrue(ok)

    def test_empty(self):
        self.assertEqual(testcases.check([], ["AC1"])[1], ["no test cases written"])


if __name__ == "__main__":
    unittest.main()
