#!/usr/bin/env python3
"""
build_rpm.py — construit un RPM valide SANS rpmbuild : lead + en-tête de
signature + en-tête principal + payload cpio(newc) compressé en gzip.

Inspiré du constructeur RPM de unsloth-manager-qt (build_pkg.py), validé
avec rpm 4.20.1 (rpm -qp / --dump) — corrige « headerImport error » sous
dnf (Fedora) :
  - chaque en-tête est encadré par une « immutable region » : la première
    entrée de l'index est le tag de région (62 signature, 63 principal),
    pointant vers un trailer de 16 octets qui ferme la zone de données ;
    rpm rejette un en-tête sans ça (hdrblobVerifyRegion, lib/header.c) ;
  - l'en-tête de signature n'est jamais vide : sha1/sha256 du header,
    tailles, md5, 4128 octets réservés. Un en-tête vide (nindex=0) fait
    « signature region: no tags » puis « not an rpm package » ;
  - le payload ne liste que des fichiers réguliers (ni « ./ » ni /usr/bin) :
    rpm crée les répertoires parents lui-même, et un paquet qui revendique
    /usr/bin entre en conflit avec le paquet filesystem ;
  - entrées triées par tag, zone de données alignée, signature padée sur 8.

Usage : python3 packaging/build_rpm.py [OUT_DIR]
"""
import gzip
import hashlib
import struct
import sys
import time
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else SRC_DIR / "dist"

NAME        = "flatpak-update-booster"
VERSION     = "1.2.3"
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

# Types de valeurs d'en-tête sur disque (rpmtag.h).
_RPM_INT16, _RPM_INT32 = 3, 4
_RPM_STRING, _RPM_BIN, _RPM_STRING_ARRAY, _RPM_I18NSTRING = 6, 7, 8, 9

# Senses de dépendances (rpmtag.h) — vérifiés sur foo.rpm (rpmbuild réel) :
# provides « = » → 0x08, rpmlib « <= » → 0x02|0x08.
_RPM_SENSE_GREATER, _RPM_SENSE_EQUAL = 0x04, 0x08
_RPM_SENSE_LE = 0x02 | _RPM_SENSE_EQUAL

RPM_MTIME = 1732838400              # horodatage fixe (builds reproductibles)
RPM_FILEDIGEST_ALGO = 8             # SHA256 (PGPHASHALGO_SHA256)


def _pad(n, align):
    return (-n) % align


def _rpm_header(entries, region_tag):
    """Sérialise un en-tête RPM (magic + index + zone de données).

    entries : [(tag, type, valeur)] des tags réels. rpm encadre chaque
    en-tête d'une « immutable region » : la première entrée de l'index est
    `region_tag` (63 pour l'en-tête principal, 62 pour la signature), pointant
    vers un trailer de 16 octets qui ferme la zone de données et encode la
    taille de la région en entrées. rpm rejette un en-tête sans ça
    (hdrblobVerifyRegion dans lib/header.c).
    """
    store = bytearray()
    index = []
    for tag, typ, value in sorted(entries, key=lambda e: e[0]):
        if typ == _RPM_INT16:
            store += b"\0" * _pad(len(store), 2)
            off = len(store)
            vals = value if isinstance(value, list) else [value]
            for v in vals:
                store += struct.pack(">H", v)
            index.append((tag, typ, off, len(vals)))
        elif typ == _RPM_INT32:
            store += b"\0" * _pad(len(store), 4)
            off = len(store)
            vals = value if isinstance(value, list) else [value]
            for v in vals:
                store += struct.pack(">I", v & 0xFFFFFFFF)
            index.append((tag, typ, off, len(vals)))
        elif typ == _RPM_BIN:
            off = len(store)
            store += value
            index.append((tag, typ, off, len(value)))
        elif typ in (_RPM_STRING, _RPM_I18NSTRING):
            off = len(store)
            store += value.encode() + b"\0"
            index.append((tag, typ, off, 1))
        elif typ == _RPM_STRING_ARRAY:
            off = len(store)
            for s in value:
                store += s.encode() + b"\0"
            index.append((tag, typ, off, len(value)))
        else:
            raise ValueError(f"type d'en-tête RPM non géré : {typ}")

    nindex = len(index) + 1                       # + l'entrée région elle-même
    trailer_off = len(store)
    store += struct.pack(">IIiI", region_tag, _RPM_BIN, -nindex * 16, 16)
    index.insert(0, (region_tag, _RPM_BIN, trailer_off, 16))

    head = (b"\x8e\xad\xe8\x01" + b"\0\0\0\0"
            + struct.pack(">II", nindex, len(store)))
    idx = b"".join(struct.pack(">IIII", *e) for e in index)
    return head + idx + bytes(store)


