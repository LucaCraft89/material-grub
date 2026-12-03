"""Unit tests for the Ventoy target (no Ventoy, no QEMU): menu_class key selection, name matching, a full run on a fake stick, idempotency and uninstall.
usage: python3 tests/test_ventoy.py   (the run on a fake stick is skipped when dist/material-grub is not built)"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "dist/material-grub"
TOOL = ROOT / "install/bin/material-grub-ventoy"

sys.path.insert(0, str(ROOT / "install/bin"))
from cmd_ventoy import conf_scheme, dynamic_rules, key_of, load_json, pick_key, save_json, write_atomic


class Keys(unittest.TestCase):
    def test_never_the_whole_name_never_over_30(self):
        for n in ("a.iso", "Fedora-Workstation-Live-x86_64-44-1.7.iso", "x" * 80 + ".iso"):
            k = pick_key(n, [])
            self.assertIn(k, n)
            self.assertNotEqual(k, n)
            self.assertLessEqual(len(k), 30)

    def test_unique_among_others(self):
        others = ["Fedora-Workstation-Live-x86_64-44-1.6.iso", "Fedora-Workstation-Live-x86_64-43-1.6.iso"]
        n = "Fedora-Workstation-Live-x86_64-44-1.7.iso"
        k = pick_key(n, others)
        self.assertIn(k, n)
        self.assertFalse(any(k in o for o in others))

    def test_no_unique_key(self):
        self.assertIsNone(pick_key("a.iso", ["a.iso.bak", "xa.iso"]))


@unittest.skipUnless((PKG / "res").is_dir(), "no built package")
class Names(unittest.TestCase):
    def test_keys(self):
        import mgrub

        rules = mgrub.load_rules(PKG)
        for n, k in (
            ("archlinux-2026.11.01-x86_64.iso", "arch"),
            ("Fedora-Workstation-Live-x86_64-44-1.7.iso", "fedora"),
            ("ubuntu-24.04.1-desktop-amd64.iso", "ubuntu"),
            ("Win11_24H2_English_x64.iso", "windows11"),
            ("Win10_22H2_x64.iso", "windows10"),
            ("gparted-live-1.6.iso", "iso"),
            ("KALI-linux-2026.3.iso", "kali"),
        ):
            self.assertEqual(key_of(n, rules), k, n)


LSBLK = json.dumps(
    {
        "blockdevices": [
            {
                "name": "sda",
                "path": "/dev/sda",
                "type": "disk",
                "model": "Samsung SSD",
                "children": [
                    {
                        "name": "sda1",
                        "path": "/dev/sda1",
                        "label": "EFI",
                        "fstype": "vfat",
                        "size": 600000000,
                        "type": "part",
                        "mountpoints": ["/boot/efi"],
                    }
                ],
            },
            {
                "name": "sdb",
                "path": "/dev/sdb",
                "type": "disk",
                "model": "DataTraveler 3.0 ",
                "children": [
                    {
                        "name": "sdb1",
                        "path": "/dev/sdb1",
                        "label": "Ventoy",
                        "fstype": "exfat",
                        "size": 59000000000,
                        "type": "part",
                        "mountpoints": ["/run/media/u/Ventoy"],
                    },
                    {
                        "name": "sdb2",
                        "path": "/dev/sdb2",
                        "label": "VTOYEFI",
                        "fstype": "vfat",
                        "size": 33554432,
                        "type": "part",
                        "mountpoints": [None],
                    },
                ],
            },
            {
                "name": "sdc",
                "path": "/dev/sdc",
                "type": "disk",
                "model": "Other",
                "children": [
                    {
                        "name": "sdc1",
                        "path": "/dev/sdc1",
                        "label": "Ventoy",
                        "fstype": "ntfs",
                        "size": 1000000000,
                        "type": "part",
                        "mountpoints": [None],
                    },
                    {
                        "name": "sdc2",
                        "path": "/dev/sdc2",
                        "label": "VTOYEFI",
                        "fstype": "vfat",
                        "size": 33554432,
                        "type": "part",
                        "mountpoints": [None],
                    },
                ],
            },
        ]
    }
)
LSBLK_L = json.dumps(
    {
        "blockdevices": [
            {"path": "/dev/sda1", "label": "EFI", "type": "part", "pkname": "sda"},
            {"path": "/dev/sdb", "label": None, "type": "disk", "pkname": None},
            {"path": "/dev/sdb1", "label": "Ventoy", "type": "part", "pkname": "sdb"},
            {"path": "/dev/sdb2", "label": "VTOYEFI", "type": "part", "pkname": "sdb"},
            {"path": "/dev/sdc1", "label": "USBDATA", "type": "part", "pkname": "sdc"},
        ]
    }
)


class Verify(unittest.TestCase):
    def test_sibling_vtoyefi(self):
        sys.path.insert(0, str(ROOT / "install"))
        import ventoy_sticks as vs

        self.assertTrue(
            vs.sibling_vtoyefi(LSBLK_L, "/dev/sdb1")
        )  # fresh Ventoy data partition: verified even without a /ventoy folder
        self.assertFalse(
            vs.sibling_vtoyefi(LSBLK_L, "/dev/sdc1")
        )  # an ordinary USB disk, even if it has a folder called ventoy
        self.assertFalse(vs.sibling_vtoyefi(LSBLK_L, "/dev/nope"))
        self.assertFalse(vs.sibling_vtoyefi("garbage", "/dev/sdb1"))

    def test_folder_only_is_accepted_but_labelled(self):
        sys.path.insert(0, str(ROOT / "install"))
        import ventoy_sticks as vs

        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(vs.check(d))
            (Path(d) / "ventoy").mkdir()
            self.assertEqual(vs.check(d), "folder")


class Sticks(unittest.TestCase):
    def test_parse_lsblk(self):
        sys.path.insert(0, str(ROOT / "install"))
        import ventoy_sticks as vs

        s = vs.parse_lsblk(LSBLK)
        self.assertEqual(
            [x["path"] for x in s], ["/run/media/u/Ventoy", "dev:/dev/sdc1"]
        )  # the system disk has no VTOYEFI; VTOYEFI itself is never listed
        self.assertEqual((s[0]["mounted"], s[0]["model"], s[1]["mounted"]), (True, "DataTraveler 3.0", False))
        self.assertIn("not mounted", vs.describe(s[1]))
        self.assertEqual(vs.parse_lsblk("not json"), [])


def ventoy_class(rules, name):
    """What Ventoy does with menu_class: the first rule whose key is a (case-sensitive) substring of the file name wins."""
    return next((r["class"] for r in rules if r["key"] in name), None)


@unittest.skipUnless((PKG / "res").is_dir(), "no built package")
class Dynamic(unittest.TestCase):
    def test_rules(self):
        classes = json.loads((PKG / "classes.json").read_text())
        titles = json.loads((PKG / "titles.json").read_text())
        rules = dynamic_rules(classes, titles)
        self.assertGreater(len(rules), 400)
        self.assertTrue(all(3 <= len(r["key"]) <= 30 for r in rules))
        for name, cls in (
            ("Fedora-Workstation-Live-x86_64-44-1.7.iso", "mg_fedora"),
            ("FEDORA-44.iso", "mg_fedora"),
            ("ubuntu-24.04.1-desktop-amd64.iso", "mg_ubuntu"),
            ("kubuntu-24.04.iso", "mg_kubuntu"),
            ("archlinux-2026.11.01-x86_64.iso", "mg_arch"),
            ("linuxmint-22-cinnamon-64bit.iso", "mg_linuxmint"),
            ("EndeavourOS_Mercury-2026.iso", "mg_endeavouros"),
            ("openSUSE-Tumbleweed-DVD-x86_64-Current.iso", "mg_opensuse"),
            ("Win11_24H2_English_x64.iso", "mg_windows11"),
            ("Win10_22H2_x64.iso", "mg_windows10"),
            ("debian-live-13.0-amd64-gnome.iso", "mg_debian"),
            ("gparted-live-1.6.iso", None),
        ):
            self.assertEqual(ventoy_class(rules, name), cls, name)


@unittest.skipUnless((PKG / "res").is_dir(), "no built package")
class RealNames(unittest.TestCase):
    def test_iso_names(self):
        classes = json.loads((PKG / "classes.json").read_text())
        titles = json.loads((PKG / "titles.json").read_text())
        rules = dynamic_rules(classes, titles)
        bad = []
        rows = [
            l.split("\t")
            for l in (ROOT / "tests/iso_names.txt").read_text().splitlines()
            if l and not l.startswith("#")
        ]
        for name, key in rows:
            c = ventoy_class(rules, name)
            got = c[3:] if c else "iso"
            if got != key:
                bad.append((name, key, got))
        self.assertGreater(len(rows), 100)
        self.assertEqual(bad, [])


@unittest.skipUnless((PKG / "res").is_dir() and (PKG / "res/1920x1080").is_dir(), "no built 1920x1080 package")
class DynamicStick(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "ventoy").mkdir()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def run_tool(self, style):
        (self.d / "ventoy/material-grub.conf").write_text(f"STYLE={style}\n")
        subprocess.run(
            [sys.executable, str(TOOL), str(self.d), "--pkg", str(PKG), "--res", "1920x1080"],
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads((self.d / "ventoy/ventoy.json").read_text()), self.d / "ventoy/themes/material_1920x1080"

    def test_every_class_has_an_icon_and_no_file_is_needed(
        self,
    ):  # a stick with NO ISO at all: the theme must already cover every class a rule or a Ventoy menu can produce
        for style in ("full", "list"):
            j, th = self.run_tool(style)
            need = {r["class"] for r in j["menu_class"]} | {
                "vtoyiso",
                "vtoydir",
                "vtoyret",
                "F5tool",
                "F4boot",
                "debug_reboot",
                "debug_halt",
                "debug_efisetup",
                "boot_windows",
                "second_normal",
                "second_grub2",
                "second_wimboot",
                "second_memdisk",
                "second_checksum",
                "second_return",
                "mg_pnlug",
            }  # second_*: Ventoy's boot-mode menu
            for c in need:
                self.assertTrue((th / "icons" / f"{c}.png").exists(), (style, c))
            th_w, th_h = 1920, 1080
            txt = (th / "theme.txt").read_text()
            self.assertIn(
                "mgrow_*.png", txt
            )  # every style has GRUB's own list; in rail / clean it lies below the scene
            self.assertTrue((th / "mgsel_c.png").exists())
            self.assertEqual(
                "mg:filename" in txt, style != "list", style
            )  # full screen: the file name pill under the title
            if style != "list":
                from PIL import Image as I

                self.assertEqual(
                    I.open(th / "icons/mg_fedora.png")
                    .convert("RGBA")
                    .getpixel((th_w // 2, round(th_h * 0.68) + 36))[3],
                    0,
                    "hole for the file-name pill in the ISO scene",
                )
                self.assertEqual(
                    I.open(th / "icons/second_normal.png").convert("RGBA").getpixel((int(th_w * 0.47) + 300, 148))[3],
                    0,
                    "hole at the first row of a menu scene",
                )
            self.assertEqual(
                [r["class"] for r in j["menu_class"][:32]], ["mg_pnlug"] * 32, "PNLug in any letter case comes first"
            )
            self.assertEqual(len({r["key"] for r in j["menu_class"][:32]}), 32)
            self.assertIn("PnLuG", {r["key"] for r in j["menu_class"][:32]})
            logo = Image.open(th / "machine-logo.png").convert("RGBA")
            px = [logo.getpixel((x, y)) for x in range(logo.width) for y in range(logo.height)]
            self.assertTrue(
                any(a > 200 and b > r + 40 for r, g, b, a in px), "the real Ventoy logo is blue, not a dark V"
            )


@unittest.skipUnless((PKG / "res").is_dir() and (PKG / "res/1920x1080").is_dir(), "no built 1920x1080 package")
class DamagedJson(unittest.TestCase):
    """A ventoy.json that is not valid JSON (a tail left over from an interrupted write, two objects, hand-typed text) must never stop the installer."""

    DOC = {"control": [{"VTOY_DEFAULT_MENU_MODE": "1"}], "menu_class": [{"key": "mine", "class": "x"}]}

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.p = self.d / "ventoy.json"

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def load(self, text):
        self.p.write_text(text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            data = load_json(self.p)
        return data, out.getvalue(), sorted(self.d.glob("ventoy.json.damaged-*"))

    def test_normal_file_is_untouched(self):
        data, out, baks = self.load(json.dumps(self.DOC, indent=1))
        self.assertEqual(data, self.DOC)
        self.assertEqual((out, baks), ("", []))

    def test_missing_and_empty_are_empty(self):
        self.assertEqual(load_json(self.p), {})
        for text in ("", "  \n"):
            data, out, baks = self.load(text)
            self.assertEqual((data, out, baks), ({}, "", []))

    def test_stray_closing_braces_after_the_document(self):
        # the user's real file: Ventoy's documentation example with a stray `}` at the end (Ventoy's own parser accepts it)
        doc = {
            "control": [{"VTOY_DEFAULT_MENU_MODE": "1"}, {"VTOY_FILT_DOT_UNDERSCORE_FILE": "1"}],
            "theme": {"file": "/ventoy/themes/old/theme.txt", "gfxmode": "1920x1080"},
            "menu_alias": [{"image": "/ISO/win10.iso", "alias": "我的 Windows 10 系统"}],
            "menu_class": [{"key": "Win", "class": "windows"}],
        }
        damaged = json.dumps(doc, indent=4, ensure_ascii=False) + "\n\n\n    \n    }\n\n\n}\n"
        data, out, baks = self.load(damaged)
        self.assertEqual(data, doc)
        self.assertEqual(baks[0].read_text(), damaged)
        self.assertIn("ignored", out)
        self.assertIn("trailing characters", out)
        self.assertEqual(out.count("\n"), 1)

    def test_fixture_with_a_stray_brace(self):
        # tests/fixtures/ventoy-trailing-brace.json: a ventoy.json as a user reported it (Ventoy's documentation example with one `}` too many at the end).
        # Ventoy's own parser accepts it, strict JSON does not. Names and paths are made up.
        fx = ROOT / "tests/fixtures/ventoy-trailing-brace.json"
        with self.assertRaises(json.JSONDecodeError):
            json.loads(fx.read_text())
        data, out, baks = self.load(fx.read_text())
        self.assertEqual(data["menu_alias"][1]["alias"], "我的 Windows 10 系统")
        self.assertEqual(set(data), {"control", "theme", "menu_alias", "menu_class"})
        self.assertIn("ignored", out)

    def test_trailing_data_keeps_the_first_document_and_a_backup(self):
        whole = json.dumps(self.DOC, indent=1) + "\n"
        damaged = whole + whole[len(whole) // 2 :]  # a shorter document written over a longer one leaves its tail
        data, out, baks = self.load(damaged)
        self.assertEqual(data, self.DOC)
        self.assertEqual(len(baks), 1)
        self.assertEqual(baks[0].read_text(), damaged)
        self.assertEqual(out.count("\n"), 1)
        self.assertIn("extra data", out)
        self.assertIn(str(baks[0]), out)

    def test_second_concatenated_object(self):
        damaged = json.dumps(self.DOC) + "\n" + json.dumps({"theme": {"file": "/a"}})
        data, out, baks = self.load(damaged)
        self.assertEqual(data, self.DOC)
        self.assertEqual(baks[0].read_text(), damaged)

    def test_garbage_is_backed_up_and_treated_as_empty(self):
        data, out, baks = self.load("this is not json {")
        self.assertEqual(data, {})
        self.assertEqual(baks[0].read_text(), "this is not json {")
        self.assertIn("could not be read", out)
        self.assertEqual(out.count("\n"), 1)

    def test_binary_garbage_does_not_raise(self):
        self.p.write_bytes(b"\xff\xfe\x00\x80")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(load_json(self.p), {})
        self.assertEqual(len(list(self.d.glob("ventoy.json.damaged-*"))), 1)

    def test_not_an_object_is_backed_up(self):
        data, out, baks = self.load("[1, 2]")
        self.assertEqual(data, {})
        self.assertEqual(len(baks), 1)

    def test_backups_never_overwrite_each_other(self):
        for _ in range(3):
            self.load("garbage")
        self.assertEqual(len(list(self.d.glob("ventoy.json.damaged-*"))), 3)


class AtomicWrite(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.p = self.d / "ventoy.json"

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_shorter_replaces_longer_completely(self):
        save_json(self.p, {"a": "x" * 5000})
        save_json(self.p, {"a": 1})
        self.assertEqual(json.loads(self.p.read_text()), {"a": 1})
        self.assertEqual(os.listdir(self.d), ["ventoy.json"])  # no temp file left behind

    def test_the_target_is_replaced_not_rewritten_in_place(self):
        self.p.write_text("old")
        inode = self.p.stat().st_ino
        write_atomic(self.p, "new")
        self.assertNotEqual(self.p.stat().st_ino, inode)

    def test_a_failure_leaves_the_old_file_and_no_temp_file(self):
        self.p.write_text("old")
        real = os.replace

        def boom(*a):
            raise OSError("disk full")

        os.replace = boom
        try:
            with self.assertRaises(OSError):
                write_atomic(self.p, "new")
        finally:
            os.replace = real
        self.assertEqual(self.p.read_text(), "old")
        self.assertEqual(os.listdir(self.d), ["ventoy.json"])

    def test_the_mode_of_the_old_file_is_kept(self):
        self.p.write_text("old")
        os.chmod(self.p, 0o640)
        write_atomic(self.p, "new")
        self.assertEqual(self.p.stat().st_mode & 0o777, 0o640)


class Stick(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "ventoy").mkdir()
        (self.d / "ISO").mkdir()
        for n in ("Fedora-44.iso", "ubuntu-24.04.iso", "Win11_x64.iso"):
            (self.d / "ISO" / n).write_bytes(b"")
        self.vj = self.d / "ventoy/ventoy.json"
        self.vj.write_text(
            json.dumps({"control": [{"VTOY_DEFAULT_MENU_MODE": "1"}], "menu_class": [{"key": "mine", "class": "x"}]})
        )

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def run_tool(self, *a, res="1920x1080"):
        (self.d / "ventoy/material-grub.conf").write_text("MODE=snapshot\n")
        return subprocess.run(
            [sys.executable, str(TOOL), str(self.d), "--pkg", str(PKG), "--res", res, *a],
            capture_output=True,
            text=True,
            check=True,
        )

    def test_damaged_ventoy_json_does_not_stop_the_install(self):
        whole = self.vj.read_text()
        self.vj.write_text(whole + "\n\n    }\n\n}\n")
        r = self.run_tool()
        self.assertIn("extra data", r.stdout)
        self.assertEqual(len(list((self.d / "ventoy").glob("ventoy.json.damaged-*"))), 1)
        j = json.loads(self.vj.read_text())
        self.assertEqual(j["control"], [{"VTOY_DEFAULT_MENU_MODE": "1"}])
        self.assertEqual(j["menu_class"][0], {"key": "mine", "class": "x"})
        self.assertIn("theme", j)

    USER_THEME = {"file": "/ventoy/mytheme/theme.txt", "gfxmode": "1024x768", "display_mode": "GUI"}

    def with_user_theme(self):
        j = json.loads(self.vj.read_text())
        j["theme"] = dict(self.USER_THEME)
        self.vj.write_text(json.dumps(j))
        return j

    def test_uninstall_restores_the_users_theme(self):
        orig = self.with_user_theme()
        self.run_tool()
        self.assertNotEqual(json.loads(self.vj.read_text())["theme"]["file"], self.USER_THEME["file"])
        state = json.loads((self.d / "ventoy/material-grub-state.json").read_text())
        self.assertEqual(state["prev_theme"], self.USER_THEME)
        self.run_tool()  # a second install keeps it
        self.assertEqual(
            json.loads((self.d / "ventoy/material-grub-state.json").read_text())["prev_theme"], self.USER_THEME
        )
        self.run_tool("--uninstall")
        self.assertEqual(json.loads(self.vj.read_text()), orig)

    def test_state_of_an_older_version_does_not_restore_our_own_theme(self):
        orig = json.loads(self.vj.read_text())  # no theme of the user's
        self.run_tool()
        sp = self.d / "ventoy/material-grub-state.json"
        state = json.loads(sp.read_text())
        state["prev_theme"] = json.loads(self.vj.read_text())["theme"]  # what the old bug stored: the tool's own theme
        sp.write_text(json.dumps(state))
        self.run_tool()  # re-install over it
        self.assertIsNone(json.loads(sp.read_text())["prev_theme"])
        state["prev_theme"] = json.loads(self.vj.read_text())["theme"]
        sp.write_text(json.dumps(state))
        self.run_tool("--uninstall")
        self.assertEqual(json.loads(self.vj.read_text()), orig)  # the theme key is removed, not set to ours

    def test_unreadable_ventoy_json_fails_cleanly_and_writes_nothing(self):
        self.vj.unlink()
        self.vj.mkdir()  # cannot be read as a file, and works as root too
        r = subprocess.run(
            [sys.executable, str(TOOL), str(self.d), "--pkg", str(PKG), "--res", "1920x1080"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(r.stderr.count("\n"), 1)
        self.assertIn("error: cannot read", r.stderr)
        self.assertFalse((self.d / "ventoy/themes").exists())
        self.assertFalse((self.d / "ventoy/material-grub-state.json").exists())

    @unittest.skipIf(
        hasattr(os, "geteuid") and os.geteuid() == 0, "root reads any file: the permission case needs a non-root user"
    )
    def test_ventoy_json_without_read_permission_fails_cleanly(self):
        self.vj.chmod(0)
        try:
            r = subprocess.run(
                [sys.executable, str(TOOL), str(self.d), "--pkg", str(PKG), "--res", "1920x1080"],
                capture_output=True,
                text=True,
            )
        finally:
            self.vj.chmod(0o644)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("error: cannot read", r.stderr)
        self.assertFalse((self.d / "ventoy/themes").exists())

    def test_a_size_named_twice_is_themed_once(self):
        r = self.run_tool(res="1920x1080,1280x720,1920x1080")
        self.assertIn("resolutions 1920x1080, 1280x720\n", r.stdout)
        files = json.loads(self.vj.read_text())["theme"]["file"]
        self.assertEqual(files, sorted(set(files), key=files.index))

    def test_exact_size_for_an_unusual_screen(self):
        self.run_tool(res="1366x768,1920x1080")
        j = json.loads(self.vj.read_text())
        theme = self.d / "ventoy/themes/material_1366x768/theme.txt"
        self.assertTrue(theme.exists())
        self.assertIn("50%", theme.read_text())  # centred, so a near-miss mode does not push it into a corner
        self.assertTrue((self.d / "ventoy/themes/material_1920x1080/theme.txt").exists())
        self.assertIn("1366x768", j["theme"]["gfxmode"])
        self.run_tool("--uninstall", res="1366x768,1920x1080")
        self.assertFalse((self.d / "ventoy/themes/material_1366x768").exists())

    def test_a_logo_of_your_own_is_the_cookies_logo_on_the_stick(self):
        """LOGO_FILE in the stick's conf and ventoy/material-grub-logo.png: that picture (as LOGO_STYLE says) instead of the Ventoy logo; a broken one leaves the Ventoy logo."""
        from PIL import Image

        def logo_pixels(extra):
            (self.d / "ventoy/material-grub.conf").write_text("MODE=snapshot\n" + extra)
            subprocess.run(
                [sys.executable, str(TOOL), str(self.d), "--pkg", str(PKG), "--res", "1920x1080"],
                capture_output=True,
                text=True,
                check=True,
            )
            im = Image.open(self.d / "ventoy/themes/material_1920x1080/machine-logo.png").convert("RGBA")
            return [im.getpixel((x, y)) for x in range(0, im.width, 3) for y in range(0, im.height, 3)]

        red = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
        red.paste((220, 30, 30, 255), (20, 10, 180, 90))
        red.save(self.d / "ventoy/material-grub-logo.png")
        own = "LOGO_FILE=/var/lib/material-boot/logo.png\n"
        col = logo_pixels(own + "LOGO_STYLE=colour\n")
        self.assertTrue(any(a > 200 and r > 180 and b < 80 for r, g, b, a in col), "your picture, in colour")
        sil = logo_pixels(own)
        self.assertTrue(
            any(a > 200 for r, g, b, a in sil) and not any(a > 200 and r > 100 for r, g, b, a in sil),
            "as a dark silhouette",
        )
        ventoy = logo_pixels("")
        self.assertTrue(
            any(a > 200 and b > r + 40 for r, g, b, a in ventoy), "without LOGO_FILE the blue Ventoy logo stays"
        )
        (self.d / "ventoy/material-grub-logo.png").write_bytes(b"not a picture")
        self.assertTrue(
            any(a > 200 and b > r + 40 for r, g, b, a in logo_pixels(own)), "a broken file leaves the Ventoy logo"
        )

    def test_basic_theme(self):
        self.run_tool(res="basic")
        j = json.loads(self.vj.read_text())
        self.assertEqual(j["theme"]["gfxmode"], "auto")
        text = (self.d / "ventoy/themes").rglob("theme.txt")
        for t in text:
            self.assertNotIn("desktop-image", t.read_text())
        self.assertEqual(j.get("menu_class", [{}])[0], {"key": "mine", "class": "x"})

    def test_install_rerun_uninstall(self):
        orig = json.loads(self.vj.read_text())
        self.run_tool()
        self.run_tool()  # twice: idempotent
        j = json.loads(self.vj.read_text())
        self.assertEqual(j["control"], orig["control"])
        self.assertEqual(
            j["menu_class"][0], {"key": "mine", "class": "x"}
        )  # the user's settings and rules survive, theirs first
        self.assertEqual(len(j["menu_class"]), 1 + 32 + 3)
        self.assertEqual(j["theme"]["gfxmode"], "1920x1080")
        icons = self.d / "ventoy/themes/material_1920x1080/icons"
        for m in j["menu_class"][1:]:
            self.assertTrue((icons / f"{m['class']}.png").exists(), m)
        self.assertTrue((self.d / "ventoy/ventoy.json.material-grub.bak").exists())
        self.run_tool("--uninstall")
        self.assertEqual(json.loads(self.vj.read_text()), orig)
        self.assertFalse((self.d / "ventoy/themes/material_1920x1080").exists())


