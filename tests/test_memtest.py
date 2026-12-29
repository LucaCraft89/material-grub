"""Memory test entries: their own catalog key, a plain entry in the system group, and one row per title (memtest86+ lists its .bin and .efi builds)."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "install" / "bin"))
sys.path.insert(0, str(ROOT / "scripts"))

import catalog as C  # noqa: E402
import cmd_classes  # noqa: E402
import mgrub  # noqa: E402

CFG = """menuentry 'Ubuntu' --class ubuntu { true }
if [ "$grub_platform" = pc ]; then
menuentry 'Memory test (mt86+x64)' { true }
menuentry 'Memory test (mt86+x64, serial console)' { true }
fi
if [ "$grub_platform" = efi ]; then
menuentry 'Memory test (mt86+x64)' { true }
menuentry 'Memory test (mt86+x64, serial console)' { true }
fi
"""


class Memtest(unittest.TestCase):
    def test_memtest_is_a_system_plain_entry_listed_once(self):
        rules = json.loads(json.dumps([{"key": k, "tokens": __import__("re").findall(r"[a-z0-9]+", p.lower())}
                                       for k, t, _, _, _, _, al in C.D for p in {t, k, *al}]))
        cmd_classes.rules, cmd_classes.alias2key = rules, {}
        text, ents, _ = cmd_classes.annotate(CFG, [], "/boot/loader", False)
        mem = [e for e in ents if e["key"] == "memtest"]
        self.assertEqual([e["title"] for e in mem], ["Memory test (mt86+x64)", "Memory test (mt86+x64, serial console)"])
        self.assertTrue(all(e["kind"] == "plain" for e in mem))
        self.assertEqual(text.count("--class memtest"), 4)  # every block is still themed
        self.assertEqual(cmd_classes.group_of("memtest"), "system")


if __name__ == "__main__":
    unittest.main()
