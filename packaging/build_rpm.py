#!/usr/bin/env python3
"""
build_rpm.py — construit un RPM valide SANS rpmbuild : lead + en-têtes
(signature vide = paquet non signé) + payload cpio(newc) compressé en xz.

Conventions vérifiées sur les fixtures officielles rpm-software-management/rpm
(foo-1.0-1.noarch.rpm, hello-1.0-1.i386.rpm) et rpmtag.h :
  - en-têtes : magic 0x8EADE801, nindex/hsize BE, entrées 16 octets BE
    (tag, type, offset relatif zone de données, count) ;
  - types sur disque : INT16=3, INT32=4, INT64=5, STRING=6, BIN=7,
    STRINGARRAY=8, I18NSTRING=9 ;
  - entiers big-endian, chaînes NUL-terminées (count = strlen hors NUL),
    stringvec = éléments NUL-terminés concaténés (count = nb d'éléments) ;
  - entrées triées par tag, zone de données alignée sur 8.

Usage : python3 packaging/build_rpm.py [OUT_DIR]
"""
import hashlib
import lzma
import socket
import struct
import sys
import time
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else SRC_DIR / "dist"

NAME        = "flatpak-update-booster"
VERSION     = "1.2.0"
RELEASE     = "1"
ARCH        = "noarch"
LICENSE     = "GPL-3.0-or-later"
URL         = "https://depoa.julien68.fr/Linuxon/flatpak-update-booster"
PACKAGER    = "Julien <julien_solus@use.startmail.com>"
SUMMARY     = "Parallel updates for Flatpak apps and runtimes"
DESCRIPTION = ("flatpak-update-booster updates installed Flatpak applications and "
               "runtimes in parallel, where flatpak update handles one package at "
               "a time. Bounded process pool, grouped stale detection, per-package "
               "progress bar, logging and distinct exit codes. Requires flatpak "
               "and util-linux (script). Written in Bash.")
REQUIRES    = ["flatpak", "util-linux"]

# (chemin absolu dans le paquet, fichier source, mode)
FILES = [
    ("/usr/bin/flatpak-update-booster",                    "flatpak-update-booster", 0o100755),
    ("/usr/share/doc/flatpak-update-booster/README.md",    "README.md",              0o100644),
    ("/usr/share/licenses/flatpak-update-booster/LICENSE", "LICENSE",                0o100644),
]

OUT_FILENAME = f"{NAME}-{VERSION}-{RELEASE}.{ARCH}.rpm"

# Types d'en-tête sur disque (vérifiés sur fixtures réelles)
T_INT16, T_INT32, T_INT64, T_STRING, T_BIN, T_STRVEC, T_I18N = 3, 4, 5, 6, 7, 8, 9


# ── Payload : cpio newc (070701) ─────────────────────────────────────────────
def cpio_entry(name: str, mode: int, data: bytes, ino: int, mtime: int) -> bytes:
    if name == "./":                      # entrée répertoire racine
        name, mode, nlink = "./", 0o040755, 2
    elif name == "TRAILER!!!":
        mode, nlink = 0, 1
    else:
        nlink = 1
    name_b = name.encode() + b"\0"
    hdr = b"070701" + b"".join(
        b"%08X" % v for v in (ino, mode, 0, 0, nlink, mtime, len(data),
                              0, 0, 0, 0, len(name_b), 0))
    out = hdr + name_b
    out += b"\0" * ((4 - len(out) % 4) % 4)
    out += data
    out += b"\0" * ((4 - len(out) % 4) % 4)
    return out


def build_payload() -> tuple[bytes, bytes]:
    mtime = int(time.time())
    parts = [cpio_entry("./", 0o040755, b"", 1, mtime)]
    ino = 2
    for dest, src_rel, _ in FILES:
        data = (SRC_DIR / src_rel).read_bytes()
        parts.append(cpio_entry(dest, 0o100755 if dest.endswith("booster") else 0o100644,
                                data, ino, mtime))
        ino += 1
    parts.append(cpio_entry("TRAILER!!!", 0, b"", 0, mtime))
    cpio = b"".join(parts)
    return cpio, lzma.compress(cpio, format=lzma.FORMAT_XZ)


# ── En-têtes RPM ─────────────────────────────────────────────────────────────
class Header:
    def __init__(self):
        self.entries = []          # (tag, type, count, data)
        self._data = bytearray()

    def add(self, tag, typ, count, data):
        self.entries.append((tag, typ, count, len(self._data), data))
        self._data += data

    def add_str(self, tag, s):
        b = s.encode()
        self.add(tag, T_STRING, len(b), b + b"\0")

    def add_strvec(self, tag, strings):
        blob = b"".join(s.encode() + b"\0" for s in strings)
        self.add(tag, T_STRVEC, len(strings), blob)

    def add_ints(self, tag, typ, values):
        fmt = {T_INT16: ">H", T_INT32: ">I", T_INT64: ">Q"}[typ]
        blob = b"".join(struct.pack(fmt, v) for v in values)
        self.add(tag, typ, len(values), blob)

    def serialize(self) -> bytes:
        self.entries.sort(key=lambda e: e[0])
        idx = bytearray()
        for tag, typ, count, off, _ in self.entries:
            idx += struct.pack(">IIII", tag, typ, off, count)
        body = bytearray(struct.pack(">II", 0x8EADE801, 0) +
                         struct.pack(">II", len(self.entries), len(self._data)) +
                         idx + self._data)
        # Pas de padding : le payload suit immédiatement la zone de données
        # (convention RPM réelle — cf. foo.rpm : hsize=981 impair).
        return bytes(body)


