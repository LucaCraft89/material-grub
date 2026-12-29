"""`material-boot grub apply` notices that the theme was built in another colour scheme than the settings ask for."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "install" / "bin"))

import cmd_grub  # noqa: E402


class SchemeMismatch(unittest.TestCase):
    def test_noticed_only_when_they_differ(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "scheme.txt").write_text("dark\n")
            self.assertIsNone(cmd_grub.scheme_mismatch(d, {"SCHEME": "dark"}))
            self.assertEqual(cmd_grub.scheme_mismatch(d, {"SCHEME": "light"}), ("dark", "light"))
        self.assertIsNone(cmd_grub.scheme_mismatch("/nonexistent", {"SCHEME": "light"}))  # no package to compare with


if __name__ == "__main__":
    unittest.main()