def _cpio_newc(entries):
    """Construit une archive cpio `newc` ; entries : [(chemin, mode, données)]."""
    out = bytearray()
    for ino, (path, mode, data) in enumerate(entries, start=1):
        name = path.encode() + b"\0"
        fields = (ino, mode, 0, 0, 1, RPM_MTIME, len(data), 0, 0, 0, 0, len(name), 0)
        out += b"070701" + b"".join(b"%08X" % (f & 0xFFFFFFFF) for f in fields)
        out += name
        out += b"\0" * _pad(110 + len(name), 4)
        out += data
        out += b"\0" * _pad(len(data), 4)
    trailer = b"TRAILER!!!\0"
    fields = (0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, len(trailer), 0)
    out += b"070701" + b"".join(b"%08X" % (f & 0xFFFFFFFF) for f in fields)
    out += trailer
    out += b"\0" * _pad(110 + len(trailer), 4)
    return bytes(out)


def _rpm_entries():
    """Liste des fichiers : (dirname, basename, mode, données) — fichiers
    réguliers uniquement.

    Les chemins sont absolus : rpm stocke chaque fichier comme un basename
    plus un index dans DIRNAMES, et les entrées DIRNAMES doivent être
    absolues et se terminer par « / ».

    Les répertoires ne sont volontairement PAS listés : rpm crée les
    répertoires parents manquants lui-même, et un paquet qui revendique par
    exemple /usr/bin entre en conflit avec le paquet `filesystem` qui en
    existe déjà.
    """
    out = []
    for dest, src_rel, mode in sorted(FILES):
        data = (SRC_DIR / src_rel).read_bytes()
        dirname, base = dest.rsplit("/", 1)
        out.append((dirname + "/", base, mode, data))
    return out


