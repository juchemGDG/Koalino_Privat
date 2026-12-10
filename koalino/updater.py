"""Hilfe → „Auf die neueste Version aktualisieren …“.

Fragt das neueste Release im öffentlichen Release-Repo ab, vergleicht es mit
``APP_VERSION`` und spielt – nach Rückfrage – das passende Paket ein:

- Windows (per Setup installiert): ``Koalino-Setup.exe`` wird geladen und nach
  dem Beenden von Koalino still in denselben Ordner installiert (pro Benutzer,
  keine Admin-Rechte), danach startet Koalino neu.
- macOS: ``Koalino-macos-app.zip`` wird geladen und entpackt; ein kleines
  Hilfsskript ersetzt nach dem Beenden das App-Bundle und startet es neu. Ist der
  Ordner der App nicht beschreibbar (z. B. direkt aus der DMG gestartet), wird
  stattdessen die DMG geladen und geöffnet.
- Linux: ``Koalino-linux-<arch>.tar.gz`` wird geladen und entpackt; das
  Hilfsskript tauscht nach dem Beenden den Programmordner aus.
- Windows-ZIP (portabel) und Start aus dem Quellcode: Download-Seite im Browser.
- Für alle Benutzer installiert (Softwareverteilung, z. B. opsi): Das Setup legt
  ``managed-install`` in den Programmordner; der Menüpunkt wird dann
  ausgeblendet, aktualisiert wird über die Softwareverteilung.

Der Austausch passiert erst, wenn Koalino beendet ist (laufende Dateien lassen
sich unter Windows nicht ersetzen). Das Hilfsskript wartet dazu auf das Ende
des Koalino-Prozesses. Eigene Daten (Einstellungen, Sketchbook, per pip
nachinstallierte Pakete) liegen außerhalb des Programmordners und bleiben
erhalten.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

from .config import APP_VERSION

RELEASE_REPO = "juchemGDG/Koalino"
LATEST_API = f"https://api.github.com/repos/{RELEASE_REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{RELEASE_REPO}/releases/latest"


# ──────────────────────────────────────────────────────────────────────────────
# Versionen und Release-Infos
# ──────────────────────────────────────────────────────────────────────────────

def parse_version(text: str) -> tuple[int, ...]:
    """``"v1.15.11"`` → ``(1, 15, 11)``. Anhänge wie ``-beta.1`` werden ignoriert."""
    core = text.strip().lstrip("vV").split("-", 1)[0].split("+", 1)[0]
    parts = []
    for p in core.split("."):
        m = re.match(r"\d+", p)
        if not m:
            break
        parts.append(int(m.group()))
    return tuple(parts)


def is_newer(remote: str, local: str = APP_VERSION) -> bool:
    r, l = parse_version(remote), parse_version(local)
    if not r:
        return False
    n = max(len(r), len(l))
    return r + (0,) * (n - len(r)) > l + (0,) * (n - len(l))


@dataclass
class ReleaseInfo:
    version: str
    page_url: str
    notes: str = ""
    assets: dict[str, str] = field(default_factory=dict)   # Name → Download-URL
    sizes: dict[str, int] = field(default_factory=dict)


def fetch_latest_release(timeout: float = 15) -> ReleaseInfo:
    """Neuestes (nicht vorab veröffentlichtes) Release abfragen."""
    import requests
    resp = requests.get(
        LATEST_API, timeout=timeout,
        headers={"Accept": "application/vnd.github+json",
                 "User-Agent": f"Koalino/{APP_VERSION}"})
    resp.raise_for_status()
    data = resp.json()
    assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}
    sizes = {a["name"]: int(a.get("size") or 0) for a in data.get("assets", [])}
    return ReleaseInfo(
        version=str(data.get("tag_name", "")).lstrip("vV"),
        page_url=data.get("html_url") or RELEASES_PAGE,
        notes=data.get("body") or "",
        assets=assets, sizes=sizes)


# ──────────────────────────────────────────────────────────────────────────────
# Wie ist Koalino installiert?
# ──────────────────────────────────────────────────────────────────────────────

WIN_SETUP = "win-setup"        # Inno-Setup-Installation
WIN_PORTABLE = "win-portable"  # entpacktes Windows-ZIP
MACOS_APP = "macos-app"        # Koalino.app, Ordner beschreibbar
MACOS_DMG = "macos-dmg"        # Koalino.app, Ordner nicht beschreibbar
LINUX_DIR = "linux-dir"        # entpacktes Linux-tar.gz, beschreibbar
LINUX_RO = "linux-readonly"    # Linux, Ordner nicht beschreibbar
SOURCE = "source"              # aus dem Quellcode gestartet
MANAGED = "managed"            # per Softwareverteilung (opsi) für alle Benutzer

# Legt installer.iss bei Installation mit /ALLUSERS in den Programmordner.
MANAGED_MARKER = "managed-install"


def _writable(path: Path) -> bool:
    return path.exists() and os.access(path, os.W_OK)


def app_location() -> Path:
    """Programmordner (Windows/Linux) bzw. ``Koalino.app`` (macOS)."""
    exe = Path(sys.executable).resolve()
    if sys.platform == "darwin":
        for parent in exe.parents:
            if parent.suffix == ".app":
                return parent
    return exe.parent


def is_managed(loc: Path | None = None) -> bool:
    """Zentral verteilt (opsi o. Ä.): Koalino aktualisiert sich nicht selbst."""
    if loc is None:
        if not getattr(sys, "frozen", False):
            return False
        loc = app_location()
    return (loc / MANAGED_MARKER).is_file()


def install_kind() -> str:
    if not getattr(sys, "frozen", False):
        return SOURCE
    loc = app_location()
    if is_managed(loc):
        return MANAGED
    if sys.platform == "win32":
        return WIN_SETUP if any(loc.glob("unins*.exe")) else WIN_PORTABLE
    if sys.platform == "darwin":
        if (loc.suffix == ".app" and "AppTranslocation" not in str(loc)
                and _writable(loc.parent) and _writable(loc)):
            return MACOS_APP
        return MACOS_DMG
    return LINUX_DIR if (_writable(loc.parent) and _writable(loc)) else LINUX_RO


def linux_arch() -> str:
    m = platform.machine().lower()
    return {"amd64": "x86_64", "arm64": "aarch64"}.get(m, m)


def asset_for(kind: str, arch: str | None = None) -> str | None:
    """Name des passenden Release-Pakets (``None``: nur Download-Seite öffnen)."""
    return {
        WIN_SETUP: "Koalino-Setup.exe",
        MACOS_APP: "Koalino-macos-app.zip",
        MACOS_DMG: "Koalino-macos.dmg",
        LINUX_DIR: f"Koalino-linux-{arch or linux_arch()}.tar.gz",
    }.get(kind)


def unpack_linux(archive: Path) -> Path:
    """Linux-Paket neben den alten Programmordner entpacken: dann ist der
    spätere Tausch ein schnelles Umbenennen auf demselben Dateisystem."""
    out = Path(tempfile.mkdtemp(prefix=".koalino-update-", dir=app_location().parent))
    with tarfile.open(archive) as tf:
        if hasattr(tarfile, "tar_filter"):
            tf.extractall(out, filter="tar")
        else:
            tf.extractall(out)
    new_dir = out / "Koalino"
    if not (new_dir / "Koalino").is_file():
        shutil.rmtree(out, ignore_errors=True)
        raise OSError("Im Paket wurde kein Koalino-Programm gefunden.")
    return new_dir


def unpack_macos(archive: Path) -> Path:
    out = archive.parent / "neu"
    out.mkdir()
    # ditto erhält Symlinks, Rechte und Signatur-Ressourcen des Bundles.
    subprocess.run(["ditto", "-x", "-k", str(archive), str(out)],
                   check=True, capture_output=True)
    app = out / "Koalino.app"
    if not (app / "Contents" / "MacOS").is_dir():
        raise OSError("Im Paket wurde keine Koalino.app gefunden.")
    return app


# ──────────────────────────────────────────────────────────────────────────────
# Austausch nach dem Beenden
# ──────────────────────────────────────────────────────────────────────────────

def _clean_env() -> dict:
    """Umgebung ohne die Bibliothekspfade, die der PyInstaller-Bootloader setzt
    (sie zeigen in den Ordner, der gleich ersetzt wird)."""
    env = dict(os.environ)
    for var in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        orig = env.pop(var + "_ORIG", None)
        if orig is not None:
            env[var] = orig
        else:
            env.pop(var, None)
    return env


def _sh_quote(s: str) -> str:
    return "'" + s.replace("'", "'\"'\"'") + "'"


def posix_swap_script(pid: int, current: str, new: str, launch: list[str]) -> str:
    """Shell-Skript: auf das Ende von ``pid`` warten, ``current`` durch ``new``
    ersetzen (alte Version bei Fehler zurückholen) und Koalino neu starten."""
    cur, nw = _sh_quote(current), _sh_quote(new)
    old = _sh_quote(current + ".alt")
    cmd = " ".join(_sh_quote(c) for c in launch)
    return f"""#!/bin/sh
