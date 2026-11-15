#!/usr/bin/env bash
# Signieren und Notarisieren des macOS-Pakets.
#
#   sign_macos.sh app  <Koalino.app>   – App-Bundle signieren (von innen nach außen)
#   sign_macos.sh dmg  <Koalino.dmg>   – DMG signieren
#   sign_macos.sh notarize <Datei> [<App>…]
#                                      – bei Apple notarisieren, Ticket an Datei
#                                        und (optional) an die Apps heften
#
# Umgebungsvariablen:
#   MACOS_SIGN_IDENTITY  z. B. "Developer ID Application: Name (TEAMID)".
#                        Leer → Ad-hoc-Signatur wie bisher (Forks, Testbuilds);
#                        DMG-Signatur und Notarisierung werden dann übersprungen.
#   APPLE_ID, APPLE_TEAM_ID, APPLE_APP_PASSWORD
#                        Zugang für notarytool (App-spezifisches Passwort von
#                        appleid.apple.com). Fehlt einer → keine Notarisierung.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENTITLEMENTS="$ROOT_DIR/release/macos/entitlements.plist"
IDENTITY="${MACOS_SIGN_IDENTITY:-}"

is_macho() {
  file -b "$1" | grep -q "Mach-O"
}

# Liest NUL-getrennte Pfade von stdin und gibt sie tiefste zuerst wieder aus
# (macOS-cut kennt kein -z, daher Python statt sort/cut).
deepest_first() {
  python3 -c 'import sys
paths = [p for p in sys.stdin.buffer.read().split(b"\0") if p]
paths.sort(key=lambda p: p.count(b"/"), reverse=True)
sys.stdout.buffer.write(b"".join(p + b"\0" for p in paths))'
}

# Signiert ein einzelnes Objekt (Datei oder Bundle-Verzeichnis).
sign_one() {
  local target="$1"
  if [[ -z "$IDENTITY" ]]; then
    codesign --force --sign - "$target"
  else
    codesign --force --timestamp --options runtime \
      --entitlements "$ENTITLEMENTS" \
      --sign "$IDENTITY" "$target"
  fi
}

sign_app() {
  local app="$1"
  [[ -d "$app" ]] || { echo "App nicht gefunden: $app" >&2; exit 1; }

  if [[ -z "$IDENTITY" ]]; then
    # Bisheriges Verhalten: PyInstaller hat die inneren Binaries schon ad hoc
    # signiert, nur das Bundle-Siegel muss neu (Runtime wurde hineinkopiert).
    echo "MACOS_SIGN_IDENTITY nicht gesetzt – signiere ad hoc."
    codesign --force --sign - "$app"
    codesign --verify --deep --strict "$app"
    return
  fi

  echo "Signiere mit: $IDENTITY"

  # 1) Alle Mach-O-Dateien einzeln – auch die in Contents/Resources/python_runtime,
  #    denn Apple notarisiert nur, wenn JEDE Binärdatei mit Developer ID,
  #    Hardened Runtime und Zeitstempel signiert ist. Symlinks überspringt
  #    find -type f automatisch. Tiefste Pfade zuerst (von innen nach außen).
  local count=0
  while IFS= read -r -d '' f; do
    if is_macho "$f"; then
      sign_one "$f"
      count=$((count + 1))
    fi
  done < <(find "$app/Contents" -type f -print0 | deepest_first)
  echo "  $count Mach-O-Dateien signiert."

  # 2) Verschachtelte Bundles (QtWebEngineProcess.app, *.framework), tiefste zuerst.
  while IFS= read -r -d '' b; do
    echo "  Bundle: ${b#"$app"/}"
    sign_one "$b"
  done < <(find "$app/Contents" -type d \( -name "*.app" -o -name "*.framework" \) -print0 \
             | deepest_first)

  # 3) Das App-Bundle selbst.
  sign_one "$app"

  codesign --verify --deep --strict --verbose=2 "$app"
  codesign --display --verbose=2 "$app" 2>&1 | grep -E "Authority|TeamIdentifier|flags" || true
}

sign_dmg() {
  local dmg="$1"
  if [[ -z "$IDENTITY" ]]; then
    echo "MACOS_SIGN_IDENTITY nicht gesetzt – DMG bleibt unsigniert."
    return
  fi
  codesign --force --timestamp --sign "$IDENTITY" "$dmg"
  codesign --verify --verbose=2 "$dmg"
}

notarize() {
  local file="$1"; shift
  if [[ -z "$IDENTITY" || -z "${APPLE_ID:-}" || -z "${APPLE_TEAM_ID:-}" || -z "${APPLE_APP_PASSWORD:-}" ]]; then
    echo "Notarisierung übersprungen (Signatur-Identität oder Apple-Zugangsdaten fehlen)."
    return
  fi

  echo "Notarisiere $(basename "$file") – das dauert meist 2–10 Minuten ..."
  local out
  out="$(mktemp)"
  if ! xcrun notarytool submit "$file" \
        --apple-id "$APPLE_ID" \
        --team-id "$APPLE_TEAM_ID" \
        --password "$APPLE_APP_PASSWORD" \
        --wait --timeout 45m --output-format json | tee "$out"; then
    echo "notarytool ist fehlgeschlagen." >&2
  fi

  local status id
  status="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("status",""))' "$out" || true)"
  id="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("id",""))' "$out" || true)"
  if [[ "$status" != "Accepted" ]]; then
    echo "Notarisierung NICHT akzeptiert (Status: ${status:-unbekannt})." >&2
    if [[ -n "$id" ]]; then
      echo "Apple-Protokoll:" >&2
      xcrun notarytool log "$id" \
        --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" \
        --password "$APPLE_APP_PASSWORD" >&2 || true
    fi
    exit 1
  fi

  # Ticket anheften, damit Gatekeeper auch offline nicht nachfragen muss.
  # Die Notarisierung der DMG deckt die enthaltene App mit ab, daher kann
  # auch die App in dist/ (für das ZIP) das Ticket bekommen.
  xcrun stapler staple "$file"
  for extra in "$@"; do
    xcrun stapler staple "$extra"
  done
  spctl --assess --type open --context context:primary-signature -vv "$file" || true
  for extra in "$@"; do
    spctl --assess --type execute -vv "$extra"
  done
}

cmd="${1:-}"; shift || true
case "$cmd" in
  app)      sign_app "$@" ;;
  dmg)      sign_dmg "$@" ;;
  notarize) notarize "$@" ;;
  *) echo "Aufruf: $0 app|dmg|notarize <Pfad> …" >&2; exit 2 ;;
esac
