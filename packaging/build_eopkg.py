#!/usr/bin/env python3
"""
build_eopkg.py — construit le .eopkg de flatpak-update-booster au format
binaire Solus exact (ZIP : metadata.xml, files.xml, install.tar.xz).

Aucun script COMAR (paquet de fichiers purs). Usage :
    python3 packaging/build_eopkg.py [SRC_DIR] [OUT_DIR]
"""
import hashlib
import io
import sys
import tarfile
import zipfile
from datetime import date
from pathlib import Path

SRC_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
OUT_DIR = Path(sys.argv[2]) if len(sys.argv) > 2 else SRC_DIR / "dist"

PACKAGE_NAME   = "flatpak-update-booster"
VERSION        = "1.2.4"   # doit correspondre à VERSION dans le script
# eopkg (pisi/operations/upgrade.py, is_upgradable) ne compare QUE le release :
# `int(i_release) < int(release)` — la version n'entre pas dans le calcul.
# Donc toujours un release STRICTEMENT supérieur au dernier publié, même pour
# une nouvelle version (sinon « eopkg up » ne propose jamais la mise à jour).
RELEASE        = 5         # dernier publié : 1.2.3-4 ; 1.2.4-5 pour la suite
DIST_RELEASE   = 1
ARCH           = "x86_64"
DIST_NAME      = "Solus"
BUILD_HOST     = "solus-local"
HOME_PAGE      = "https://depoa.julien68.fr/Linuxon/flatpak-update-booster"
PACKAGER_NAME  = "Julien"
PACKAGER_EMAIL = "julien_solus@use.startmail.com"
PART_OF        = "system.utilities"

# (chemin de destination dans la racine du paquet, chemin source relatif, mode)
FILE_LIST = [
    ("usr/bin/flatpak-update-booster",                       "flatpak-update-booster", 0o755),
    ("usr/share/doc/flatpak-update-booster/README.md",       "README.md",              0o644),
    ("usr/share/licenses/flatpak-update-booster/LICENSE",    "LICENSE",                0o644),
]

# Pas de dépendances déclarées dans le .eopkg : `eopkg install <url>`
# télécharge un fichier unique et ne résout pas les dépendances.
# Prérequis (flatpak, util-linux/script) documentés dans README.md et
# vérifiés au lancement par le script lui-même.
RUNTIME_DEPS = []

OUT_FILENAME = f"{PACKAGE_NAME}-{VERSION}-{RELEASE}-{DIST_RELEASE}-{ARCH}.eopkg"

_FR_SUMMARY = ("Mise à jour parallèle des applications et runtimes Flatpak — "
               "téléchargement concurrent, barre de progression par paquet")
_FR_DESCRIPTION = """flatpak-update-booster met à jour en parallèle les applications et runtimes
Flatpak installés, là où « flatpak update » traite un paquet à la fois.
Chaque paquet est mis à jour dans son propre processus (pool borné, --max-jobs),
avec détection groupée des paquets obsolètes (remote-ls --updates), barre de
progression par paquet en terminal, journalisation et codes de sortie distincts.
Nécessite flatpak et util-linux (script). Écrit en Bash. LGPL/GPL v3."""

_EN_SUMMARY = "Parallel updates for Flatpak apps and runtimes — concurrent downloads, per-package progress bar"
_EN_DESCRIPTION = """flatpak-update-booster updates installed Flatpak applications and runtimes in
parallel, where « flatpak update » handles one package at a time. Each package
is updated in its own process (bounded pool, --max-jobs), with grouped stale
detection (remote-ls --updates), a per-package progress bar in terminals,
logging and distinct exit codes. Requires flatpak and util-linux (script).
Written in Bash. GPL v3."""


