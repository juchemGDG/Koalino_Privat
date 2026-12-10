# Release-Builds (macOS / Windows / Linux)

Dieser Ordner enthaelt alles, um automatisch downloadbare Pakete zu bauen.

## Neue Version veroeffentlichen (Schnellanleitung)

Beispiel: Version `1.3.2`. Im Terminal des Codespace (Ordner `/workspaces/Koalino`):

1. Versionsnummer aendern in `koalino/config.py` (einzige Quelle der Wahrheit):
   `APP_VERSION = "1.3.2"`
2. Committen:
   ```bash
   git add koalino/config.py
   git commit -m "chore: Version 1.3.2"
   ```
3. Tag setzen (Name MUSS mit `v` beginnen und zur Version passen):
   ```bash
   git tag v1.3.2
   ```
4. Commit und Tag hochladen (zwei getrennte Pushes):
   ```bash
   git push origin main
   git push origin v1.3.2
   ```

Der Tag-Push startet GitHub Actions. Fortschritt: GitHub -> Reiter **Actions**.
Das fertige Release mit allen Download-Paketen erscheint unter GitHub -> **Releases**.

Ablauf im Hintergrund: Jeder Plattform-Build haengt seine Pakete direkt an ein
**Entwurfs-Release**; erst wenn Linux, macOS und Windows fertig sind, wird es
automatisch veroeffentlicht. Ein halbfertiges Release wird also nie sichtbar.
Schlaegt ein Build fehl, bleibt der Entwurf liegen -- nach dem Fix denselben
Workflow erneut starten, der Entwurf wird weiterbenutzt.

Hinweise:
- Tag-Name (`v1.3.2`) und `APP_VERSION` (`1.3.2`) muessen uebereinstimmen.
- Builds laufen in der Cloud, nicht im Codespace -- der darf danach geschlossen werden.
- Tag versehentlich falsch? Loeschen mit
  `git tag -d v1.3.2 && git push origin :refs/tags/v1.3.2`, dann neu setzen.

## Zielartefakte

- macOS: `Koalino-macos.dmg`
- Windows: `Koalino-Setup.exe` (Installer, empfohlen) und `Koalino-windows.zip` (portabel)
- Linux: `Koalino-linux-x86_64.tar.gz`
- opsi (Softwareverteilung, z. B. paedML Windows): `koalino_<version>-1.opsi`

## Lokal bauen

Voraussetzungen: Python 3.11+ und Plattform-spezifische Build-Umgebung.

- Linux:
  - `bash release/scripts/build_linux.sh`
- macOS:
  - `bash release/scripts/build_macos.sh`
