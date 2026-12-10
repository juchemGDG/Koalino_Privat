#!/usr/bin/env bash
# Baut das opsi-Paket (koalino_<version>-<paket>.opsi) aus der fertigen
# Koalino-Setup.exe und der Vorlage in release/opsi.
#
#   bash release/scripts/build_opsi.sh <Pfad/zu/Koalino-Setup.exe> [Ausgabeordner]
#
# Braucht opsi-makepackage (Paket opsi-utils aus dem opsi-Repository, siehe
# Workflow release-build.yml). Die Produktversion kommt aus koalino/config.py;
# opsi erlaubt nur Buchstaben, Ziffern und Punkte, deshalb wird aus
# "1.18.0-beta.1" die Produktversion "1.18.0.beta.1".
# Paketversion: OPSI_PACKAGE_VERSION (Standard 1) - nur erhoehen, wenn das Paket
# bei gleicher Koalino-Version neu gebaut werden muss.
set -euo pipefail

SETUP_EXE="${1:?Pfad zu Koalino-Setup.exe fehlt}"
ROOT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
OUT_DIR="${2:-$ROOT_DIR/release/downloads/opsi}"
PACKAGE_VERSION="${OPSI_PACKAGE_VERSION:-1}"

[ -f "$SETUP_EXE" ] || { echo "Setup nicht gefunden: $SETUP_EXE" >&2; exit 1; }
command -v opsi-makepackage >/dev/null || {
  echo "opsi-makepackage fehlt (Paket opsi-utils)." >&2; exit 1; }

APP_VERSION="$(sed -nE 's/^APP_VERSION = "([^"]+)".*/\1/p' "$ROOT_DIR/koalino/config.py")"
[ -n "$APP_VERSION" ] || { echo "APP_VERSION nicht gefunden." >&2; exit 1; }
PRODUCT_VERSION="$(printf '%s' "$APP_VERSION" | tr -c 'A-Za-z0-9.' '.')"
if ! [[ "$PRODUCT_VERSION" =~ ^[A-Za-z0-9.]{1,32}$ ]] \
   || ! [[ "$PACKAGE_VERSION" =~ ^[A-Za-z0-9.]{1,16}$ ]]; then
  echo "Ungueltige opsi-Version: $PRODUCT_VERSION-$PACKAGE_VERSION" >&2
  exit 1
fi
echo "opsi-Paket: koalino $PRODUCT_VERSION-$PACKAGE_VERSION (Koalino $APP_VERSION)"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
SRC="$WORK/koalino"
cp -R "$ROOT_DIR/release/opsi" "$SRC"
sed -i.bak -e "s/@PRODUCT_VERSION@/$PRODUCT_VERSION/" \
           -e "s/@PACKAGE_VERSION@/$PACKAGE_VERSION/" "$SRC/OPSI/control.toml"
rm -f "$SRC/OPSI/control.toml.bak"
if grep -q '@[A-Z_]*@' "$SRC/OPSI/control.toml"; then
  echo "Platzhalter in control.toml nicht ersetzt." >&2; exit 1
fi
cp "$SETUP_EXE" "$SRC/CLIENT_DATA/Koalino-Setup.exe"
mkdir -p "$WORK/tmp"

mkdir -p "$OUT_DIR"
OUT_DIR="$(cd "$OUT_DIR" && pwd)"
rm -f "$OUT_DIR"/koalino_*.opsi*
# --keep-versions: Versionen aus control.toml uebernehmen, keine Rueckfrage.
# Keine .md5/.zsync-Dateien: die erzeugt der opsi-Server beim Einspielen selbst.
(cd "$OUT_DIR" && opsi-makepackage --keep-versions --no-md5 --no-zsync \
    --temp-directory "$WORK/tmp" "$SRC" </dev/null)

PKG="$OUT_DIR/koalino_${PRODUCT_VERSION}-${PACKAGE_VERSION}.opsi"
[ -f "$PKG" ] || { echo "opsi-Paket wurde nicht erzeugt." >&2; ls -la "$OUT_DIR" >&2; exit 1; }
echo "opsi-Paket erstellt: $PKG"
