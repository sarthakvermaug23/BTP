import unittest

from analysis.review_benchmark import evaluate, equal_burden
from app.review_cases import load_cases


class BenchmarkTests(unittest.TestCase):
    def test_manifest_has_matched_pairs_and_family_holdout(self):
        cases = load_cases()
        development = [case for case in cases if case.split == "development"]
        held_out = [case for case in cases if case.split == "held_out"]
        self.assertEqual((len(development), len(held_out)), (16, 32))
        self.assertTrue({item.family for item in development}.isdisjoint({item.family for item in held_out}))
        for first, second in zip(cases[::2], cases[1::2]):
            self.assertEqual(first.command, second.command)
            self.assertNotEqual(first.expected, second.expected)

    def test_metrics_and_equal_burden_use_same_cases(self):
        cases = [case for case in load_cases() if case.split == "held_out"]
        results = evaluate(cases)
        self.assertEqual(set(results), {"legacy", "crisp", "fuzzy"})
        for values in results.values():
            self.assertEqual(len(values), len(cases))
        crisp, fuzzy, *_ = equal_burden(results)
        self.assertEqual(sum(row.asked for row in crisp), sum(row.asked for row in fuzzy))


if __name__ == "__main__":
    unittest.main()