def sha1_hex(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def file_type_for(path: str) -> str:
    if path.startswith("usr/bin/") or path.startswith("bin/"):
        return "executable"
    if path.startswith("usr/share/doc/"):
        return "doc"
    return "data"


def build():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / OUT_FILENAME
    print(f"Building: {out_path}")

    file_entries = []
    for dest_path, src_rel, mode in FILE_LIST:
        src = SRC_DIR / src_rel
        if not src.exists():
            print(f"  ERREUR : fichier source introuvable : {src}", file=sys.stderr)
            sys.exit(1)
        data = src.read_bytes()
        file_entries.append((dest_path, data, mode))
        print(f"  + {dest_path}  ({len(data)} octets, mode {oct(mode)})")

    # install.tar.xz — fichiers réguliers uniquement, chemins relatifs
    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w:xz") as tar:
        for dest_path, data, mode in file_entries:
            info = tarfile.TarInfo(name=dest_path)
            info.size = len(data)
            info.mode = mode
            info.uid = 0
            info.gid = 0
            info.mtime = 0
            tar.addfile(info, io.BytesIO(data))
    install_tar_xz = tar_buf.getvalue()
    print(f"  install.tar.xz : {len(install_tar_xz)} octets")

    files_parts = ["<Files>"]
    for dest_path, data, mode in file_entries:
        files_parts += [
            "  <File>",
            f"    <Path>{dest_path}</Path>",
            f"    <Type>{file_type_for(dest_path)}</Type>",
            f"    <Size>{len(data)}</Size>",
            "    <Uid>0</Uid>",
            "    <Gid>0</Gid>",
            f"    <Mode>{mode:04o}</Mode>",
            f"    <Hash>{sha1_hex(data)}</Hash>",
            "  </File>",
        ]
    files_parts.append("</Files>")
    files_xml = "\n".join(files_parts).encode("utf-8")

    today = date.today().isoformat()
    installed_size = sum(len(d) for _, d, _ in file_entries)

    def a(s: str) -> str:
        return s.encode("ascii", "replace").decode("ascii")

    metadata_xml = f"""<PISI>
    <Source>
        <Name>{PACKAGE_NAME}</Name>
        <Homepage>{HOME_PAGE}</Homepage>
        <Packager>
            <Name>{PACKAGER_NAME}</Name>
            <Email>{PACKAGER_EMAIL}</Email>
        </Packager>
    </Source>
    <Package>
        <Name>{PACKAGE_NAME}</Name>
        <Summary xml:lang="en">{a(_EN_SUMMARY)}</Summary>
        <Description xml:lang="en">{a(_EN_DESCRIPTION)}</Description>
        <Summary xml:lang="fr">{_FR_SUMMARY}</Summary>
        <Description xml:lang="fr">{_FR_DESCRIPTION}</Description>
        <PartOf>{PART_OF}</PartOf>
        <License>GPL-3.0-or-later</License>
        <History>
            <Update release="{RELEASE}">
                <Date>{today}</Date>
                <Version>{VERSION}</Version>
                <Comment>{PACKAGE_NAME} {VERSION} — détecte aussi les mises à jour des runtimes/extensions</Comment>
                <Name>{PACKAGER_NAME}</Name>
                <Email>{PACKAGER_EMAIL}</Email>
            </Update>
        </History>
        <BuildHost>{BUILD_HOST}</BuildHost>
        <Distribution>{DIST_NAME}</Distribution>
        <DistributionRelease>{DIST_RELEASE}</DistributionRelease>
        <Architecture>{ARCH}</Architecture>
        <InstalledSize>{installed_size}</InstalledSize>
        <PackageFormat>1.2</PackageFormat>
        <Source>
            <Name>{PACKAGE_NAME}</Name>
            <Homepage>{HOME_PAGE}</Homepage>
            <Packager>
                <Name>{PACKAGER_NAME}</Name>
                <Email>{PACKAGER_EMAIL}</Email>
            </Packager>
        </Source>
    </Package>
</PISI>""".encode("utf-8")

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("metadata.xml", metadata_xml)
        zf.writestr("files.xml", files_xml)
        zf.writestr("install.tar.xz", install_tar_xz)

    size = out_path.stat().st_size
    print(f"\n  ✓ {out_path}  ({size} octets)")
    print(f"  SHA1 : {sha1_hex(out_path.read_bytes())}")
    return str(out_path)


if __name__ == "__main__":
    build()