- Windows (PowerShell):
  - `pwsh -File release/scripts/build_windows.ps1`
  - Fuer die `Koalino-Setup.exe` wird zusaetzlich [Inno Setup 6](https://jrsoftware.org/isdl.php) benoetigt.
    Fehlt es, wird nur das ZIP erstellt (das Skript bricht nicht ab). Auf den
    GitHub-Actions-Runnern (`windows-latest`) ist Inno Setup vorinstalliert.

Die fertigen Dateien landen in `release/downloads/<plattform>/`.

Alle Plattform-Builds nehmen standardmaessig eine eingebettete Python-Runtime
(inkl. pip und tkinter) mit ins Paket auf und pruefen am Ende, dass das
gebuendelte `python`/`pip` tatsaechlich startet. Abschalten (z. B. fuer
schnelle lokale Test-Builds):

- Linux: `INCLUDE_RUNTIME=0 bash release/scripts/build_linux.sh`
- macOS: `INCLUDE_RUNTIME=0 bash release/scripts/build_macos.sh`
- Windows: `pwsh -File release/scripts/build_windows.ps1 -SkipRuntime`

Hinweis: Die Runtime vergroessert die Downloadpakete deutlich, macht den Start
aber unabhaengig von einer vorinstallierten Python-Installation auf
Zielsystemen.

## kubix in der Runtime

Die Lernbibliothek [kubix](https://github.com/juchemGDG/kubix) (Menü *Python →
kubix-Aufgaben*) wird nicht von PyPI geholt, sondern im Build aus dem
Repository in die mitgelieferte Runtime installiert: Der Workflow checkt es nach
`_kubix/` aus und setzt `KUBIX_SRC`; `create_embedded_runtime.sh/.ps1`
installieren es per `pip install`. Ohne `KUBIX_SRC` (z. B. lokale Builds) wird es
uebersprungen, Koalino bietet dann die Installation per pip-Manager an. Dazu
kommt `pygame` (~36 MB, ~800 Dateien) in `requirements-runtime.txt`.

## macOS: Signieren und Notarisieren

`release/scripts/sign_macos.sh` signiert das App-Bundle mit dem
Developer-ID-Zertifikat (Hardened Runtime, Zeitstempel, jede Binaerdatei
einzeln – auch die der eingebetteten Runtime), signiert die DMG, laesst sie von
Apple notarisieren und heftet das Ticket an DMG und App. Entitlements:
`release/macos/entitlements.plist` (JIT fuer QtWebEngine, Laden von per pip
nachinstallierten Paketen durch das mitgelieferte Python).

Fehlen Zertifikat oder Zugangsdaten, wird wie frueher ad hoc signiert und nicht
notarisiert – der Build bricht nicht ab.

GitHub-Secrets (Repo → Settings → Secrets and variables → Actions):

| Secret | Inhalt |
|---|---|
| `MACOS_CERT_P12` | „Developer ID Application“-Zertifikat **mit privatem Schluessel** als .p12, base64-kodiert (`base64 -i cert.p12 \| pbcopy`) |
| `MACOS_CERT_PASSWORD` | Passwort, das beim Export der .p12 vergeben wurde |
| `APPLE_ID` | Apple-ID (E-Mail) des Developer-Accounts |
| `APPLE_TEAM_ID` | 10-stellige Team-ID (developer.apple.com → Membership) |
| `APPLE_APP_PASSWORD` | App-spezifisches Passwort von account.apple.com (nicht das Apple-ID-Passwort) |

Lokal signieren: `MACOS_SIGN_IDENTITY="Developer ID Application: … (TEAMID)"`
(plus die drei `APPLE_*`-Variablen fuer die Notarisierung) setzen und
`build_macos.sh` wie gewohnt aufrufen.

## Eingebettete Python-Runtime (Hybrid-Modus)

Fuer Schulserver oder Umgebungen ohne zuverlaessige Python-Installation kann
eine Runtime im Projektordner unter `python_runtime/` erzeugt werden. Beim Start
nutzt Koalino diese Runtime bevorzugt automatisch, und in den Einstellungen
wird sie als Standard-Interpreter vorausgewaehlt.

Die Runtime basiert auf
[python-build-standalone](https://github.com/astral-sh/python-build-standalone)
(vollstaendig eigenstaendiges, verschiebbares CPython inkl. tkinter und pip).
Ein venv ist dafuer ungeeignet: es verlinkt nur auf das Python des
Build-Rechners und ist auf anderen Rechnern kaputt.

- Linux/macOS:
  - `bash release/scripts/create_embedded_runtime.sh --force`
- Windows (PowerShell):
  - `pwsh -File release/scripts/create_embedded_runtime.ps1 -Force`

Optionen:

- Ohne Zusatzpakete (nur Python + pip):
  - `--skip-requirements` (Shell) bzw. `-SkipRequirements` (PowerShell)
- Andere Paketliste (Standard: `release/requirements-runtime.txt`):
  - `--requirements <datei>` (Shell) bzw. `-Requirements <datei>` (PowerShell)
- Python-Version/Release uebersteuern: Umgebungsvariablen `PBS_PYTHON_VERSION`
  und `PBS_RELEASE` (Standard: 3.14.6 / 20260623).

Hinweise:

- Die Runtime enthaelt nur die Pakete aus `release/requirements-runtime.txt`
  (fuer Schueler-Programme, z. B. `pyserial`, `requests`) – die IDE selbst
  laeuft aus dem PyInstaller-Bundle. Weitere Pakete lassen sich ueber den
  Pip-Manager der IDE nachinstallieren.
- `python_runtime/` ist in `.gitignore` eingetragen und wird nicht ins Repo committed.

## Entwickler-Werkzeug: Claude-Terminal (`KOALINO_DEV_TOOLS`)

`Ctrl+Alt+Shift+C` oeffnet ein eingebettetes Terminal mit der `claude`-CLI im
Sketchbook-Ordner. Das gibt es **nur**, wenn die Umgebungsvariable
`KOALINO_DEV_TOOLS=1` gesetzt ist (und `claude` installiert ist, nicht unter Windows).
Ohne die Variable werden Panel, Kuerzel und der Import von `terminal_panel`/`pyte`
ganz ausgelassen.

- Aus dem Quellcode: `pip install -r requirements-dev.txt` (dort steht `pyte`), dann
  `KOALINO_DEV_TOOLS=1 python start.py`.
- Der Release-Build liefert es nicht mit: `pyte` steht nicht in `requirements.txt`
  bzw. `requirements.lock`, und `release/pyinstaller.spec` schliesst `pyte` und
  `koalino.terminal_panel` aus. Ist die Variable dort gesetzt, bleibt das Werkzeug
  einfach aus (Hinweis im Absturzprotokoll).

## Lock-Datei (`requirements.lock`)

Die Release-Skripte (`build_linux.sh`, `build_macos.sh`, `build_windows.ps1`) und damit
auch `release-build.yml` installieren aus `requirements.lock` statt aus
`requirements.txt`. Die Datei enthaelt alle Pakete der IDE **und** der Build-Werkzeuge
(`release/requirements-build.txt`) samt Unterpaketen mit exakter Version, fuer Python 3.11.
Plattformabhaengige Pakete (z. B. `pefile` nur Windows, `macholib` nur macOS) tragen einen
Marker, die Datei gilt also fuer alle Release-Plattformen. Fuer die Entwicklung bleibt
`requirements.txt` (mit `>=`) massgeblich.

**Lock-Datei aktualisieren** (nur mit [uv](https://docs.astral.sh/uv/), `pip install uv`):

```bash
uv pip compile requirements.txt release/requirements-build.txt \
    --universal --python-version 3.11 --no-annotate --no-header -o /tmp/neu.lock
```

Die Ausgabe ersetzt die Paketzeilen in `requirements.lock` (der Kommentarkopf bleibt).
Einzelne Pakete gezielt anheben: Zeile in `requirements.lock` aendern und mit
`uv pip compile … -c requirements.lock` pruefen. Alternativ nach einem Test in einer
frischen venv `pip freeze` – dann fehlen aber die Plattform-Marker (`pefile`,
`macholib`, `pywin32-ctypes`, `colorama`), die von Hand ergaenzt werden muessen.

> **Nach jedem Aktualisieren ist ein Testbuild auf allen drei Plattformen noetig**
> (Linux x86_64 und ARM, macOS, Windows): Actions → *Build Release Packages* →
> *Run workflow*. Erst wenn alle Builds gruen sind und die App startet, committen.

## opsi-Paket (Softwareverteilung)

Fuer Schulen mit opsi (z. B. paedML Windows) haengt der Workflow zusaetzlich
`koalino_<version>-1.opsi` an das Release (Job `build-opsi`). Das Paket enthaelt
die normale `Koalino-Setup.exe` aus `build-windows` und die Vorlage aus
`release/opsi/` (`OPSI/control.toml`, `CLIENT_DATA/*.opsiscript`). Gebaut wird
mit `opsi-makepackage` (Paket `opsi-utils` aus dem opsi-4.3-Repository) ueber
`release/scripts/build_opsi.sh`. Der Job ist `continue-on-error`: Scheitert er,
erscheint das Release trotzdem, nur ohne opsi-Paket.

- **Installation:** `setup.opsiscript` ruft das Setup still mit `/ALLUSERS` auf.
  Koalino landet in `C:\Program Files\Koalino`, Startmenue-Eintrag fuer alle.
  Ohne `/ALLUSERS` installiert das Setup wie bisher pro Benutzer ohne Admin-Rechte.
- **Updates:** Bei `/ALLUSERS` legt das Setup `managed-install` in den
  Programmordner. Koalino blendet dann *Hilfe → Auf die neueste Version
  aktualisieren* aus (`updater.is_managed()`); aktualisiert wird, indem die neue
  Paketversion in opsi eingespielt und auf `setup` gesetzt wird.
- **Properties:** `desktop-icon` (Desktop-Verknuepfung) und `associate-py`
  (Koalino unter „Oeffnen mit“ fuer `.py`), beide standardmaessig aus.
- **Deinstallation:** `uninstall.opsiscript` ruft den Inno-Deinstaller aus dem
  HKLM-Uninstall-Schluessel (AppId aus `installer.iss`) auf. Benutzerdaten
  (Einstellungen, Sketchbook) bleiben im Profil erhalten.
- **Versionen:** Produktversion = `APP_VERSION` (opsi erlaubt nur Buchstaben,
  Ziffern, Punkte: `1.18.0-beta.1` → `1.18.0.beta.1`), Paketversion `1`
  (`OPSI_PACKAGE_VERSION`, nur fuer einen Neubau bei gleicher Koalino-Version).
- **Einspielen auf dem opsi-Server:** `opsi-package-manager -i koalino_<version>-1.opsi`
  (oder ueber opsi-configed / die paedML-Oberflaeche).

## Datenschutz-Hinweise im Release-Repo

Der Über-Dialog verlinkt auf `https://github.com/juchemGDG/Koalino/blob/main/docs/datenschutz.md`.
Bei **Tag-Builds** (`v*`) kopiert der Workflow nach dem Veroeffentlichen des Releases
`docs/datenschutz.md` per GitHub-API in den Branch `main` von `juchemGDG/Koalino`
(`release/scripts/sync_public_docs.sh`, gleiches Token `RELEASE_REPO_TOKEN` wie der
Upload). Nur bei geaendertem Inhalt entsteht ein Commit. Der Schritt ist
`continue-on-error`: Scheitert er (z. B. geschuetzter Branch), bleibt das Release
gueltig, und die Datei muss von Hand nachgezogen werden.

Weitere Dateien lassen sich im Workflow-Schritt als zusaetzliche Argumente angeben.
Das Token braucht dafuer Schreibrecht auf den **Inhalt** von `juchemGDG/Koalino`.

## GitHub Actions

Die Workflow-Datei liegt in `.github/workflows/release-build.yml` und baut die Artefakte automatisch fuer alle drei Plattformen:

- manuell per `workflow_dispatch`
- automatisch bei Tags wie `v1.2.3`

Bei Tag-Builds werden die Dateien zusaetzlich als GitHub-Release-Assets hochgeladen.
Das opsi-Paket entsteht im Job `build-opsi` nach dem Windows-Build (siehe oben).
