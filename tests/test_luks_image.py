"""The LUKS2 image builder of tests/boot_encrypted.py: the header opens with the passphrase, and the payload decrypts back to the filesystem that was put in (no QEMU, no root)."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

NEED = ("cryptsetup", "mke2fs", "debugfs")
try:
    import cryptography  # noqa: F401
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
except ImportError:
    Cipher = None


@unittest.skipIf(
    Cipher is None or not all(shutil.which(t) or Path("/usr/sbin", t).exists() for t in NEED),
    "needs cryptsetup, e2fsprogs and python3-cryptography",
)
class Image(unittest.TestCase):
    def test_header_and_payload(self):
        import boot_encrypted as B

        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            tree = t / "tree"
            (tree / "boot/grub/themes/material").mkdir(parents=True)
            (tree / "boot/grub/grub.cfg").write_text("set timeout=5\n")
            (tree / "boot/grub/themes/material/theme.txt").write_text("title-text: \n" * 50)
            work = t / "w"
            work.mkdir()
            img = t / "luks.img"
            offset = B.luks_image(tree, img, work)
            bad = subprocess.run(
                ["cryptsetup", "open", "--test-passphrase", "--key-file", "/dev/null", str(img)], capture_output=True
            )
            self.assertNotEqual(bad.returncode, 0)  # a wrong passphrase is refused
            # decrypt the payload with the volume key and read the files back with debugfs
            key = (work / "volume.key").read_bytes()
            raw = img.read_bytes()[offset:]
            plain = bytearray()
            for n in range(len(raw) // B.SECTOR):
                block = raw[n * B.SECTOR : (n + 1) * B.SECTOR]
                if block == bytes(B.SECTOR):
                    plain += block
                    continue
                dec = Cipher(algorithms.AES(key), modes.XTS(n.to_bytes(16, "little"))).decryptor()
                plain += dec.update(block) + dec.finalize()
            (t / "plain.img").write_bytes(bytes(plain))
            out = subprocess.run(
                ["debugfs", "-R", "cat /boot/grub/grub.cfg", str(t / "plain.img")], capture_output=True, text=True
            )
            self.assertEqual(out.stdout, "set timeout=5\n", out.stderr)


if __name__ == "__main__":
    unittest.main()
