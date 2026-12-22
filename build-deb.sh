#!/usr/bin/env bash
#
# build-deb.sh — build a Debian/Ubuntu package (.deb) for NordEditor
#
# Usage:
#   ./build-deb.sh            # version is read from __version__ in nordeditor.py
#   ./build-deb.sh 0.2.0      # or give it explicitly
#
# Output:  dist/nordeditor_<version>_all.deb
# Install: sudo apt install ./dist/nordeditor_<version>_all.deb
# Remove:  sudo apt remove nordeditor
#
# The package is "Architecture: all": it ships the Python source and uses the
# system's python3 and python3-pyqt5 (apt installs them automatically), so the
# same .deb works on any CPU and stays tiny.

set -euo pipefail

# ── project settings ───────────────────────────────────────────────────────
APP="nordeditor"
APP_NAME="NordEditor"
MAINTAINER="Marc Freir <marcfreir@outlook.com>"
HOMEPAGE="https://github.com/marcfreir/nordeditor"
SUMMARY="Clean, dark-themed text and code editor"
DESCRIPTION="NordEditor is a lightweight tabbed text editor built with Python
 and PyQt5, with syntax highlighting for Python, JavaScript/TypeScript, HTML,
 CSS, JSON and Bash, line numbers, find and replace, and a word count."
DEPENDS="python3 (>= 3.7), python3-pyqt5 (>= 5.11)"

# ── paths ──────────────────────────────────────────────────────────────────
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$ROOT/nordeditor.py"
ICON="$ROOT/assets/icon.png"
BUILD="$ROOT/build/deb"
DIST="$ROOT/dist"

die()  { printf '\033[31merror:\033[0m %s\n' "$*" >&2; exit 1; }
info() { printf '\033[34m==>\033[0m %s\n' "$*"; }

# ── checks ─────────────────────────────────────────────────────────────────
command -v dpkg-deb >/dev/null || die "dpkg-deb not found (run this on Debian/Ubuntu)"
command -v python3  >/dev/null || die "python3 not found"
[[ -f "$SRC" ]] || die "nordeditor.py not found next to this script"

