"""Boot the theme from an encrypted /boot (LUKS2): GRUB asks for the passphrase on the console, unlocks the disk, and the themed menu must come up as it does from a plain disk.
usage: python3 tests/boot_encrypted.py [WxH] [dark|light] [rail|clean|list]
Needs: dist/material-grub (built for that resolution), qemu-system-x86_64, OVMF, grub-mkimage, cryptsetup, mke2fs (e2fsprogs), python3-cryptography, Pillow.
Env: BOOT_WAIT (firmware + GRUB until the passphrase prompt), UNLOCK_WAIT (typing the passphrase until the menu), KEY_WAIT. Raise them without KVM.

No root and no loop device: `cryptsetup luksFormat --volume-key-file` writes a LUKS2 header for a volume key chosen here, `mke2fs -d` fills an ext4 image from a directory, and the
image is encrypted sector by sector (aes-xts-plain64) with that key and put behind the header. cryptsetup then checks the passphrase and GRUB decrypts the rest at boot.

What it proves that a plain boot cannot: the theme (fonts, icons, scenes) is read through GRUB's cryptodisk, the paths the theme uses resolve on the unlocked disk, and the
picture is the same as the plain boot's (it is compared with the golden pictures of tests/boot_smoke.py).
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageStat

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import make_screenshots as M  # noqa: E402
import shot_compare  # noqa: E402

PASSPHRASE = "mgtest123"  # letters and digits only: each one is a QEMU `sendkey`
SECTOR = 512


def have_module(name):
    for d in (
        "/usr/lib/grub/x86_64-efi",
        "/usr/lib64/grub/x86_64-efi",
        "/usr/share/grub2/x86_64-efi",
        "/usr/lib/grub2/x86_64-efi",
    ):
        if os.path.isdir(d):
            return os.path.exists(f"{d}/{name}.mod")
    return True


def run(cmd, **kw):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
    if r.returncode != 0:
        sys.exit(f"{cmd[0]} failed ({r.returncode}): {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout


def luks_image(tree, out, work):
    """A LUKS2 image (header + encrypted ext4 holding `tree`) at `out`. The passphrase is PASSPHRASE."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    size = sum(f.stat().st_size for f in Path(tree).rglob("*") if f.is_file())
    mb = int(size * 1.6 / 1048576) + 48
    payload = work / "payload.img"
    run(
        [
            "mke2fs",
            "-q",
            "-F",
            "-t",
            "ext4",
            "-O",
            "^has_journal,^metadata_csum,^64bit",
            "-E",
            "root_owner=0:0",
            "-d",
            tree,
            payload,
            f"{mb}M",
        ]
    )
    vk, pw = work / "volume.key", work / "pass.txt"
    vk.write_bytes(os.urandom(64))  # aes-256-xts: two 256-bit halves
    pw.write_text(PASSPHRASE)  # no newline: cryptsetup takes the file as it is
    with open(out, "wb") as f:
        f.truncate(32 * 1048576 + mb * 1048576)
    run(
        ["cryptsetup", "luksFormat", "-q", "--type", "luks2", "--cipher", "aes-xts-plain64", "--key-size", "512", "--hash", "sha256", "--pbkdf", "pbkdf2",
         "--pbkdf-force-iterations", "1000", "--sector-size", str(SECTOR), "--volume-key-file", vk, "--key-file", pw, out]
    )  # fmt: skip
    meta = json.loads(run(["cryptsetup", "luksDump", "--dump-json-metadata", out]))
    seg = meta["segments"]["0"]
    offset = int(seg["offset"])
    key = vk.read_bytes()
    zero = bytes(SECTOR)
    with open(payload, "rb") as src, open(out, "r+b") as dst:
        dst.seek(offset)
        n = 0
        while True:
            block = src.read(SECTOR)
            if not block:
                break
            if block != zero:  # free space stays as it is: the filesystem never reads it
                enc = Cipher(algorithms.AES(key), modes.XTS(n.to_bytes(16, "little"))).encryptor()
                dst.seek(offset + n * SECTOR)
                dst.write(enc.update(block) + enc.finalize())
            n += 1
    run(["cryptsetup", "open", "--test-passphrase", "--key-file", pw, out])  # the header and the passphrase are good
    return offset


def esp(path):
    """The FAT directory firmware boots: a GRUB with the crypto modules, and a grub.cfg that unlocks the disk and reads the real one from it."""
    shutil.rmtree(path, ignore_errors=True)
    (path / "EFI/BOOT").mkdir(parents=True)
    (path / "boot/grub").mkdir(parents=True)
    mods = (
        "normal configfile gfxterm gfxmenu png all_video efi_gop video video_fb fat part_gpt part_msdos font echo test true search reboot halt terminal gettext blscfg regexp "
        "sleep videoinfo disk diskfilter cryptodisk luks luks2 gcry_rijndael gcry_sha256 gcry_sha512 pbkdf2 argon2 ext2"
    )
    mods = [m for m in mods.split() if have_module(m)]
    run(
        [
            shutil.which("grub2-mkimage") or shutil.which("grub-mkimage"),
            "-O",
            "x86_64-efi",
            "-o",
            path / "EFI/BOOT/BOOTX64.EFI",
            "-p",
            "/boot/grub",
            *mods,
        ]
    )
    (path / "boot/grub/grub.cfg").write_text(
        "insmod cryptodisk\ninsmod luks2\ninsmod ext2\n"
        "cryptomount -a\n"  # asks for the passphrase on the console
        "set root=(crypto0)\n"
        "configfile /boot/grub/grub.cfg\n"
    )


