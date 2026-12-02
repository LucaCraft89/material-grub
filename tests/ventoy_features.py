#!/usr/bin/env python3
"""Real Ventoy 1.1.18 in QEMU + OVMF with the 0.7 customisations: per-image colour, icon and name (and the single-colour mode) on the stick, in both Ventoy styles and
both modes. Checks what Ventoy really draws.
usage: python3 tests/ventoy_features.py SCENARIO     SCENARIO: list-dynamic | full-dynamic | list-snapshot | single
Needs what tests/ventoy_smoke.py needs (qemu, OVMF, mtools, Pillow, dist/material-grub 1920x1080 dark, Ventoy cached or downloadable).
Screenshots: build/ventoy-feature-shots/."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "install/bin"))
import mgpalette  # noqa: E402
import ventoy_smoke as V  # noqa: E402

PKG = V.PKG
OUT = ROOT / "build/ventoy-feature-shots"
ISOS = (
    "Fedora-Workstation-Live-x86_64-44-1.7.iso",
    "ubuntu-24.04.1-desktop-amd64.iso",
    "Win11_24H2_English_x64.iso",
)  # Ventoy lists them in this order
dark = (PKG / "scheme.txt").read_text().strip() != "light"
pal = json.loads((PKG / "palettes.json").read_text())


def surf(seed):
    return V.hexc(mgpalette.scheme(seed, dark)["surface"])


def surface_of(img):
    return img.getpixel((img.width - 3, 3))  # the scene's own background, outside the cookie


def make_stage(work, style, mode):
    """A stick folder themed by the installer (no overrides yet)."""
    stage = work / "stage"
    shutil.rmtree(stage, ignore_errors=True)
    (stage / "ventoy").mkdir(parents=True)
    (stage / "ISO").mkdir()
    for n in ISOS:
        (stage / "ISO" / n).write_bytes(b"\0" * V.MIB)
    r = subprocess.run(
        [
            "sh",
            str(ROOT / "install.sh"),
            "--ventoy",
            str(stage),
            "--pkg",
            str(PKG),
            "--res",
            "1920x1080",
            "--style",
            style,
            "--mode",
            mode,
            "--scheme",
            "dark",
            "--yes",
            "--no-tui",
        ],
        capture_output=True,
        text=True,
    )
    if r.returncode:
        sys.exit("installer failed:\n" + r.stdout + r.stderr)
    return stage


def retheme(stage):
    """Re-run the Ventoy tool on the stick (what `material-grub ventoy` does) after the overrides changed."""
    r = subprocess.run(
        [sys.executable, str(PKG / "bin/material-grub-ventoy"), str(stage), "--pkg", str(PKG), "--res", "1920x1080"],
        capture_output=True,
        text=True,
    )
    if r.returncode:
        sys.exit("material-grub-ventoy failed:\n" + r.stdout + r.stderr)


def boot_stage(stage, work, n=3, name="stick"):
    img = work / f"{name}.img"
    img.unlink(missing_ok=True)
    V.make_stick(img)
    subprocess.run(["mcopy", "-s", "-i", f"{img}@@1M", *map(str, stage.iterdir()), "::/"], check=True)
    return V.boot(img, n)


def save(shots, scenario):
    OUT.mkdir(parents=True, exist_ok=True)
    for i, im in enumerate(shots):
        im.save(OUT / f"{scenario}-{i + 1}.png")


def row_region(img):
    W, H = img.size
    x0, y0, w, h = round(W * 0.47), round(110 * H / 1080), round(640 * H / 1080), round(76 * H / 1080)
    return img.crop((x0, y0, x0 + w, y0 + h))


def ink_pixels(img, color, side_hero):
    """How many pixels of the title band (the hero's name: left of the list in the list style, under the logo in the full-screen one) are in `color`."""
    W, H = img.size
    box = (
        (round(W * 0.04), round(640 * H / 1080), round(W * 0.46), round(820 * H / 1080))
        if side_hero
        else (round(W * 0.2), round(520 * H / 1080), round(W * 0.8), round(700 * H / 1080))
    )
    return sum(1 for px in img.crop(box).getdata() if all(abs(a - b) <= 14 for a, b in zip(px, color)))


def row1_text_width(img):
    """Width of the bright text in the first row of the baked list (snapshot list): the file name is long, a custom name is short."""
    box = (745, 415, 1250, 470)
    bg = img.getpixel((1262, 444))  # the row's own colour, right of the text
    xs = [
        x
        for x in range(box[2] - box[0])
        for y in range(box[3] - box[1])
        if sum(abs(a - b) for a, b in zip(img.getpixel((box[0] + x, box[1] + y)), bg)) > 150
    ]
    return (max(xs) - min(xs)) if xs else 0


def same_pixels(a, b):
    from PIL import ImageChops

    return ImageChops.difference(a, b).getbbox() is None


def custom_overrides(stage):
    from PIL import Image

    d = stage / "ventoy/material-grub-icons"
    d.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (96, 96), (30, 160, 30, 255)).save(d / "logo.png")
    (stage / "ventoy/material-grub-overrides.json").write_text(
        json.dumps(
            {
                "version": 1,
                "entries": [
                    {"match": {"title": "Fedora"}, "name": "Work laptop", "color": "#E95420", "icon": "file:logo.png"}
                ],
            }
        )
    )