VERSION="${1:-$(sed -n 's/^__version__ *= *["'\'']\([^"'\'']*\)["'\''].*/\1/p' "$SRC" | head -n1)}"
[[ -n "$VERSION" ]] || die "no version given and no __version__ found in nordeditor.py"
[[ "$VERSION" =~ ^[0-9][A-Za-z0-9.+~-]*$ ]] || die "'$VERSION' is not a valid Debian version"

info "Checking that nordeditor.py compiles"
python3 - "$SRC" <<'PY' || die "nordeditor.py has a syntax error"
import sys
compile(open(sys.argv[1], encoding="utf-8").read(), sys.argv[1], "exec")
PY

if [[ ! -f "$ICON" ]]; then
    info "assets/icon.png missing, generating it"
    ( cd "$ROOT" && python3 generate_icon.py ) \
        || die "could not generate the icon (pip install Pillow, or add assets/icon.png)"
fi

# ── stage the package tree ─────────────────────────────────────────────────
PKG="$BUILD/${APP}_${VERSION}_all"
info "Staging $APP $VERSION"
rm -rf "$PKG"
umask 022

# program files (the icon also sits next to the script, where the app looks)
install -Dm644 "$SRC"  "$PKG/usr/share/$APP/nordeditor.py"
install -Dm644 "$ICON" "$PKG/usr/share/$APP/assets/icon.png"
install -Dm644 "$ICON" "$PKG/usr/share/icons/hicolor/256x256/apps/$APP.png"

# launcher on the PATH
install -d "$PKG/usr/bin"
cat > "$PKG/usr/bin/$APP" <<EOF
#!/bin/sh
exec /usr/bin/python3 /usr/share/$APP/nordeditor.py "\$@"
EOF
chmod 755 "$PKG/usr/bin/$APP"

# application menu entry (file name matches setDesktopFileName in the app)
install -d "$PKG/usr/share/applications"
cat > "$PKG/usr/share/applications/$APP.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=$APP_NAME
GenericName=Text Editor
Comment=$SUMMARY
Exec=$APP %F
Icon=$APP
Terminal=false
Categories=Utility;TextEditor;
Keywords=text;editor;code;programming;
MimeType=text/plain;text/x-python;text/x-python3;application/javascript;text/javascript;application/typescript;text/html;text/css;application/json;application/x-shellscript;text/x-shellscript;text/markdown;text/x-log;application/xml;text/xml;
StartupNotify=true
EOF

# manual page (so `man nordeditor` works)
install -d "$PKG/usr/share/man/man1"
cat > "$BUILD/$APP.1" <<EOF
.TH ${APP^^} 1 "$(date +%Y-%m-%d)" "$VERSION" "User Commands"
.SH NAME
$APP \\- $SUMMARY
.SH SYNOPSIS
.B $APP
[\\fIFILE\\fR...]
.SH DESCRIPTION
$APP_NAME opens each
.I FILE
in its own tab. With no files it starts with an empty document.
Syntax highlighting is chosen from the file extension and can be changed
from the language box in the toolbar.
.SH SEE ALSO
$HOMEPAGE
EOF
gzip -9n -c "$BUILD/$APP.1" > "$PKG/usr/share/man/man1/$APP.1.gz"
chmod 644 "$PKG/usr/share/man/man1/$APP.1.gz"

# licence (Debian policy wants it in /usr/share/doc/<package>/copyright)
install -d "$PKG/usr/share/doc/$APP"
{
    echo "Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/"
    echo "Upstream-Name: $APP_NAME"
    echo "Source: $HOMEPAGE"
    echo
    echo "Files: *"
    echo "Copyright: $(date +%Y) Marc Freir"
    echo "License: AGPL-3.0-or-later"
    if [[ -f "$ROOT/LICENSE" ]]; then
        echo " The full licence text follows."
        echo " ."
        sed -e 's/^$/./' -e 's/^/ /' "$ROOT/LICENSE"
    else
        echo " See https://www.gnu.org/licenses/agpl-3.0.html"
    fi
} > "$PKG/usr/share/doc/$APP/copyright"
chmod 644 "$PKG/usr/share/doc/$APP/copyright"

# changelog (dpkg and lintian expect one)
cat > "$BUILD/changelog" <<EOF
$APP ($VERSION) unstable; urgency=medium

  * Release $VERSION.

 -- $MAINTAINER  $(date -R)
EOF
gzip -9n -c "$BUILD/changelog" > "$PKG/usr/share/doc/$APP/changelog.gz"
chmod 644 "$PKG/usr/share/doc/$APP/changelog.gz"

# ── control file ───────────────────────────────────────────────────────────
# Menu, MIME and icon caches are refreshed by dpkg triggers from the
# desktop-file-utils and hicolor-icon-theme packages, so no maintainer
# scripts (postinst etc.) are needed.
install -d "$PKG/DEBIAN"
INSTALLED_KB="$(du -sk --exclude=DEBIAN "$PKG" | cut -f1)"
cat > "$PKG/DEBIAN/control" <<EOF
Package: $APP
Version: $VERSION
Section: editors
Priority: optional
Architecture: all
Depends: $DEPENDS
Installed-Size: $INSTALLED_KB
Maintainer: $MAINTAINER
Homepage: $HOMEPAGE
Description: $SUMMARY
 $DESCRIPTION
EOF

# ── build ──────────────────────────────────────────────────────────────────
mkdir -p "$DIST"
DEB="$DIST/${APP}_${VERSION}_all.deb"
info "Building $(basename "$DEB")"
dpkg-deb --root-owner-group -Zxz --build "$PKG" "$DEB" >/dev/null

if command -v lintian >/dev/null; then
    info "Running lintian (warnings are informational)"
    lintian --no-tag-display-limit "$DEB" || true
fi

echo
info "Done: $DEB ($(du -h "$DEB" | cut -f1))"
echo "    Install:   sudo apt install $DEB"
echo "    Run:       $APP   (or find $APP_NAME in your applications menu)"
echo "    Uninstall: sudo apt remove $APP"
