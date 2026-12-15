#!/usr/bin/env bash
# build_deb.sh — construit le .deb de flatpak-update-booster avec dpkg-deb.
# Usage : bash packaging/build_deb.sh [OUT_DIR]
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="${1:-$SRC/dist}"
PKG="flatpak-update-booster"
VERSION="1.2.0"
DEB="${PKG}_${VERSION}-1_all.deb"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

mkdir -p "$WORK/DEBIAN" "$WORK/usr/bin" \
         "$WORK/usr/share/doc/$PKG" "$WORK/usr/share/licenses/$PKG"

install -m 0755 "$SRC/flatpak-update-booster" "$WORK/usr/bin/$PKG"
install -m 0644 "$SRC/README.md"              "$WORK/usr/share/doc/$PKG/README.md"
install -m 0644 "$SRC/LICENSE"                "$WORK/usr/share/licenses/$PKG/LICENSE"
gzip -9cn "$SRC/README.md" > "$WORK/usr/share/doc/$PKG/README.md.gz"
cat > "$WORK/usr/share/doc/$PKG/copyright" <<'EOF'
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: flatpak-update-booster
Upstream-Contact: https://depoa.julien68.fr/Linuxon/flatpak-update-booster

Files: *
Copyright: 2026 Julien
License: GPL-3.0-or-later
 This program is free software: you can redistribute it and/or modify
 it under the terms of the GNU General Public License as published by
 the Free Software Foundation, either version 3 of the License, or
 (at your option) any later version.
 On Debian systems, the full text of the GPL-3 license can be found in
 the file /usr/share/common-licenses/GPL-3.
EOF

cat > "$WORK/DEBIAN/control" <<EOF
Package: $PKG
Version: ${VERSION}-1
Section: utils
Priority: optional
Architecture: all
Depends: flatpak, util-linux
Maintainer: Julien <julien_solus@use.startmail.com>
Description: Parallel updates for Flatpak apps and runtimes
 flatpak-update-booster updates installed Flatpak applications and
 runtimes in parallel, where flatpak update handles one package at a
 time. Bounded process pool, grouped stale detection, per-package
 progress bar, logging and distinct exit codes. Requires flatpak and
 util-linux (script). Written in Bash. GPL v3.
EOF

mkdir -p "$OUT"
dpkg-deb --build --root-owner-group "$WORK" "$OUT/$DEB"
echo "  ✓ $OUT/$DEB ($(stat -c%s "$OUT/$DEB") octets)"
dpkg-deb --info "$OUT/$DEB" | head -12