def check_custom(scenario, stage, shots, baseline=None):
    fail = []
    want = surf("#E95420")
    if surface_of(shots[0]) != want:
        fail.append(f"Fedora should be drawn in the custom colour {want}, got {surface_of(shots[0])}")
    for i, key in ((1, "ubuntu"), (2, "windows11")):
        w = V.hexc(pal[key]["surface"])
        if surface_of(shots[i]) != w:
            fail.append(f"{ISOS[i]} should keep the {key} colour {w}, got {surface_of(shots[i])}")
    vj = json.loads((stage / "ventoy/ventoy.json").read_text())
    if not vj["menu_class"][0]["class"].startswith("mgu_"):
        fail.append("the customised file has no mgu_ rule first in menu_class")
    if {"image": f"/ISO/{ISOS[0]}", "alias": "Work laptop"} not in vj.get("menu_alias", []):
        fail.append("menu_alias for the renamed image is missing")
    ink = V.hexc(mgpalette.scheme("#E95420", dark)["primary"])
    if scenario != "list-snapshot" and ink_pixels(shots[0], ink, "list" in scenario) < 3000:
        fail.append("the custom name is not drawn in the custom colour on the scene (no title ink found)")
    if baseline is not None and ink_pixels(baseline, ink, "list" in scenario) > 200:
        fail.append("the baseline already had the custom colour")
    if scenario == "list-snapshot" and baseline is not None:
        a, b = row1_text_width(baseline), row1_text_width(shots[0])
        if not (a > 300 and 0 < b < a * 0.75):
            fail.append(
                f"the first row should show the short name 'Work laptop' instead of the file name (text width {b} vs {a})"
            )
    return fail


def run_scenario(name):
    work = Path(tempfile.mkdtemp())
    fail = []
    try:
        if name in ("list-dynamic", "full-dynamic", "list-snapshot"):
            style, mode = name.split("-")
            stage = make_stage(work, style, mode)
            base = boot_stage(stage, work, 1, "base")  # before: no overrides
            save(base, name + "-before")
            custom_overrides(stage)
            retheme(stage)
            shots = boot_stage(stage, work, 3)
            save(shots, name)
            fail += check_custom(name, stage, shots, base[0])
        elif name == "single":
            stage = make_stage(work, "list", "dynamic")
            (stage / "ventoy/material-grub-overrides.json").write_text(
                json.dumps({"version": 1, "seed": {"mode": "single", "color": "#7E57C2"}})
            )
            retheme(stage)
            shots = boot_stage(stage, work, 3)
            save(shots, name)
            want = surf("#7E57C2")
            for i, im in enumerate(shots):
                if surface_of(im) != want:
                    fail.append(f"{ISOS[i]}: the single-colour stick should be {want}, got {surface_of(im)}")
        else:
            sys.exit("unknown scenario " + name)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return fail


if __name__ == "__main__":
    for tool in ("qemu-system-x86_64", "mformat", "mcopy", "mdel"):
        if not shutil.which(tool):
            sys.exit(f"skipped: {tool} not found")
    if not V.OVMF:
        sys.exit("skipped: OVMF firmware not found")
    scenario = sys.argv[1] if len(sys.argv) > 1 else "list-dynamic"
    problems = run_scenario(scenario)
    if problems:
        sys.exit(f"VENTOY FEATURES FAILED ({scenario}):\n  " + "\n  ".join(problems))
    print(f"ventoy features ok ({scenario}): shots in {OUT}")