def find_ovmf():
    for c in (
        os.environ.get("OVMF_CODE", ""),
        "/usr/share/edk2/ovmf/OVMF_CODE.fd",
        "/usr/share/OVMF/OVMF_CODE.fd",
        "/usr/share/OVMF/OVMF_CODE_4M.fd",
        "/usr/share/edk2/x64/OVMF_CODE.4m.fd",
    ):
        if c and os.path.exists(c):
            return c
    sys.exit("OVMF firmware not found; install it (edk2-ovmf / ovmf) or set OVMF_CODE")


def main():
    res = sys.argv[1] if len(sys.argv) > 1 else "1920x1080"
    scheme = sys.argv[2] if len(sys.argv) > 2 else "dark"
    style = sys.argv[3] if len(sys.argv) > 3 else "rail"
    w, h = map(int, res.split("x"))
    conf = ROOT / f"build/enc-{style}.conf"
    conf.parent.mkdir(exist_ok=True)
    conf.write_text(f"STYLE={style}\nSCHEME={scheme}\n")
    os.environ["MATERIAL_CONF"] = str(conf)
    tree = ROOT / "build/enc-tree"
    M.build_tree(res, tree)
    work = Path(tempfile.mkdtemp(prefix="mg-enc-"))
    out = ROOT / "build/ci-shots"
    out.mkdir(exist_ok=True)
    try:
        img = work / "luks.img"
        offset = luks_image(tree, img, work)
        print(f"luks2 image ready ({img.stat().st_size // 1048576} MiB, data at {offset})")
        boot = ROOT / "build/enc-esp"
        esp(boot)
        sock = Path(tempfile.mkdtemp(prefix="mgq-")) / "mon.sock"
        kvm = os.access("/dev/kvm", os.W_OK)
        q = subprocess.Popen(
            ["qemu-system-x86_64", "-machine", "q35", *(["-enable-kvm", "-cpu", "host"] if kvm else ["-cpu", "max"]), "-m", "1024", "-display", "none", "-vga", "none",
             "-device", f"VGA,vgamem_mb=64,xres={w},yres={h}", "-drive", f"if=pflash,format=raw,readonly=on,file={find_ovmf()}",
             "-drive", f"format=raw,file=fat:rw:{boot}", "-drive", f"format=raw,file={img},snapshot=on", "-monitor", f"unix:{sock},server,nowait"],
            stderr=subprocess.DEVNULL,
        )  # fmt: skip

        def mon(c):
            s = socket.socket(socket.AF_UNIX)
            s.connect(str(sock))
            s.settimeout(2)
            time.sleep(0.2)
            try:
                s.recv(4096)
            except Exception:
                pass
            s.sendall((c + "\n").encode())
            time.sleep(0.6)
            s.close()

        def shot(name):
            ppm = work / f"{name}.ppm"
            mon(f"screendump {ppm}")
            time.sleep(0.5)
            Image.open(ppm).convert("RGB").save(out / f"enc-{scheme}-{style}-{res}-{name}.png")
            return Image.open(out / f"enc-{scheme}-{style}-{res}-{name}.png").convert("RGB")

        key_wait = float(os.environ.get("KEY_WAIT", "3"))
        try:
            time.sleep(float(os.environ.get("BOOT_WAIT", "30")))
            prompt = shot("prompt")
            for ch in PASSPHRASE:
                mon("sendkey " + ch)
                time.sleep(0.4)
            mon("sendkey ret")
            time.sleep(float(os.environ.get("UNLOCK_WAIT", "60")))
            shots = [shot("menu-0")]
            for i in (1, 2):
                mon("sendkey down")
                time.sleep(key_wait)
                shots.append(shot(f"menu-{i}"))
        finally:
            q.terminate()
    finally:
        shutil.rmtree(work, ignore_errors=True)

    fail = []
    if max(ImageStat.Stat(prompt.resize((96, 54))).stddev) > 25:
        fail.append("the screen before the passphrase is not the plain console prompt (is the disk really locked?)")
    names = ("fedora", "advanced", "windows")
    for im, n in zip(shots, names):
        if im.size != (w, h):
            fail.append(f"{n}: screen is {im.size}, expected {(w, h)}")
        if max(ImageStat.Stat(im.resize((96, 54))).stddev) < 12:
            fail.append(
                f"{n}: the picture is nearly uniform: the theme was not drawn after the unlock (wrong passphrase, or the theme could not be read from the encrypted disk)"
            )
        lum = sum(ImageStat.Stat(im.resize((32, 18))).mean) / 3
        if (scheme == "dark") != (lum < 128):
            fail.append(f"{n}: luminance {lum:.0f} does not match the {scheme} scheme")
        golden = ROOT / f"tests/golden-shots/{scheme}-{style}-{res}-{n}.png"
        if golden.is_file():
            why = shot_compare.compare(
                out / f"enc-{scheme}-{style}-{res}-menu-{names.index(n)}.png", golden, out / f"enc-diff-{n}.png"
            )
            if why:
                fail.append(f"{n}: the encrypted boot {why}")
    if fail:
        sys.exit("ENCRYPTED BOOT TEST FAILED:\n  " + "\n  ".join(fail))
    print(f"encrypted boot test ok ({res}, {scheme}, {style}): shots in {out}")


if __name__ == "__main__":
    main()
