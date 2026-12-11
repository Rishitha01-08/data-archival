import unittest
from pathlib import Path

import numpy as np

from forecast import SPLITS, decision_weeks, examples, load_counts, selection_key


class ForecastTests(unittest.TestCase):
    def test_split_boundaries(self):
        expected = {
            "Pop1": {"train": (3, 11), "validation": (15, 19), "test": (23, 27)},
            "Pop2": {"train": (3, 19), "validation": (23, 31), "test": (35, 43)},
        }
        for population, splits in SPLITS.items():
            for name, (start, end) in splits.items():
                with self.subTest(population=population, split=name):
                    decisions = decision_weeks((start, end))
                    self.assertEqual((decisions[0], decisions[-1]), expected[population][name])
                    for t in decisions:
                        self.assertGreaterEqual(t - 3, 0)
                        self.assertGreaterEqual(t + 1, start)
                        self.assertLessEqual(t + 4, end)

    def test_feature_and_target_indexing(self):
        counts = np.array([
            [91, 1, 2, 3, 4, 0, 0, 0, 0, 92, 0],
            [81, 5, 6, 7, 8, 9, 0, 0, 0, 0, 82],
        ])
        features, targets = examples(counts, (5, 9))
        np.testing.assert_array_equal(features, [[1, 2, 3, 4], [2, 3, 4, 0],
                                                 [5, 6, 7, 8], [6, 7, 8, 9]])
        np.testing.assert_array_equal(targets, [False, True, True, False])

    def test_expected_row_counts(self):
        populations = {"Pop1": (12759, 32), "Pop2": (4954, 48)}
        expected = {
            "Pop1": {"train": 114831, "validation": 63795, "test": 63795},
            "Pop2": {"train": 84218, "validation": 44586, "test": 44586},
        }
        for population, shape in populations.items():
            counts = np.zeros(shape, dtype=int)
            for name, split in SPLITS[population].items():
                with self.subTest(population=population, split=name):
                    features, targets = examples(counts, split)
                    self.assertEqual(features.shape, (expected[population][name], 4))
                    self.assertEqual(targets.shape, (expected[population][name],))

    def test_downloaded_data_matches_expected_shape(self):
        path = Path(__file__).resolve().parent / "output" / "motta-weekly.csv"
        if not path.is_file():
            self.skipTest("Import the downloaded trace to check its shape")
        counts = load_counts(path)
        self.assertEqual(counts["Pop1"].shape, (12759, 32))
        self.assertEqual(counts["Pop2"].shape, (4954, 48))

    def test_model_selection_tie_breaks(self):
        candidates = [
            {"average_precision": 0.6, "brier_score": 0.1, "C": 0.01},
            {"average_precision": 0.7, "brier_score": 0.2, "C": 0.1},
            {"average_precision": 0.7, "brier_score": 0.15, "C": 10},
            {"average_precision": 0.7, "brier_score": 0.15, "C": 1},
        ]
        self.assertEqual(min(candidates, key=selection_key)["C"], 1)
