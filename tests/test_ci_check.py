import unittest
from tools.ci_check import ALLOWED, accepted


class GuardTests(unittest.TestCase):
    def test_exact_id_and_reason_only(self):
        name, reason = next(iter(ALLOWED.items()))
        result = unittest.TestResult()
        result.testsRun = 2
        test = unittest.FunctionTestCase(lambda: None)
        test.id = lambda: name
        result.skipped = [(test, reason)]
        self.assertTrue(accepted(result, True))
        self.assertFalse(accepted(result, False))
        result.skipped = [(test, "tzdata missing")]
        self.assertFalse(accepted(result, True))
        test.id = lambda: name + "_new"
        result.skipped = [(test, reason)]
        self.assertFalse(accepted(result, True))

    def test_empty_or_failure(self):
        result = unittest.TestResult()
        self.assertFalse(accepted(result, True))
        result.testsRun = 1
        result.errors.append((self, "failure"))
        self.assertFalse(accepted(result, True))
