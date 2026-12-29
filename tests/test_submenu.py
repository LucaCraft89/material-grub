"""The `submenu` override: entries moved, as whole blocks, into a named submenu of grub.cfg."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "install" / "bin"))

import cmd_classes  # noqa: E402
import grubscript  # noqa: E402
import mgoverrides  # noqa: E402

CFG = """set default="0"
menuentry 'Ubuntu' $menuentry_id_option 'gnulinux-simple' {
  true
}
submenu 'Advanced options for Ubuntu' $menuentry_id_option 'gnulinux-advanced' {
  menuentry 'Ubuntu, with Linux 6.8' {
    true
  }
}
menuentry 'Windows Boot Manager' --class windows {
  true
}
menuentry 'Other Linux' {
  true
}
if true; then
menuentry 'Memory test' {
  true
}
fi
"""


def run(*rules):
    cmd_classes.rules, cmd_classes.alias2key = [], {}
    t, e, b = cmd_classes.annotate(CFG, [], "/boot/loader", False)
    logs = []
    ov = dict(mgoverrides.DEFAULTS, entries=[{"match": {"title": m}, "submenu": n} for m, n in rules])
    return (*cmd_classes.customise(t, e, b, ov, log=logs.append), logs)


def tree(text):
    return [(e.title, e.parent.title if e.parent else None) for e in grubscript.scan(text).entries]


class Submenu(unittest.TestCase):
    def test_entries_move_under_one_submenu_where_the_first_stood(self):
        text, entries, _b, _logs = run(("Windows", "Tools"), ("Other", "Tools"), ("Advanced", "Tools"))
        self.assertEqual(
            tree(text)[:6],
            [("Ubuntu", None), ("Tools", None), ("Advanced options for Ubuntu", "Tools"),
             ("Ubuntu, with Linux 6.8", "Advanced options for Ubuntu"), ("Windows Boot Manager", "Tools"), ("Other Linux", "Tools")],
        )
        by = {e["title"]: e for e in entries}
        self.assertEqual(by["Windows Boot Manager"]["parent"], by["Tools"]["class"])
        self.assertEqual(by["Windows Boot Manager"]["level"], "adv")
        self.assertEqual(by["Tools"]["level"], "top")
        if shutil.which("grub-script-check"):
            with tempfile.NamedTemporaryFile("w", suffix=".cfg") as f:
                f.write(text)
                f.flush()
                subprocess.run(["grub-script-check", f.name], check=True)

    def test_the_default_and_guarded_entries_stay_out(self):
        text, _e, _b, logs = run(("Ubuntu", "Tools"), ("Memory", "Tools"))
        parents = dict(tree(text))
        self.assertIsNone(parents["Ubuntu"])  # `set default` names it now
        self.assertIsNone(parents["Memory test"])
        self.assertTrue(any("boots by default" in m for m in logs) and any("if-block" in m for m in logs))


if __name__ == "__main__":
    unittest.main()