# Koalino-Update: Programm nach dem Beenden austauschen.
i=0
while kill -0 {pid} 2>/dev/null && [ $i -lt 120 ]; do sleep 1; i=$((i+1)); done
sleep 1
rm -rf {old}
if mv {cur} {old}; then
  if mv {nw} {cur}; then
    rm -rf {old}
  else
    mv {old} {cur}
  fi
fi
rm -rf "$(dirname {nw})"
{cmd} >/dev/null 2>&1 &
rm -f "$0"
"""


def windows_setup_script(pid: int, setup: str, app_dir: str) -> str:
    """Batch-Skript: auf das Ende von ``pid`` warten, Setup still ausführen,
    Koalino neu starten. ``ping`` statt ``timeout``: Letzteres scheitert ohne
    Konsoleneingabe. Das Setup installiert pro Benutzer, ohne Admin-Rechte."""
    exe = str(PureWindowsPath(app_dir) / "Koalino.exe")
    return (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        ":warten\r\n"
        f'tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul\r\n'
        "if not errorlevel 1 (\r\n"
        "  ping -n 2 127.0.0.1 >nul\r\n"
        "  goto warten\r\n"
        ")\r\n"
        f'"{setup}" /SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS '
        f'/DIR="{app_dir}"\r\n'
        f'start "" "{exe}"\r\n'
        f'del "{setup}"\r\n'
        '(goto) 2>nul & del "%~f0"\r\n'
    )


def launch_swap(kind: str, prepared: str) -> None:
    """Startet das Hilfsskript, das nach dem Beenden von Koalino austauscht.
    Danach muss sich Koalino selbst beenden."""
    pid = os.getpid()
    loc = app_location()
    if kind == WIN_SETUP:
        script = Path(prepared).with_name("koalino-update.cmd")
        # UTF-8 (mit chcp 65001 im Skript): Pfade mit Umlauten im Benutzernamen.
        script.write_text(windows_setup_script(pid, prepared, str(loc)), encoding="utf-8")
        flags = (getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                 | getattr(subprocess, "CREATE_NO_WINDOW", 0))
        subprocess.Popen(["cmd.exe", "/c", str(script)], creationflags=flags,
                         close_fds=True, cwd=str(Path(prepared).parent),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        return
    if kind == MACOS_APP:
        launch = ["open", str(loc)]
    elif kind == LINUX_DIR:
        launch = [str(loc / "Koalino")]
    else:
        raise ValueError(kind)
    script = Path(tempfile.mkdtemp(prefix="koalino-update-sh-")) / "update.sh"
    script.write_text(posix_swap_script(pid, str(loc), prepared, launch), encoding="utf-8")
    script.chmod(0o755)
    subprocess.Popen(["/bin/sh", str(script)], start_new_session=True, close_fds=True,
                     env=_clean_env(), cwd=str(script.parent),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


def open_dmg(path: str) -> None:
    subprocess.Popen(["open", path], env=_clean_env())