def build_header(payload_size: int, archive_size: int) -> bytes:
    h = Header()
    paths = [f for f, _, _ in FILES]
    names = [p.rsplit("/", 1)[-1] for p in paths]
    blobs = [(SRC_DIR / s).read_bytes() for _, s, _ in FILES]
    sizes = [len(b) for b in blobs]
    modes = [0o100755 if p.endswith("booster") else 0o100644 for p in paths]
    digests = [hashlib.sha256(b).hexdigest() for b in blobs]

    h.add_strvec(61, paths)                                  # HEADERIMAGE
    h.add_str(1000, NAME)
    h.add_str(1001, VERSION)
    h.add_str(1002, RELEASE)
    h.add_str(1004, SUMMARY)
    h.add_str(1005, DESCRIPTION)
    h.add_ints(1006, T_INT32, [int(time.time())])           # BUILDTIME
    h.add_str(1007, socket.gethostname())
    h.add_ints(1009, T_INT32, [sum(sizes)])                 # SIZE installé
    h.add_str(1014, LICENSE)
    h.add_str(1015, PACKAGER)
    h.add_str(1016, "System/Utilities")                     # GROUP
    h.add_str(1020, URL)
    h.add_str(1021, "linux")                                # OS
    h.add_str(1022, ARCH)
    h.add_strvec(1027, names)                               # OLDFILENAMES
    h.add_ints(1028, T_INT32, sizes)                        # FILESIZES
    h.add_ints(1030, T_INT16, modes)                        # FILEMODES
    h.add_ints(1031, T_INT32, [0] * len(paths))             # FILEUIDS
    h.add_ints(1032, T_INT32, [0] * len(paths))             # FILEGIDS
    h.add_strvec(1035, digests)                             # FILEDIGESTS (sha256)
    h.add_strvec(1036, [""] * len(paths))                   # FILELINKTOS
    h.add_strvec(1039, ["root"] * len(paths))               # FILEUSERNAME
    h.add_strvec(1040, ["root"] * len(paths))               # FILEGROUPNAME
    h.add_str(1044, f"{NAME}-{VERSION}-{RELEASE}.src.rpm")  # SOURCERPM
    h.add_ints(1046, T_INT32, [archive_size])               # ARCHIVESIZE
    h.add_strvec(1047, [NAME])                              # PROVIDENAME
    h.add_ints(1048, T_INT32, [0] * len(REQUIRES))          # REQUIREFLAGS
    h.add_strvec(1049, REQUIRES)                            # REQUIRENAME
    h.add_strvec(1050, [""] * len(REQUIRES))                # REQUIREVERSION
    h.add_ints(1112, T_INT32, [0])                          # PROVIDEFLAGS
    h.add_strvec(1113, [f"{VERSION}-{RELEASE}"])            # PROVIDEVERSION
    h.add_str(1125, "xz")                                   # PAYLOADCOMPRESSOR
    h.add_str(1126, "")                                     # PAYLOADFLAGS
    h.add_str(1132, ARCH)                                   # PLATFORM
    h.add_strvec(5000, names)                               # FILENAMES
    h.add_ints(5009, T_INT64, sizes)                        # LONGSIZE
    h.add_ints(5112, T_INT64, [payload_size])               # PAYLOADSIZE
    return h.serialize()


def build():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / OUT_FILENAME
    print(f"Building: {out_path}")
    for _, src_rel, _ in FILES:
        if not (SRC_DIR / src_rel).exists():
            print(f"  ERREUR : fichier source introuvable : {SRC_DIR / src_rel}", file=sys.stderr)
            sys.exit(1)

    cpio, xz = build_payload()
    print(f"  payload cpio : {len(cpio)} octets, xz : {len(xz)} octets")

    lead = (b"\xED\xAB\xEE\xDB" + bytes([3, 0]) + struct.pack(">HH", 0, 0) +
            f"{NAME}-{VERSION}-{RELEASE}".encode().ljust(66, b"\0") +
            struct.pack(">HH", 0, 5) + b"\0" * 16)
    assert len(lead) == 96, len(lead)

    sig = struct.pack(">II", 0x8EADE801, 0) + struct.pack(">II", 0, 0)  # non signé
    hdr = build_header(len(cpio), len(xz))

    out_path.write_bytes(lead + sig + hdr + xz)
    size = out_path.stat().st_size
    print(f"\n  ✓ {out_path}  ({size} octets)")
    print(f"  SHA256 : {hashlib.sha256(out_path.read_bytes()).hexdigest()}")
    return str(out_path)


if __name__ == "__main__":
    build()