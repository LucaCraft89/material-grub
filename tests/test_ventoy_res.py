"""`material-grub-ventoy --res auto` (the default): which sizes it writes themes for."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "install" / "bin"))
import mgcore  # noqa: E402,F401  (puts the core on sys.path)

import cmd_ventoy  # noqa: E402

AVAIL = ["1280x720", "1920x1080", "1920x1200", "2560x1440", "3840x2160"]


class AutoRes(unittest.TestCase):
    def test_the_common_sizes_with_1080p_first(self):
        self.assertEqual(cmd_ventoy.auto_res(AVAIL), ["1920x1080", "1280x720", "2560x1440", "3840x2160"])

    def test_this_computers_own_size_is_added_when_it_is_known_and_not_already_there(self):
        self.assertEqual(cmd_ventoy.auto_res(AVAIL, (3440, 1440))[-1], "3440x1440")
        self.assertEqual(cmd_ventoy.auto_res(AVAIL, (2560, 1440)).count("2560x1440"), 1)

    def test_a_package_with_other_sizes_still_gets_a_theme(self):
        self.assertEqual(cmd_ventoy.auto_res(["800x600"]), ["800x600"])


if __name__ == "__main__":
    unittest.main()
