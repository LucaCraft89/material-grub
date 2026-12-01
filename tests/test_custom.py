"""overrides.json through material-grub-scenes: custom colour, name, icon, single seed, and a broken file falling back. Needs a built package + Pillow.
usage: python3 tests/test_custom.py"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "dist/material-grub"
BIN = ROOT / "install/bin"
sys.path.insert(0, str(BIN))
ENTRIES = [
    {
        "class": "mg_aaaaaaaaaa",
        "key": "fedora",
        "kind": "kernel",
        "level": "top",
        "title": "Fedora Linux 6.1",
        "kver": "6.1",
    },
    {"class": "mg_bbbbbbbbbb", "key": "windows11", "kind": "plain", "level": "top", "title": "Windows Boot Manager"},
    {"class": "mg_cccccccccc", "key": "ubuntu", "kind": "kernel", "level": "top", "title": "Ubuntu"},
]


def rgb(h):
    return tuple(int(h[i : i + 2], 16) for i in (1, 3, 5))


@unittest.skipUnless((PKG / "subtitles.json").is_file(), "no built package with subtitles.json")
class Custom(unittest.TestCase):
    def setUp(self):
        from PIL import Image

        self.Image = Image
        self.d = Path(tempfile.mkdtemp())
        self.theme = self.d / "theme"
        subprocess.run(
            [sys.executable, BIN / "material-grub-assemble", "--mode", "1920x1080", "--pkg", PKG, "--out", self.theme],
            check=True,
            capture_output=True,
        )
        self.state = self.d / "state/entries.json"
        self.state.parent.mkdir()
        self.state.write_text(json.dumps(ENTRIES))
        self.state.with_name("menu.json").write_text(
            json.dumps([{"level": "top", "items": [e["class"] for e in ENTRIES]}])
        )
        (self.d / "mg.conf").write_text("STYLE=rail\n")
        self.ov = self.d / "etc/overrides.json"
        self.ov.parent.mkdir()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def bake(self, ov=None, raw=None, style="rail"):
        (self.d / "mg.conf").write_text(f"STYLE={style}\n")
        if ov is not None:
            self.ov.write_text(json.dumps(ov))
        if raw is not None:
            self.ov.write_text(raw)
        env = dict(os.environ, MATERIAL_CONF=str(self.d / "mg.conf"), MATERIAL_OVERRIDES=str(self.ov))
        r = subprocess.run(
            [sys.executable, BIN / "material-grub-scenes", "--theme", self.theme, "--pkg", PKG, "--state", self.state],
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def scene(self, cls):
        return self.Image.open(self.theme / "icons" / f"{cls}.png").convert("RGB")

    def test_custom_colour_only_changes_that_entry(self):
        import mgpalette

        self.bake()
        base_f, base_u = self.scene("mg_aaaaaaaaaa"), self.scene("mg_cccccccccc")
        self.bake({"entries": [{"match": {"key": "fedora"}, "color": "#E95420"}]})
        f, u = self.scene("mg_aaaaaaaaaa"), self.scene("mg_cccccccccc")
        self.assertEqual(u.tobytes(), base_u.tobytes())
        self.assertNotEqual(f.tobytes(), base_f.tobytes())
        self.assertEqual(f.getpixel((f.width - 3, 3)), rgb(mgpalette.scheme("#E95420", True)["surface"]))

    def test_single_seed_recolours_everything(self):
        import mgpalette

        out = self.bake({"seed": {"mode": "single", "color": "#7E57C2"}})
        want = rgb(mgpalette.scheme("#7E57C2", True)["surface"])
        for cls in ("mg_aaaaaaaaaa", "mg_cccccccccc"):
            im = self.scene(cls)
            self.assertEqual(im.getpixel((im.width - 3, 3)), want, cls)
        self.assertIn("entry scenes", out)

    def test_custom_name_gives_a_plain_entry_its_own_scene(self):
        self.bake()
        base = self.scene("windows11")  # the shared class scene a plain entry uses
        self.assertFalse((self.theme / "icons/mg_bbbbbbbbbb.png").exists())
        self.bake({"entries": [{"match": {"title": "windows"}, "name": "Work PC"}]})
        self.assertNotEqual(self.scene("mg_bbbbbbbbbb").tobytes(), base.tobytes())  # now it has its own scene

    def test_user_icon_png(self):
        self.bake()
        base = self.scene("mg_cccccccccc")
        icons = self.ov.parent / "icons"
        icons.mkdir()
        self.Image.new("RGBA", (64, 64), (200, 30, 30, 255)).save(icons / "mine.png")
        self.bake({"entries": [{"match": {"key": "ubuntu"}, "icon": "file:mine.png"}]})
        self.assertNotEqual(self.scene("mg_cccccccccc").tobytes(), base.tobytes())

    def test_a_distro_wide_name_does_not_rename_advanced_options(self):
        import mgcustom
        import mgoverrides
        import mgscenes

        ov, _, _ = mgoverrides.validate({"entries": [{"match": {"key": "fedora"}, "name": "Work laptop"}]})
        ents = [
            {"class": "mg_1", "key": "fedora", "kind": "kernel", "level": "top", "title": "Fedora"},
            {
                "class": "mg_2",
                "key": "fedora",
                "kind": "advanced",
                "level": "top",
                "title": "Advanced options for Fedora",
            },
            {"class": "mg_3", "key": "fedora", "kind": "rescue", "level": "top", "title": "Fedora rescue"},
        ]
        R = mgscenes.Renderer(PKG, 1080)
        mgcustom.apply(R, ov, ents, PKG, "16x9", (1920, 1080), json.loads((PKG / "classes.json").read_text()))
        self.assertEqual([R.title_for(e) for e in ents], ["Work laptop", "Advanced", "Rescue"])
        ov, _, _ = mgoverrides.validate({"entries": [{"match": {"class": "mg_2"}, "name": "More kernels"}]})
        ents2 = [dict(e, key="fedora") for e in ents]
        mgcustom.apply(R, ov, ents2, PKG, "16x9", (1920, 1080), json.loads((PKG / "classes.json").read_text()))
        self.assertEqual(R.title_for(ents2[1]), "More kernels")  # asked for this very entry: it is renamed

    def test_unreadable_icon_keeps_default(self):
        self.bake()
        base = self.scene("mg_cccccccccc")
        out = self.bake({"entries": [{"match": {"key": "ubuntu"}, "icon": "file:missing.png"}]})
        self.assertIn("cannot read the icon", out)
        self.assertEqual(self.scene("mg_cccccccccc").tobytes(), base.tobytes())

    def test_broken_overrides_fall_back_to_defaults(self):
        self.bake()
        base = self.scene("mg_aaaaaaaaaa").tobytes()
        out = self.bake(raw="{broken")
        self.assertIn("overrides:", out)
        self.assertEqual(self.scene("mg_aaaaaaaaaa").tobytes(), base)

    def test_machine_logo_falls_back_to_the_penguin(self):
        """No firmware logo (a VM, many desktops): the cookie gets the Linux penguin; with a real logo it is that one."""
        for src in ("/nonexistent/bgrt",):
            out = self.d / "theme-nologo"
            subprocess.run(
                [sys.executable, BIN / "material-grub-assemble", "--mode", "1920x1080", "--pkg", PKG, "--out", out],
                check=True,
                capture_output=True,
                env=dict(os.environ, MG_BGRT_IMAGE=src),
            )
            logo = self.Image.open(out / "machine-logo.png")
            size = int((PKG / "res/1920x1080/logo_size").read_text())
            self.assertEqual(logo.size, (size, size))
            self.assertGreater(logo.convert("RGBA").getchannel("A").getbbox()[2], size // 3)
        bmp = self.d / "bgrt.bmp"
        im = self.Image.new("RGB", (80, 60), (255, 255, 255))
        im.paste((0, 0, 0), (20, 15, 60, 45))
        im.save(bmp, "BMP")
        out2 = self.d / "theme-logo"
        subprocess.run(
            [sys.executable, BIN / "material-grub-assemble", "--mode", "1920x1080", "--pkg", PKG, "--out", out2],
            check=True,
            capture_output=True,
            env=dict(os.environ, MG_BGRT_IMAGE=str(bmp)),
        )
        penguin = self.Image.open(out / "machine-logo.png").convert("RGBA").tobytes()
        real = self.Image.open(out2 / "machine-logo.png").convert("RGBA").tobytes()
        self.assertNotEqual(real, penguin)

    @unittest.skipIf(os.geteuid() == 0, "the core ignores $MG_LOGO_FILE as root, by design: run as a normal user")
    def test_a_logo_of_your_own_is_the_cookies_logo(self):
        """LOGO_FILE names the logo the editor installed: it comes before the firmware's, drawn as LOGO_STYLE says; a broken file leaves the firmware's."""
        own = self.d / "own.png"
        im = self.Image.new("RGBA", (200, 100), (0, 0, 0, 0))
        im.paste((220, 30, 30, 255), (20, 10, 180, 90))
        im.save(own)
        conf = self.d / "own.conf"
        results = {}
        for name, text, src in (
            ("sil", "LOGO_FILE=/var/lib/material-boot/logo.png\n", own),
            ("col", "LOGO_FILE=/var/lib/material-boot/logo.png\nLOGO_STYLE=colour\n", own),
            ("none", "", own),
        ):
            conf.write_text(text)
            out = self.d / f"theme-own-{name}"
            subprocess.run(
                [sys.executable, BIN / "material-grub-assemble", "--mode", "1920x1080", "--pkg", PKG, "--out", out],
                check=True,
                capture_output=True,
                env=dict(os.environ, MG_BGRT_IMAGE="/nonexistent/bgrt", MATERIAL_CONF=str(conf), MG_LOGO_FILE=str(src)),
            )
            results[name] = self.Image.open(out / "machine-logo.png").convert("RGBA")
        size = int((PKG / "res/1920x1080/logo_size").read_text())
        for r in results.values():
            self.assertEqual(r.size, (size, size))
        red = lambda im: [p for p in (im.getpixel((size // 2, size // 2)),) if p[3] > 250]  # noqa: E731
        self.assertEqual(red(results["col"])[0][:3], (220, 30, 30), "full colour keeps the picture's colour")
        self.assertEqual(red(results["sil"])[0][:3], (0x14, 0x14, 0x18), "a silhouette is the dark ink")
        self.assertNotEqual(
            results["none"].tobytes(), results["sil"].tobytes(), "without LOGO_FILE the penguin is drawn"
        )
        # a broken file: the build goes on with the firmware's logo
        (self.d / "bad.png").write_bytes(b"not a picture")
        conf.write_text("LOGO_FILE=/var/lib/material-boot/logo.png\n")
        out = self.d / "theme-own-bad"
        subprocess.run(
            [sys.executable, BIN / "material-grub-assemble", "--mode", "1920x1080", "--pkg", PKG, "--out", out],
            check=True,
            capture_output=True,
            env=dict(
                os.environ,
                MG_BGRT_IMAGE="/nonexistent/bgrt",
                MATERIAL_CONF=str(conf),
                MG_LOGO_FILE=str(self.d / "bad.png"),
            ),
        )
        self.assertEqual(self.Image.open(out / "machine-logo.png").convert("RGBA").tobytes(), results["none"].tobytes())

    def test_other_styles_still_render(self):
        for style in ("clean", "list", "split"):
            self.bake({"entries": [{"match": {"key": "fedora"}, "color": "#2E7D32", "name": "Mine"}]}, style=style)
            self.assertEqual(self.scene("mg_aaaaaaaaaa").size, (1920, 1080), style)


if __name__ == "__main__":
    unittest.main()
