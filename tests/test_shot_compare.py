"""The golden-picture comparison: tolerant of small rendering noise, not of a changed look."""

import random
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shot_compare


def scene(bg=(20, 30, 40), panel=(200, 120, 40), x=300):
    im = Image.new("RGB", (960, 540), bg)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((x, 120, x + 400, 420), 40, fill=panel)
    for i in range(6):
        d.text((x + 30, 150 + i * 40), "Fedora Linux 44 (Workstation)", fill=(255, 255, 255))
    return im


class Compare(unittest.TestCase):
    def check(self, a, b):
        with tempfile.TemporaryDirectory() as t:
            pa, pb = Path(t) / "a.png", Path(t) / "b.png"
            a.save(pa)
            b.save(pb)
            return shot_compare.compare(pa, pb, Path(t) / "diff.png"), (Path(t) / "diff.png").exists()

    def test_same_picture_matches(self):
        self.assertEqual(self.check(scene(), scene()), (None, False))

    def test_noise_and_one_pixel_text_shifts_match(self):
        rnd = random.Random(1)
        noisy = scene()
        px = noisy.load()
        for _ in range(4000):
            x, y = rnd.randrange(960), rnd.randrange(540)
            px[x, y] = tuple(min(255, v + rnd.randrange(30)) for v in px[x, y])
        self.assertIsNone(self.check(scene(), noisy)[0])
        self.assertIsNone(self.check(scene(), scene(x=301))[0])

    def test_a_moved_panel_is_found(self):
        why, wrote = self.check(scene(), scene(x=500))
        self.assertIn("differs from the golden", why)
        self.assertTrue(wrote)

    def test_a_changed_palette_is_found(self):
        self.assertIn("differs", self.check(scene(), scene(bg=(240, 240, 235), panel=(60, 120, 200)))[0])

    def test_another_size_is_reported(self):
        self.assertIn("size", self.check(scene(), scene().resize((480, 270)))[0])


if __name__ == "__main__":
    unittest.main()