def build():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / OUT_FILENAME
    print(f"Building: {out_path}")
    for _, src_rel, _ in FILES:
        if not (SRC_DIR / src_rel).exists():
            print(f"  ERREUR : fichier source introuvable : {SRC_DIR / src_rel}",
                  file=sys.stderr)
            sys.exit(1)

    entries = _rpm_entries()
    payload_files = [("." + dirname + base, mode, data)
                     for dirname, base, mode, data in entries]
    cpio = _cpio_newc(payload_files)
    payload = gzip.compress(cpio, 9)
    installed_size = sum(len(data) for _d, _b, _m, data in entries)
    print(f"  payload cpio : {len(cpio)} octets, gzip : {len(payload)} octets")

    dirnames = sorted({dirname for dirname, _b, _m, _d in entries})
    dirindex = {d: i for i, d in enumerate(dirnames)}

    requires = REQUIRES + ["rpmlib(CompressedFileNames)", "rpmlib(FileDigests)"]
    require_versions = [""] * len(REQUIRES) + ["3.0.4-1", "4.6.0-1"]
    require_flags = [0] * len(REQUIRES) + [_RPM_SENSE_LE, _RPM_SENSE_LE]

    header = [
        (100, _RPM_STRING_ARRAY, ["C"]),                   # HEADER_I18NTABLE
        (1000, _RPM_STRING, NAME),
        (1001, _RPM_STRING, VERSION),
        (1002, _RPM_STRING, RELEASE),
        (1004, _RPM_I18NSTRING, SUMMARY),
        (1005, _RPM_I18NSTRING, DESCRIPTION),
        (1006, _RPM_INT32, int(time.time())),             # BUILDTIME
        (1007, _RPM_STRING, "linuxon-build"),             # BUILDHOST
        (1009, _RPM_INT32, installed_size),               # SIZE installé
        (1014, _RPM_STRING, LICENSE),
        (1015, _RPM_STRING, PACKAGER),
        (1016, _RPM_I18NSTRING, "System/Utilities"),      # GROUP
        (1020, _RPM_STRING, URL),
        (1021, _RPM_STRING, "linux"),                     # OS
        (1022, _RPM_STRING, ARCH),
        (1044, _RPM_STRING, f"{NAME}-{VERSION}-{RELEASE}.src.rpm"),
        (1064, _RPM_STRING, "4.20.1"),                    # RPMVERSION
        (1122, _RPM_STRING, ""),                          # OPTFLAGS
        (5062, _RPM_STRING, "utf-8"),                     # ENCODING
        # ---- auto-provides (rpm les dériverait, on les explicite) ----------
        (1047, _RPM_STRING_ARRAY, [NAME, f"{NAME}({ARCH})"]),
        (1112, _RPM_INT32, [_RPM_SENSE_EQUAL, _RPM_SENSE_EQUAL]),
        (1113, _RPM_STRING_ARRAY, [f"{VERSION}-{RELEASE}"] * 2),
        # ---- dépendances ----------------------------------------------------
        (1048, _RPM_INT32, require_flags),
        (1049, _RPM_STRING_ARRAY, requires),
        (1050, _RPM_STRING_ARRAY, require_versions),
        # ---- payload / fichiers ---------------------------------------------
        (5011, _RPM_INT32, RPM_FILEDIGEST_ALGO),
        (5092, _RPM_STRING_ARRAY, [hashlib.sha256(payload).hexdigest()]),
        (5093, _RPM_INT32, RPM_FILEDIGEST_ALGO),
        (5097, _RPM_STRING_ARRAY, [hashlib.sha256(cpio).hexdigest()]),
        (1028, _RPM_INT32, [len(e[3]) for e in entries]),         # FILESIZES
        (1030, _RPM_INT16, [e[2] for e in entries]),              # FILEMODES
        (1031, _RPM_INT32, [0] * len(entries)),                   # FILEUIDS
        (1032, _RPM_INT32, [0] * len(entries)),                   # FILEGIDS
        (1033, _RPM_INT16, [0] * len(entries)),
        (1034, _RPM_INT32, [RPM_MTIME] * len(entries)),           # FILEMTIMES
        (1035, _RPM_STRING_ARRAY, [                            # FILEDIGESTS
            hashlib.sha256(e[3]).hexdigest() for e in entries
        ]),
        (1036, _RPM_STRING_ARRAY, [""] * len(entries)),           # FILELINKTOS
        (1037, _RPM_INT32, [0] * len(entries)),
        (1039, _RPM_STRING_ARRAY, ["root"] * len(entries)),       # FILEUSERNAME
        (1040, _RPM_STRING_ARRAY, ["root"] * len(entries)),       # FILEGROUPNAME
        (1045, _RPM_INT32, [0xFFFFFFFF] * len(entries)),          # FILERDEVS
        (1095, _RPM_INT32, [0] * len(entries)),                   # FILEDEVICES
        (1096, _RPM_INT32, list(range(1, len(entries) + 1))),     # FILEINODES
        (1116, _RPM_INT32, [dirindex[e[0]] for e in entries]),    # DIRINDEXES
        (1117, _RPM_STRING_ARRAY, [e[1] for e in entries]),       # BASENAMES
        (1118, _RPM_STRING_ARRAY, dirnames),                      # DIRNAMES
        (1124, _RPM_STRING, "cpio"),                          # PAYLOADFORMAT
        (1125, _RPM_STRING, "gzip"),                       # PAYLOADCOMPRESSOR
        (1126, _RPM_STRING, "9"),                           # PAYLOADFLAGS
        (1132, _RPM_STRING, f"{ARCH}-linux"),              # PLATFORM
    ]
    main_header = _rpm_header(header, 63)               # HEADER_IMMUTABLE

    # ---- en-tête de signature (jamais vide !) --------------------------------
    signed = main_header + payload
    signature = _rpm_header([
        (269, _RPM_STRING, hashlib.sha1(main_header).hexdigest()),
        (273, _RPM_STRING, hashlib.sha256(main_header).hexdigest()),
        (1000, _RPM_INT32, len(signed)),                       # taille signée
        (1004, _RPM_BIN, hashlib.md5(signed).digest()),        # md5
        (1007, _RPM_INT32, len(cpio)),                         # taille payload
        (1008, _RPM_BIN, b"\0" * 4128),   # place réservée à une signature
    ], 62)                                          # HEADER_SIGNATURES
    signature += b"\0" * _pad(len(signature), 8)

    lead = (b"\xed\xab\xee\xdb"          # magic
            + b"\x03\x00"                # major, minor
            + struct.pack(">H", 0)       # type : binaire
            + struct.pack(">H", 0)       # archnum : noarch
            + f"{NAME}-{VERSION}-{RELEASE}".encode()[:65].ljust(66, b"\0")
            + struct.pack(">H", 1)       # osnum : linux
            + struct.pack(">H", 5)       # type de signature : header-style
            + b"\0" * 16)                # réservé
    assert len(lead) == 96, len(lead)

    out_path.write_bytes(lead + signature + signed)
    size = out_path.stat().st_size
    print(f"\n  ✓ {out_path}  ({size} octets)")
    print(f"  SHA256 : {hashlib.sha256(out_path.read_bytes()).hexdigest()}")
    return str(out_path)


if __name__ == "__main__":
    build()