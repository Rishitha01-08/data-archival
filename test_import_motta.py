"""Regression checks for the weekly trace import."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from import_motta import load_population


class MottaImportTests(unittest.TestCase):
    def setUp(self):
        temporary_directory = TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.data_dir = Path(temporary_directory.name)
        self.write_matrix("access", "7 0 2\n")
        self.write_matrix("vol_bytes", "7 100.0 0.0\n")
        self.write_matrix("target", "7 0 1\n")

    def write_matrix(self, name, body, header="NameSpace 52_2013 00_2014\n"):
        (self.data_dir / f"{name}_Pop1.txt").write_text(header + body, encoding="utf-8")

    def test_preserves_zero_access_and_zero_volume(self):
        rows, summary = load_population(self.data_dir, "Pop1")
        self.assertEqual(rows, [("Pop1", "7", 0, "52_2013", 0, 100),
                                ("Pop1", "7", 1, "00_2014", 2, 0)])
        self.assertEqual(summary["positive_access_zero_volume"], 1)

    def test_rejects_misaligned_namespaces(self):
        self.write_matrix("vol_bytes", "8 100 0\n")
        with self.assertRaisesRegex(ValueError, "namespace IDs do not match"):
            load_population(self.data_dir, "Pop1")

    def test_rejects_target_mismatch(self):
        self.write_matrix("target", "7 1 1\n")
        with self.assertRaisesRegex(ValueError, "target disagrees"):
            load_population(self.data_dir, "Pop1")
