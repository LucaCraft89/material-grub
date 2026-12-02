"""Compare a boot screenshot with its golden picture (tests/golden-shots/), tolerant of font rasterising but not of a changed look.

Both pictures are shrunk to 1/8 and blurred before they are compared, so a GRUB build that anti-aliases text a little differently (Fedora's, Debian's) passes, while a moved
panel, a changed palette, a missing icon or a different style does not. Limits (override with GOLDEN_MEAN / GOLDEN_SHARE): the mean difference in grey levels, and the
share of the shrunk picture that differs by more than 40 levels.
"""

import os
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter

MEAN = float(os.environ.get("GOLDEN_MEAN", "4.0"))
SHARE = float(os.environ.get("GOLDEN_SHARE", "0.03"))


def _small(im):
    im = im.convert("RGB")
    return im.resize((max(1, im.width // 8), max(1, im.height // 8)), Image.LANCZOS).filter(ImageFilter.GaussianBlur(1))


def measure(a, b):
    """(mean difference, share of pixels that differ by more than 40) of two same-sized pictures; None when the sizes differ."""
    if a.size != b.size:
        return None
    d = ImageChops.difference(_small(a), _small(b)).convert("L")
    h = d.histogram()
    n = d.width * d.height
    return sum(i * c for i, c in enumerate(h)) / n, sum(h[41:]) / n


def compare(shot, golden, diff_out=None):
    """None when the shot matches the golden, else a sentence that says how it differs. Writes shot | golden | difference to diff_out when given."""
    a, b = Image.open(shot).convert("RGB"), Image.open(golden).convert("RGB")
    m = measure(a, b)
    if m is None:
        return f"size {a.size} but the golden is {b.size}"
    mean, share = m
    if mean <= MEAN and share <= SHARE:
        return None
    if diff_out:
        w, h = a.width // 2, a.height // 2
        sheet = Image.new("RGB", (w * 3, h))
        sheet.paste(a.resize((w, h)), (0, 0))
        sheet.paste(b.resize((w, h)), (w, 0))
        sheet.paste(ImageChops.difference(a, b).point(lambda v: min(255, v * 4)).resize((w, h)), (2 * w, 0))
        Path(diff_out).parent.mkdir(parents=True, exist_ok=True)
        sheet.save(diff_out)
    return f"differs from the golden: mean {mean:.1f} (limit {MEAN}), {share * 100:.1f}% of the picture changed (limit {SHARE * 100:.0f}%)"