class SchemeConf(unittest.TestCase):
    def test_conf_scheme_reads_only_a_valid_line(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "c.conf"
            self.assertIsNone(conf_scheme(f))  # no file
            for text, want in (
                ("STYLE=list\n", None),  # absent: the package's own scheme stays
                ("SCHEME=light\n", "light"),
                ('SCHEME="Dark" # x\n', "dark"),
                ("SCHEME=sepia\n", None),
                ("SCHEME=dark\nSCHEME=light\n", "light"),  # last one wins, like load_conf
                ("# SCHEME=light\n", None),
            ):
                f.write_text(text)
                self.assertEqual(conf_scheme(f), want, text)


@unittest.skipUnless((PKG / "res").is_dir(), "no built package")
class Scheme(unittest.TestCase):
    """The Ventoy tool honours SCHEME in the stick's conf (and --scheme, which wins) whichever scheme the package was built with."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "ventoy").mkdir()
        (self.d / "ubuntu-24.04.iso").write_bytes(b"")
        self.built = (PKG / "scheme.txt").read_text().strip() if (PKG / "scheme.txt").exists() else "dark"
        self.other = "dark" if self.built == "light" else "light"

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def run_tool(self, conf, *a, res="1920x1080", ok=True):
        (self.d / "ventoy/material-grub.conf").write_text("MODE=snapshot\n" + conf)
        r = subprocess.run(
            [sys.executable, str(TOOL), str(self.d), "--pkg", str(PKG), "--res", res, *a],
            capture_output=True,
            text=True,
        )
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def theme(self, res="1920x1080"):
        return self.d / "ventoy/themes" / f"material_{res}"

    def desktop(self, res="1920x1080"):
        import re

        return re.search(r'desktop-color: "(#[0-9A-Fa-f]{6})"', (self.theme(res) / "theme.txt").read_text())[1]

    def assertScheme(self, scheme, res="1920x1080"):
        import mgtheme

        light = scheme == "light"
        d, track, fill, *_ = mgtheme.colours(light)
        self.assertEqual(self.desktop(res).upper(), d.upper())
        px = Image.open(self.theme(res) / "bar_c.png").convert("RGB").getpixel((0, 0))
        self.assertEqual("#{:02X}{:02X}{:02X}".format(*px), track.upper())
        px = Image.open(self.theme(res) / "hl_c.png").convert("RGB").getpixel((0, 0))
        self.assertEqual("#{:02X}{:02X}{:02X}".format(*px), fill.upper())

    def lum(self, name="mg_ubuntu"):
        from PIL import ImageStat

        return ImageStat.Stat(Image.open(self.theme() / "icons" / f"{name}.png").convert("L")).mean[0]

    def test_absent_scheme_is_the_packages(self):
        r = self.run_tool("STYLE=list\n")
        self.assertNotIn("drawn here", r.stdout)
        self.assertNotIn("scheme", r.stdout)  # the summary line is what it always was
        self.assertScheme(self.built)

    def test_conf_scheme_other_than_the_packages_is_drawn_here(self):
        r = self.run_tool(f"STYLE=list\nSCHEME={self.other}\n")
        self.assertIn("drawn here", r.stdout)
        self.assertScheme(self.other)
        self.assertEqual(self.lum() > 128, self.other == "light", self.lum())

    def test_conf_scheme_the_packages_is_not_redrawn(self):
        r = self.run_tool(f"STYLE=list\nSCHEME={self.built}\n")
        self.assertNotIn("drawn here", r.stdout)
        self.assertScheme(self.built)
        self.assertEqual(self.lum() > 128, self.built == "light")

    def test_flag_beats_conf(self):
        r = self.run_tool(f"STYLE=list\nSCHEME={self.built}\n", "--scheme", self.other)
        self.assertIn("drawn here", r.stdout)
        self.assertScheme(self.other)
        self.run_tool(f"STYLE=list\nSCHEME={self.other}\n", "--scheme", self.built)
        self.assertScheme(self.built)

    def test_bad_flag(self):
        r = self.run_tool("STYLE=list\n", "--scheme", "sepia", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--scheme must be dark or light", r.stderr)

    def test_full_style_other_scheme(self):
        self.run_tool(f"STYLE=full\nSCHEME={self.other}\n")
        self.assertScheme(self.other)
        self.assertEqual(self.lum("mg_ubuntu") > 128, self.other == "light")
        for n in ("mgrow_c.png", "mgsel_c.png"):
            self.assertTrue((self.theme() / n).exists())

    def test_unusual_size_and_basic_theme_follow_it_too(self):
        self.run_tool(f"STYLE=list\nSCHEME={self.other}\n", res="1366x768,basic")
        self.assertScheme(self.other, "1366x768")
        self.assertScheme(self.other, "basic")

    def test_the_other_schemes_palette_comes_from_the_same_seeds(self):
        import mgpalette

        self.run_tool(f"STYLE=list\nSCHEME={self.other}\n")
        seed = json.loads((PKG / "palettes.json").read_text())["ubuntu"]["seed"]
        want = mgpalette.scheme(seed, self.other == "dark")["primary"].lstrip("#").upper()
        px = Image.open(self.theme() / "icons/mg_ubuntu.png").convert("RGB")
        found = {"{:02X}{:02X}{:02X}".format(*c) for _, c in px.getcolors(px.width * px.height)}
        self.assertIn(want, found)


class Custom(unittest.TestCase):
    """overrides on the stick (ventoy/material-grub-overrides.json): per-file colour / icon / name, the single seed, and a clean uninstall."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "ventoy").mkdir()
        (self.d / "ISO").mkdir()
        for n in ("Fedora-Workstation-44.iso", "ubuntu-24.04.iso"):
            (self.d / "ISO" / n).write_bytes(b"")
        self.vj = self.d / "ventoy/ventoy.json"
        self.vj.write_text(json.dumps({"menu_alias": [{"image": "/ISO/mine.iso", "alias": "Mine"}]}))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def run_tool(self, conf, ov=None, *a):
        (self.d / "ventoy/material-grub.conf").write_text(conf)
        if ov is not None:
            (self.d / "ventoy/material-grub-overrides.json").write_text(json.dumps(ov))
        r = subprocess.run(
            [sys.executable, str(TOOL), str(self.d), "--pkg", str(PKG), "--res", "1920x1080", *a],
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout, json.loads(self.vj.read_text())

    def check(self, conf):
        orig_alias = json.loads(self.vj.read_text())["menu_alias"]
        ov = {"entries": [{"match": {"title": "Fedora"}, "name": "Work laptop", "color": "#E95420"}]}
        out, j = self.run_tool(conf, ov)
        first = j["menu_class"][0]
        self.assertTrue(first["class"].startswith("mgu_"), first)
        self.assertIn(first["key"], "Fedora-Workstation-44.iso")
        icons = self.d / "ventoy/themes/material_1920x1080/icons"
        self.assertTrue((icons / f"{first['class']}.png").exists())
        self.assertIn({"image": "/ISO/Fedora-Workstation-44.iso", "alias": "Work laptop"}, j["menu_alias"])
        self.assertEqual(j["menu_alias"][0], orig_alias[0])  # the user's alias stays first
        for m in j["menu_class"]:
            self.assertTrue((icons / f"{m['class']}.png").exists(), m)
        self.run_tool(conf, ov, "--uninstall")
        self.assertEqual(json.loads(self.vj.read_text())["menu_alias"], orig_alias)
        self.assertNotIn("menu_class", json.loads(self.vj.read_text()))

    def test_dynamic_list(self):
        self.check("STYLE=list\n")

    def test_dynamic_full(self):
        self.check("STYLE=full\n")

    def test_snapshot_list(self):
        self.check("MODE=snapshot\nSTYLE=list\n")

    def test_single_seed_and_user_picture(self):
        from PIL import Image

        (self.d / "ventoy/material-grub-icons").mkdir()
        Image.new("RGBA", (64, 64), (20, 160, 20, 255)).save(self.d / "ventoy/material-grub-icons/logo.png")
        ov = {
            "seed": {"mode": "single", "color": "#7E57C2"},
            "entries": [{"match": {"title": "ubuntu"}, "icon": "file:logo.png"}],
        }
        out, j = self.run_tool("STYLE=list\n", ov)
        self.assertEqual(j["menu_class"][0]["class"][:4], "mgu_")
        self.assertNotIn("cannot read", out)

    def test_bad_overrides_are_ignored_with_a_message(self):
        out, j = self.run_tool("STYLE=list\n", {"seed": {"mode": "rainbow"}})
        self.assertIn("overrides:", out)
        self.assertFalse(any(m["class"].startswith("mgu_") for m in j["menu_class"]))


if __name__ == "__main__":
    unittest.main()
