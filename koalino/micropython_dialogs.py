"""MicroPython-Dialoge: Flash-Dialog & Bibliotheks-Manager."""
import os
import sys
from pathlib import Path

import requests
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QProgressBar, QFileDialog, QTextEdit,
    QGroupBox, QRadioButton, QLineEdit, QListWidget,
    QListWidgetItem, QSplitter, QMessageBox, QWidget, QFormLayout, QDialogButtonBox,
)
from PyQt6.QtGui import QColor

from . import ap_password, ipad_wlan
from .qt_utils import ThemedComboBox
from .config import THEME, SUPPORTED_BOARDS, LIB_REPO_ZIP, python_executable, tool_command, python_env, is_embedded_python
from .net_hints import with_network_hint

MICROBIT_V2_RELEASES_API = "https://api.github.com/repos/microbit-foundation/micropython-microbit-v2/releases/latest"


def find_microbit_drive() -> str | None:
    import sys
    if sys.platform == "darwin":
        for name in os.listdir("/Volumes"):
            if name.upper() == "MICROBIT":
                return f"/Volumes/{name}"
    elif sys.platform == "win32":
        import string
        import ctypes
        for letter in string.ascii_uppercase:
            drive = f"{letter}:\\"
            label_buf = ctypes.create_unicode_buffer(261)
            ctypes.windll.kernel32.GetVolumeInformationW(
                drive, label_buf, 261, None, None, None, None, 0
            )
            if label_buf.value.upper() == "MICROBIT":
                return drive
    else:
        import getpass
        for base in [f"/media/{getpass.getuser()}", "/media", "/run/media"]:
            if os.path.isdir(base):
                for sub in os.listdir(base):
                    if sub.upper() == "MICROBIT":
                        return os.path.join(base, sub)
                    subpath = os.path.join(base, sub)
                    if os.path.isdir(subpath):
                        for entry in os.listdir(subpath):
                            if entry.upper() == "MICROBIT":
                                return os.path.join(subpath, entry)
    return None


def detect_microbit_variant_from_drive(drive: str | None) -> tuple[str | None, str]:
    """Erkennt micro:bit-Hardwarevariante (v1/v2) über DETAILS/INFO-Dateien."""
    if not drive:
        return None, "Kein MICROBIT-Laufwerk gefunden"

    detail_files = (
        "DETAILS.TXT",
        "details.txt",
        "INFO_UF2.TXT",
        "info_uf2.txt",
    )
    text = ""
    source = ""
    for name in detail_files:
        p = os.path.join(drive, name)
        if os.path.isfile(p):
            try:
                text = Path(p).read_text(encoding="utf-8", errors="ignore")
                source = name
                break
            except OSError:
                continue

    if not text:
        return None, "DETAILS/INFO-Datei nicht lesbar"

    low = text.lower()
    import re
    m = re.search(r"unique\s*id\s*:\s*([0-9a-f]+)", low)
    if m:
        uid = m.group(1)
        if uid.startswith("9904"):
            return "v2", f"{source}: Unique ID {uid[:8]}..."
        if uid.startswith("9900"):
            return "v1", f"{source}: Unique ID {uid[:8]}..."

    if "nrf52833" in low or "micro:bit v2" in low or "microbit v2" in low:
        return "v2", f"{source}: nRF52833/v2-Hinweis"
    if "nrf51822" in low or "nrf51" in low or "micro:bit v1" in low or "microbit v1" in low:
        return "v1", f"{source}: nRF51/v1-Hinweis"

    return None, f"{source}: Variante nicht eindeutig erkennbar"

# ──────────────────────────────────────────────────────────────────────────────
# Hilfsstil
# ──────────────────────────────────────────────────────────────────────────────
def _dialog_style():
    return f"""
        QDialog, QWidget {{
            background: {THEME['bg_mid']};
            color: {THEME['text']};
        }}
        QGroupBox {{
            border: 1px solid {THEME['border']};
            border-radius: 6px;
            margin-top: 8px;
            padding: 8px;
            color: {THEME['text_dim']};
            font-size: 11px;
        }}
        QGroupBox::title {{
            subcontrol-origin: margin;
            left: 8px;
            color: {THEME['accent']};
        }}
        QComboBox, QLineEdit {{
            background: {THEME['bg_dark']};
            color: {THEME['text']};
            border: 1px solid {THEME['border']};
            border-radius: 4px;
            padding: 4px 8px;
        }}
        QComboBox::drop-down {{ border: none; }}
        QPushButton {{
            background: {THEME['bg_panel']};
            color: {THEME['text']};
            border: 1px solid {THEME['border']};
            border-radius: 5px;
            padding: 6px 14px;
        }}
        QPushButton:hover {{
            background: {THEME['accent']};
            color: white;
            border: 1px solid {THEME['accent']};
        }}
        QPushButton:disabled {{
            background: {THEME['bg_dark']};
            color: {THEME['text_dim']};
        }}
        QListWidget {{
            background: {THEME['bg_dark']};
            color: {THEME['text']};
            border: 1px solid {THEME['border']};
            border-radius: 4px;
        }}
        QListWidget::item:selected {{
            background: {THEME['accent']};
            color: white;
        }}
        QTextEdit {{
            background: {THEME['terminal_bg']};
            color: {THEME['terminal_text']};
            border: 1px solid {THEME['border']};
            border-radius: 4px;
            font-family: 'JetBrains Mono', Consolas, monospace;
            font-size: 11px;
        }}
        QProgressBar {{
            background: {THEME['bg_dark']};
            border: 1px solid {THEME['border']};
            border-radius: 4px;
            height: 10px;
        }}
        QProgressBar::chunk {{
            background: {THEME['accent']};
            border-radius: 4px;
        }}
        QRadioButton {{ color: {THEME['text']}; spacing: 6px; }}
        QRadioButton::indicator {{
            width: 14px; height: 14px; border-radius: 8px;
            border: 2px solid {THEME['text_dim']}; background: {THEME['bg_dark']};
        }}
        QRadioButton::indicator:hover {{ border-color: {THEME['accent']}; }}
        QRadioButton::indicator:checked {{
            border: 2px solid {THEME['accent']};
            background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
                stop:0 {THEME['accent']}, stop:0.5 {THEME['accent']},
                stop:0.6 {THEME['bg_dark']}, stop:1 {THEME['bg_dark']});
        }}
        QCheckBox {{ color: {THEME['text']}; spacing: 6px; }}
        QLabel {{ color: {THEME['text']}; }}
    """


# ──────────────────────────────────────────────────────────────────────────────
# esptool-Ausgabe deuten
# ──────────────────────────────────────────────────────────────────────────────
# Zeilen, die esptool (v4 und v5) ausgibt, sobald die Verbindung zum Bootloader steht.
_ESPTOOL_CONNECTED = ("Connected to ", "Chip is ", "Chip type:", "Detecting chip type")


def _esptool_connected(line: str) -> bool:
    return line.strip().startswith(_ESPTOOL_CONNECTED)


BOOT_MODE_HELP = (
    "Der Controller ist nicht in den Flash-Modus gegangen. So klappt es:\n\n"
    "Board mit zwei Tasten (BOOT und RST/EN):\n"
    "  1. BOOT gedrückt halten\n"
    "  2. RST (bzw. EN) kurz drücken und wieder loslassen\n"
    "  3. BOOT loslassen\n"
    "  4. „Jetzt flashen“ klicken\n\n"
    "Board mit nur einer Taste (BOOT):\n"
    "  1. USB-Kabel abziehen\n"
    "  2. BOOT gedrückt halten und das Kabel wieder einstecken\n"
    "  3. BOOT loslassen\n"
    "  4. Port mit ↻ neu wählen und „Jetzt flashen“ klicken\n\n"
    "Alternativ: BOOT gedrückt halten, „Jetzt flashen“ klicken und erst loslassen, "
    "wenn in der Konsole „Verbunden“ steht.\n"
    "Klappt es immer noch nicht: anderes USB-Kabel probieren – manche Kabel "
    "können nur laden, keine Daten übertragen."
)


def esptool_error_hint(returncode: int, output: str) -> str:
    """Macht aus einem gescheiterten esptool-Lauf eine Meldung mit Lösungsweg."""
    low = output.lower()
    head = f"Fehler (Code {returncode})"
    if "wrong chip argument" in low or "this chip is" in low:
        line = next((ln.strip() for ln in output.splitlines() if "This chip is" in ln), "")
        return (f"{head}: Falsches Board gewählt.\n{line}\n\n"
                "Bitte oben im Dialog das passende Board auswählen und erneut flashen.")
    if any(s in low for s in ("could not open port", "resource busy", "access is denied",
                              "permissionerror", "errno 16")):
        return (f"{head}: Der Port ist belegt.\n\n"
                "Läuft noch ein Programm oder ist ein anderes Fenster (z. B. Serieller "
                "Monitor) mit dem Controller verbunden? Bitte schließen und erneut versuchen.")
    if returncode == 2 or "failed to connect" in low or "no serial data" in low \
            or "wrong boot mode" in low or "invalid head of packet" in low:
        return f"{head}: Keine Verbindung zum Controller.\n\n{BOOT_MODE_HELP}"
    return head


# ──────────────────────────────────────────────────────────────────────────────
# Flash-Worker
# ──────────────────────────────────────────────────────────────────────────────
class FlashWorker(QThread):
    log = pyqtSignal(str)
    progress = pyqtSignal(int)
    done = pyqtSignal(bool, str)

    def __init__(self, board: str, port: str, firmware_path: str):
        super().__init__()
        self.board = board
        self.port = port
        self.firmware_path = firmware_path

    def run(self):
        import subprocess
        self.log.emit(f"Flashe {self.board} auf {self.port} ...\n")
        self.progress.emit(10)
        board_info = SUPPORTED_BOARDS.get(self.board, {})
        flash_cmd = board_info.get("flash_cmd", "esp32")
        if flash_cmd == "esp32":
            self.log.emit("Der gesamte Flash wird zuerst gelöscht – "
                          "alle Dateien auf dem Board gehen dabei verloren.\n")
        else:
            self.log.emit("Hinweis: Nur die Firmware wird ersetzt – Dateien und Bibliotheken "
                          "auf dem Board bleiben erhalten.\n")
        baud = board_info.get("baud", 115200)

        # "-e" / --erase-all löscht vor dem Schreiben den kompletten Flash
        # (inkl. Dateisystem), sodass ein sauberer, leerer Controller entsteht.
        if flash_cmd == "esp32":
            # Chip-Typ und Bootloader-Offset kommen aus der Board-Definition, weil
            # sie sich je ESP-Variante unterscheiden (z. B. ESP32 → esp32/0x1000,
            # ESP32-C3 → esp32c3/0x0). Defaults = originaler ESP32.
            chip = board_info.get("chip", "esp32")
            offset = board_info.get("flash_offset", "0x1000")
            cmd = [
                *tool_command("esptool"),
                "--chip", chip,
                "--port", self.port,
                "--baud", str(baud),
                "write_flash", "-e", "-z", offset,
                self.firmware_path,
            ]
        elif flash_cmd == "rp2":
            self._flash_pico()
            return
        elif flash_cmd == "microbit":
            self._flash_microbit()
            return
        else:
            cmd = [*tool_command("esptool"), "--port", self.port,
                   "write_flash", "-e", "0x0", self.firmware_path]

        try:
            import re, time
            self.progress.emit(30)
            # Gedenksekunde vor dem Verbinden: Wer den Knopf erst nach dem Klick
            # drückt, hat so noch Zeit – das Board wird gleich beim Verbinden
            # zurückgesetzt, und genau dann muss BOOT gedrückt sein.
            self.log.emit("Falls dein Board es braucht: BOOT-Taste jetzt gedrückt halten …\n")
            time.sleep(1.0)
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
            )
            # esptool gibt Zeilen wie "Writing at 0x... ] 31.3% 360448/1152806 bytes..."
            # aus – den echten Prozentwert auf den Fortschrittsbalken (30–99 %) mappen.
            pct_re = re.compile(r"(\d+(?:\.\d+)?)\s*%")
            # Blockweise statt zeilenweise lesen: „Connecting....“ endet erst mit
            # dem Zeilenumbruch, wenn die Verbindung steht oder gescheitert ist.
            # Zeilenweise käme der Hinweis zu spät, um BOOT richtig loszulassen.
            buf = ""
            output: list[str] = []
            connecting_shown = connected_shown = False

            def _connecting_hint(text: str):
                nonlocal connecting_shown
                if not connecting_shown and "Connecting" in text:
                    connecting_shown = True
                    self.log.emit("Connecting … BOOT-Taste weiter gedrückt halten, "
                                  "bis „Verbunden“ erscheint.\n")

            def _handle_line(line: str):
                nonlocal connected_shown
                if not line.strip():
                    return
                output.append(line)
                self.log.emit(line + "\n")
                _connecting_hint(line)
                if not connected_shown and _esptool_connected(line):
                    connected_shown = True
                    self.log.emit("✓ Verbunden – du kannst die BOOT-Taste jetzt loslassen.\n")
                m = pct_re.search(line)
                if m:
                    frac = min(max(float(m.group(1)), 0.0), 100.0) / 100.0
                    self.progress.emit(30 + int(frac * 69))

            fd = proc.stdout.fileno()
            while True:
                chunk = os.read(fd, 1024)
                if not chunk:
                    break
                buf += chunk.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    _handle_line(line)
                _connecting_hint(buf)
            if buf:
                _handle_line(buf)
            proc.wait()
            self.progress.emit(100)
            if proc.returncode == 0:
                if flash_cmd == "esp32":
                    self._wait_until_ready()
                self.done.emit(True, "Flash erfolgreich!")
            else:
                self.done.emit(False, esptool_error_hint(proc.returncode, "\n".join(output)))
        except FileNotFoundError:
            self.done.emit(False, "esptool nicht gefunden. Bitte installieren: pip install esptool")
        except Exception as e:
            self.done.emit(False, str(e))

    def _wait_until_ready(self):
        """Wartet nach dem Flashen, bis MicroPython die Raw-REPL annimmt.

        Nach dem Löschen des gesamten Flashs formatiert MicroPython beim ersten
        Start das Dateisystem (mehrere Sekunden); bei CP210x-Adaptern kommt der
        Reset durch DTR/RTS beim Öffnen des Ports dazu. Ein mpremote-Aufruf direkt
        nach dem Flashen scheitert sonst mit "could not enter raw repl".
        """
        import subprocess, time
        self.log.emit("Warte, bis der Controller gestartet ist ...\n")
        time.sleep(3)
        for _ in range(8):
            try:
                r = subprocess.run(
                    [*tool_command("mpremote"), "connect", self.port, "exec", "pass"],
                    capture_output=True, text=True, timeout=15,
                )
                if r.returncode == 0:
                    return
            except Exception:
                pass
            time.sleep(2)
        self.log.emit("Hinweis: Der Controller meldet sich noch nicht. Falls danach ein "
                      "Fehler erscheint: USB-Kabel kurz abziehen und wieder einstecken.\n")

    # ------------------------------------------------------------------
    # Pico: UF2 automatisch auf das BOOTSEL-Laufwerk kopieren
    # ------------------------------------------------------------------
    # Bekannte BOOTSEL-Laufwerksnamen für alle Pico-Varianten
    _PICO_VOLUME_PREFIXES = (
        "RPI-RP2",   # Pico 1 (RP2040)
        "RP2350",    # Pico 2 / Pico 2W (RP2350)
        "RPI-RP2W",  # mögliche Variante
    )

    def _find_pico_drive(self) -> str | None:
        """Sucht das BOOTSEL-Laufwerk (RPI-RP2, RP2350, ...)."""
        import sys, os
        candidates = []

        def _matches(name: str) -> bool:
            n = name.upper()
            return any(n.startswith(p) for p in self._PICO_VOLUME_PREFIXES)

        if sys.platform == "darwin":
            for name in os.listdir("/Volumes"):
                if _matches(name):
                    candidates.append(f"/Volumes/{name}")
        elif sys.platform == "win32":
            import string, ctypes
            for letter in string.ascii_uppercase:
                drive = f"{letter}:\\"
                if ctypes.windll.kernel32.GetDriveTypeW(drive) == 2:
                    label_buf = ctypes.create_unicode_buffer(261)
                    ctypes.windll.kernel32.GetVolumeInformationW(
                        drive, label_buf, 261, None, None, None, None, 0
                    )
                    if _matches(label_buf.value):
                        candidates.append(drive)
        else:
            import getpass
            for base in [f"/media/{getpass.getuser()}", "/media", "/run/media"]:
                if os.path.isdir(base):
                    for sub in os.listdir(base):
                        if _matches(sub):
                            candidates.append(os.path.join(base, sub))
                        subpath = os.path.join(base, sub)
                        if os.path.isdir(subpath):
                            for entry in os.listdir(subpath):
                                if _matches(entry):
                                    candidates.append(os.path.join(subpath, entry))
        return candidates[0] if candidates else None

    # UF2-Familien-IDs (https://github.com/microsoft/uf2)
    _UF2_RP2040 = 0xE48BFF56
    _UF2_RP2350 = {0xE48BFF57, 0xE48BFF59, 0xE48BFF5A}   # absolut, ARM-S, RISC-V

    def _detect_bootsel_chip(self, drive: str) -> str | None:
        """Liest INFO_UF2.TXT des Bootloaders (Model/Board-ID) und liefert 'RP2350', 'RP2040' oder None."""
        import os
        for name in ("INFO_UF2.TXT", "info_uf2.txt"):
            try:
                with open(os.path.join(drive, name), "r", errors="replace") as f:
                    info = f.read()
            except OSError:
                continue
            first = " ".join(info.splitlines()[:4])
            self.log.emit("INFO_UF2: " + " | ".join(info.splitlines()[:3]) + "\n")
            up = first.upper()
            if "RP2350" in up:
                return "RP2350"
            if "RP2040" in up or "RPI-RP2" in up:
                return "RP2040"
        return None

    def _check_uf2(self, fw: str, drive: str) -> str | None:
        """Prüft Datei und Chip-Familie. Ein UF2 für den falschen Chip (oder eine
        defekte/unvollständige Datei) wird vom Bootloader kommentarlos verworfen:
        Das Laufwerk verschwindet wie bei Erfolg, auf dem Pico ändert sich aber nichts."""
        import os, struct
        try:
            size = os.path.getsize(fw)
            with open(fw, "rb") as f:
                head = f.read(512)
        except OSError as e:
            return f"Firmware-Datei nicht lesbar: {e}"
        if size < 512 or size % 512 or len(head) < 512:
            return ("Die Firmware-Datei ist unvollständig oder keine UF2-Datei "
                    f"({size} Bytes). Bitte erneut herunterladen.")
        m0, m1, _flags, _addr, _n, _blk, _total, family = struct.unpack("<8I", head[:32])
        if m0 != 0x0A324655 or m1 != 0x9E5D5157:
            return "Die Datei ist keine gültige UF2-Datei (evtl. wurde eine Webseite statt der Firmware geladen)."
        chip = self._detect_bootsel_chip(drive)
        fam_name = ('RP2350' if family in self._UF2_RP2350 else
                    'RP2040' if family == self._UF2_RP2040 else '?')
        self.log.emit(f"UF2-Familie: 0x{family:08X} ({fam_name}), "
                      f"Laufwerk: {os.path.basename(drive)}, erkannter Chip: {chip or 'unbekannt'}\n")
        # Nur bei eindeutiger Erkennung (INFO_UF2.TXT) blockieren – der Laufwerksname
        # allein ist unzuverlässig und führte zu falschen „RP2040“-Meldungen.
        if chip == "RP2350" and family == self._UF2_RP2040:
            return ("Diese Firmware ist für den Raspberry Pi Pico (RP2040), das Gerät ist aber ein "
                    "Pico 2 / 2W (RP2350). Bitte als Board „RPI Pico 2W“ wählen.")
        if chip == "RP2040" and family in self._UF2_RP2350:
            return ("Diese Firmware ist für den Pico 2 / 2W (RP2350), das Gerät meldet sich aber als "
                    "RP2040. Bitte das passende Board wählen.")
        return None

    def _flash_pico(self):
        import time
        self.log.emit("Suche Raspberry Pi Pico im BOOTSEL-Modus ...\n")
        self.progress.emit(10)

        # Bis zu 20 Sekunden warten, damit Schüler den BOOTSEL noch drücken können
        drive = None
        for i in range(20):
            drive = self._find_pico_drive()
            if drive:
                break
            # Aktuell gemountete Laufwerke anzeigen zur Diagnose
            if sys.platform == "darwin":
                volumes = os.listdir("/Volumes")
                self.log.emit(f"  Warte ... ({i+1}/20) – Laufwerke: {', '.join(volumes)}\n")
            else:
                self.log.emit(f"  Warte ... ({i+1}/20) – Pico im BOOTSEL-Modus anschließen!\n")
            self.progress.emit(10 + i)
            time.sleep(1)

        if not drive:
            self.done.emit(
                False,
                "Kein Pico im BOOTSEL-Modus gefunden!\n\n"
                "Bitte:\n"
                "1. BOOTSEL-Taste auf dem Pico gedrückt halten\n"
                "2. USB-Kabel anschließen\n"
                "3. Taste loslassen\n"
                "4. Erneut versuchen."
            )
            return

        self.log.emit(f"Pico gefunden: {drive}\n")
        self.progress.emit(50)

        fw = self.firmware_path
        if not fw.lower().endswith(".uf2"):
            self.done.emit(False, "Für den Raspberry Pi Pico wird eine .uf2-Datei benötigt!")
            return

        problem = self._check_uf2(fw, drive)
        if problem:
            self.done.emit(False, problem)
            return

        try:
            import os, sys, time, subprocess as _sp
            fw_size = os.path.getsize(fw)
            dest = os.path.join(drive, os.path.basename(fw))
            self.log.emit(f"Kopiere {os.path.basename(fw)} ({fw_size // 1024} KB) → {drive} ...\n")

            if sys.platform == "darwin":
                # macOS: Python open() hängt auf USB-FAT-Volumes (bekanntes Problem).
                # /bin/cp nutzt fcopyfile() auf Kernel-Ebene – zuverlässiger.
                # -X: keine erweiterten Attribute – sonst landen „._“-Dateien auf dem FAT-Laufwerk
                self.log.emit("(macOS: verwende /bin/cp -X)\n")
                proc = _sp.Popen(
                    ["/bin/cp", "-X", fw, dest],
                    stderr=_sp.PIPE, stdout=_sp.PIPE
                )
                deadline = time.monotonic() + 90
                timed_out = False
                while proc.poll() is None:
                    if time.monotonic() > deadline:
                        proc.kill()
                        proc.wait()
                        timed_out = True
                        break
                    elapsed_frac = 1 - max(0, deadline - time.monotonic()) / 90
                    self.progress.emit(int(51 + elapsed_frac * 44))
                    time.sleep(0.4)

                if timed_out:
                    if not os.path.exists(drive):
                        # Pico hat sich neu gestartet → Laufwerk verschwunden = Erfolg
                        self.progress.emit(100)
                        self.log.emit("✓ Pico hat sich neu gestartet (Laufwerk verschwunden).\n")
                        self.done.emit(True, "Flash erfolgreich! Pico startet neu.")
                    else:
                        self.done.emit(False, "Zeitüberschreitung (90 s). Pico hat nicht reagiert.\n"
                                       "Bitte BOOTSEL-Modus erneut aktivieren und nochmal versuchen.")
                    return

                rc = proc.returncode
                stderr_out = proc.stderr.read().decode(errors="replace").strip()
                drive_still_there = os.path.exists(drive)

                if rc == 0 or not drive_still_there:
                    # rc=0: normaler Erfolg; Laufwerk weg: Pico hat sich nach dem Flash neu gestartet
                    self.progress.emit(100)
                    if not drive_still_there:
                        self.log.emit("✓ Pico hat sich neu gestartet (Laufwerk verschwunden).\n")
                    else:
                        self.log.emit("✓ Datei erfolgreich übertragen.\n")
                    self.log.emit("Pico startet automatisch neu mit der neuen Firmware.\n")
                    self.done.emit(True, "Flash erfolgreich! Pico startet neu.")
                else:
                    self.done.emit(False, f"Fehler beim Kopieren:\n{stderr_out or 'Unbekannter Fehler'}\n\n"
                                   "Bitte sicherstellen:\n"
                                   "• Pico ist im BOOTSEL-Modus (Laufwerk sichtbar im Finder)\n"
                                   "• Ausreichende Schreibrechte auf das Laufwerk")
            else:
                # Windows / Linux: chunk-weise kopieren
                CHUNK = 65536
                written = 0
                with open(fw, "rb") as src, open(dest, "wb") as dst:
                    while True:
                        chunk = src.read(CHUNK)
                        if not chunk:
                            break
                        dst.write(chunk)
                        written += len(chunk)
                        self.progress.emit(50 + int(written / fw_size * 45))
                    dst.flush()
                    os.fsync(dst.fileno())
                self.progress.emit(100)
                self.log.emit(f"✓ {written // 1024} KB übertragen.\n")
                self.log.emit("Pico startet automatisch neu mit der neuen Firmware.\n")
                self.done.emit(True, "Flash erfolgreich! Pico startet neu.")
        except Exception as e:
            self.done.emit(False, f"Fehler beim Kopieren: {e}\n\nBitte sicherstellen:\n"
                           "• Pico ist im BOOTSEL-Modus (Laufwerk sichtbar im Finder)\n"
                           "• Die .uf2-Datei ist nicht beschädigt\n"
                           "• Ausreichende Schreibrechte auf das Laufwerk")

    # ------------------------------------------------------------------
    # micro:bit: HEX automatisch auf das MICROBIT-Laufwerk kopieren
    # ------------------------------------------------------------------
    def _find_microbit_drive(self) -> str | None:
        return find_microbit_drive()

    def _flash_microbit(self):
        import time
        self.log.emit("Suche micro:bit ...\n")
        self.progress.emit(10)

        drive = None
        for i in range(15):
            drive = self._find_microbit_drive()
            if drive:
                break
            self.log.emit(f"  Warte ... ({i+1}/15) – micro:bit anschließen!\n")
            self.progress.emit(10 + i)
            time.sleep(1)

        if not drive:
            self.done.emit(False, "Kein micro:bit gefunden! Bitte anschließen.")
            return

        self.log.emit(f"micro:bit gefunden: {drive}\n")
        variant, reason = detect_microbit_variant_from_drive(drive)
        if variant:
            self.log.emit(f"Erkanntes Board: micro:bit {variant} ({reason})\n")
        else:
            self.log.emit(f"Hinweis: {reason}\n")
        self.progress.emit(50)

        fw = self.firmware_path
        if not fw.lower().endswith(".hex"):
            self.done.emit(False, "Für den micro:bit wird eine .hex-Datei benötigt!")
            return

        try:
            import os
            import sys
            dest = os.path.join(drive, os.path.basename(fw))
            fw_size = os.path.getsize(fw)
            self.log.emit(f"Kopiere {os.path.basename(fw)} ({fw_size // 1024} KB) → {drive} ...\n")

            # Auf Linux/macOS kann Dateischreiben auf USB-Massenspeicher beim
            # Reboot des Boards blockieren. /bin/cp in einem überwachten
            # Subprozess verhindert ein endloses Hängen und erlaubt Timeout.
            if sys.platform != "win32":
                import subprocess as _sp
                self.log.emit("(verwende /bin/cp mit Timeout-Überwachung)\n")
                proc = _sp.Popen(["/bin/cp", fw, dest], stdout=_sp.PIPE, stderr=_sp.PIPE)
                timeout_s = 90
                t_end = time.monotonic() + timeout_s
                while proc.poll() is None:
                    remaining = t_end - time.monotonic()
                    if remaining <= 0:
                        proc.kill()
                        proc.wait()
                        if not os.path.exists(drive):
                            self.progress.emit(100)
                            self.log.emit("✓ micro:bit hat während des Kopierens neu gestartet.\n")
                            self.done.emit(True, "Flash erfolgreich! micro:bit startet neu.")
                            return
                        self.done.emit(
                            False,
                            "Zeitüberschreitung beim Kopieren (90 s).\n"
                            "Bitte micro:bit neu verbinden und erneut versuchen."
                        )
                        return
                    frac = 1.0 - (remaining / timeout_s)
                    self.progress.emit(50 + int(frac * 45))
                    time.sleep(0.2)

                stderr_out = (proc.stderr.read() or b"").decode(errors="replace").strip()
                if proc.returncode != 0 and os.path.exists(drive):
                    self.done.emit(False, f"Fehler beim Kopieren: {stderr_out or 'Unbekannter Fehler'}")
                    return
                written = fw_size
            else:
                # Windows-Fallback: chunkweise kopieren mit Fortschritt.
                chunk_size = 65536
                written = 0
                with open(fw, "rb") as src, open(dest, "wb") as dst:
                    while True:
                        chunk = src.read(chunk_size)
                        if not chunk:
                            break
                        dst.write(chunk)
                        written += len(chunk)
                        frac = (written / fw_size) if fw_size else 1.0
                        self.progress.emit(50 + int(frac * 45))
                    dst.flush()

            # Nach dem Kopieren rebootet der micro:bit ggf. und das Laufwerk
            # verschwindet kurz. Das ist ein normales Erfolgs-Signal.
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if not os.path.exists(drive):
                    self.progress.emit(100)
                    self.log.emit("✓ micro:bit startet neu (Laufwerk kurz verschwunden).\n")
                    self.done.emit(True, "Flash erfolgreich! micro:bit startet neu.")
                    return
                time.sleep(0.2)

            self.progress.emit(100)
            self.log.emit(f"✓ {written // 1024} KB übertragen.\n")
            self.done.emit(True, "Flash erfolgreich! micro:bit startet neu.")
        except Exception as e:
            self.done.emit(
                False,
                f"Fehler beim Kopieren: {e}\n\nBitte sicherstellen:\n"
                "• micro:bit ist als Laufwerk MICROBIT eingebunden\n"
                "• Die .hex-Datei ist gültig\n"
                "• Schreibrechte auf das Laufwerk sind vorhanden"
            )


# ──────────────────────────────────────────────────────────────────────────────
# Download-Worker für Firmware
# ──────────────────────────────────────────────────────────────────────────────
MICROPYTHON_BASE = "https://micropython.org"


def resolve_latest_firmware_url(download_page: str, ext: str = ".bin"):
    """Ermittelt die neueste *stabile* Firmware-Datei eines Boards.

    Lädt die Download-Seite von micropython.org und wählt daraus die Basis-
    Firmware aus: Der Dateiname muss die Board-ID sein, direkt gefolgt vom
    Build-Datum (``<ID>-<YYYYMMDD>-v<Version><ext>``). Dadurch werden Varianten
    mit Zusatz-Suffix (z. B. ``-SPIRAM``, ``-OTA``, ``-UNICORE``, ``-RISCV``)
    sowie ``preview``-Builds übersprungen. Es gewinnt der jüngste Build.

    Rückgabe: ``(url, version, build_datum)``. Wirft bei Netzwerkfehler oder
    wenn keine passende Datei gefunden wird.
    """
    import re
    page_url = f"{MICROPYTHON_BASE}/download/{download_page}/"
    resp = requests.get(page_url, timeout=30)
    resp.raise_for_status()
    pat = re.compile(
        r'/resources/firmware/' + re.escape(download_page)
        + r'-(\d{8})-v([^\s"\'/]+?)' + re.escape(ext)
    )
    best = None  # (build_datum, version, pfad)
    for m in pat.finditer(resp.text):
        build, version = m.group(1), m.group(2)
        if "preview" in version.lower():
            continue
        if best is None or build > best[0]:
            best = (build, version, m.group(0))
    if best is None:
        raise RuntimeError(
            f"Auf {page_url} wurde keine stabile Firmware ({ext}) gefunden."
        )
    return f"{MICROPYTHON_BASE}{best[2]}", best[1], best[0]


def resolve_latest_microbit_v2_firmware_url(ext: str = ".hex"):
    """Ermittelt die neueste micro:bit-v2-Firmware aus den GitHub-Releases."""
    headers = {"Accept": "application/vnd.github+json"}
    resp = requests.get(MICROBIT_V2_RELEASES_API, headers=headers, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    for asset in data.get("assets", []):
        name = (asset.get("name") or "").lower()
        if name.endswith(ext):
            url = asset.get("browser_download_url")
            if not url:
                continue
            tag = data.get("tag_name", "?")
            published = (data.get("published_at") or "")[:10]
            return url, tag, published
    raise RuntimeError("In den micro:bit-v2-Releases wurde keine .hex-Datei gefunden.")


class FirmwareDownloader(QThread):
    log = pyqtSignal(str)
    progress = pyqtSignal(int)
    done = pyqtSignal(bool, str)   # (success, filepath_or_error)

    def __init__(self, dest: str, url: str | None = None,
                 download_page: str | None = None, ext: str = ".bin"):
        super().__init__()
        self.dest = dest
        self.url = url
        self.download_page = download_page
        self.ext = ext

    def run(self):
        try:
            url = self.url
            if not url:
                # Kein direkter Link angegeben → neueste stabile Version ermitteln.
                if self.download_page == "MICROBIT_AUTO":
                    self.log.emit("Ermittle micro:bit-Hardwareversion (v1/v2) …\n")
                    drive = find_microbit_drive()
                    variant, reason = detect_microbit_variant_from_drive(drive)
                    if variant == "v2":
                        self.log.emit(f"Erkannt: micro:bit v2 ({reason})\n")
                        self.log.emit("Quelle: GitHub Releases (microbit-foundation)\n")
                        url, version, build = resolve_latest_microbit_v2_firmware_url(self.ext)
                        self.log.emit(f"Neueste v2-Version: {version} ({build})\n")
                    elif variant == "v1":
                        self.log.emit(f"Erkannt: micro:bit v1 ({reason})\n")
                        self.log.emit("Quelle: micropython.org/download/MICROBIT\n")
                        url, version, build = resolve_latest_firmware_url("MICROBIT", self.ext)
                        self.log.emit(f"Neueste v1-Version: v{version} (Build {build})\n")
                    else:
                        raise RuntimeError(
                            "micro:bit-Version nicht automatisch erkennbar. "
                            "Bitte lokale v1/v2-HEX auswählen."
                        )
                elif self.download_page == "MICROBIT_V2":
                    self.log.emit("Erzwungen: micro:bit v2\n")
                    self.log.emit("Quelle: GitHub Releases (microbit-foundation)\n")
                    url, version, build = resolve_latest_microbit_v2_firmware_url(self.ext)
                    self.log.emit(f"Neueste v2-Version: {version} ({build})\n")
                else:
                    self.log.emit("Ermittle neueste stabile Firmware …\n")
                    url, version, build = resolve_latest_firmware_url(
                        self.download_page, self.ext
                    )
                    self.log.emit(f"Neueste Version: v{version} (Build {build})\n")
            self.log.emit(f"Lade Firmware von {url} ...\n")
            resp = requests.get(url, stream=True, timeout=30)
            resp.raise_for_status()
            total = int(resp.headers.get("content-length", 0))
            downloaded = 0
            with open(self.dest, "wb") as f:
                for chunk in resp.iter_content(chunk_size=8192):
                    f.write(chunk)
                    downloaded += len(chunk)
                    if total:
                        self.progress.emit(int(downloaded / total * 100))
            self.done.emit(True, self.dest)
        except Exception as e:
            self.done.emit(False, with_network_hint(e))


# ──────────────────────────────────────────────────────────────────────────────
# Flash-Dialog
# ──────────────────────────────────────────────────────────────────────────────
class FlashDialog(QDialog):
    def __init__(self, board: str | None = None, parent=None, port: str | None = None):
        super().__init__(parent)
        self.setWindowTitle("MicroPython flashen")
        self._preferred_port = port or ""
        self.flashed = False   # True, sobald ein Flash erfolgreich war
        self.setMinimumSize(520, 540)
        self.setStyleSheet(_dialog_style())
        self._board = board or list(SUPPORTED_BOARDS.keys())[0]
        self._flash_cmd = "esp32"
        self._is_uf2 = False
        self._firmware_path: str | None = None
        self._worker: FlashWorker | None = None
        self._downloader: FirmwareDownloader | None = None
        self._flashing = False
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # ── Board-Auswahl ──
        board_row = QHBoxLayout()
        board_lbl = QLabel("Board:")
        board_lbl.setStyleSheet(f"color:{THEME['text_dim']}; min-width:50px;")
        self._board_combo_dlg = ThemedComboBox()
        for bid, binfo in SUPPORTED_BOARDS.items():
            self._board_combo_dlg.addItem(binfo["label"], bid)
        idx = self._board_combo_dlg.findData(self._board)
        if idx >= 0:
            self._board_combo_dlg.setCurrentIndex(idx)
        self._board_combo_dlg.currentIndexChanged.connect(self._on_board_changed)
        board_row.addWidget(board_lbl)
        board_row.addWidget(self._board_combo_dlg, 1)
        layout.addLayout(board_row)

        # ── Hinweis (dynamisch je nach Board) ──
        self._hint_lbl = QLabel()
        self._hint_lbl.setWordWrap(True)
        self._hint_lbl.setStyleSheet(
            f"background:{THEME['bg_panel']}; color:{THEME['info']};"
            f" border:1px solid {THEME['border']}; border-radius:5px; padding:8px;"
        )
        layout.addWidget(self._hint_lbl)

        # ── Serieller Port (nur für ESP32) ──
        self._port_group = QGroupBox("Serieller Port (nur für ESP32)")
        pg = QHBoxLayout(self._port_group)
        self._port_combo = ThemedComboBox()
        self._refresh_ports()
        pg.addWidget(self._port_combo)
        btn_refresh = QPushButton("↻")
        btn_refresh.setFixedWidth(32)
        btn_refresh.clicked.connect(self._refresh_ports)
        pg.addWidget(btn_refresh)
        layout.addWidget(self._port_group)

        # ── Firmware-Quelle ──
        fw_group = QGroupBox("Firmware-Quelle")
        fg = QVBoxLayout(fw_group)
        self._rb_local = QRadioButton("Lokale Datei")
        self._rb_local.setChecked(True)
        self._rb_online = QRadioButton("Neueste Firmware automatisch laden")
        fg.addWidget(self._rb_local)
        fg.addWidget(self._rb_online)

        mb_row = QHBoxLayout()
        self._microbit_mode_lbl = QLabel("micro:bit-Version:")
        self._microbit_mode = ThemedComboBox()
        self._microbit_mode.addItem("Automatisch erkennen", "auto")
        self._microbit_mode.addItem("Erzwingen: v1", "v1")
        self._microbit_mode.addItem("Erzwingen: v2", "v2")
        mb_row.addWidget(self._microbit_mode_lbl)
        mb_row.addWidget(self._microbit_mode, 1)
        fg.addLayout(mb_row)

        local_row = QHBoxLayout()
        self._local_path = QLineEdit()
        local_row.addWidget(self._local_path)
        btn_browse = QPushButton("Durchsuchen")
        btn_browse.clicked.connect(self._browse_firmware)
        local_row.addWidget(btn_browse)
        fg.addLayout(local_row)

        self._url_lbl = QLabel()
        fg.addWidget(self._url_lbl)
        self._online_url = QLineEdit()
        fg.addWidget(self._online_url)
        layout.addWidget(fw_group)

        # ── Log ──
        self._log = QTextEdit()
        self._log.setReadOnly(True)
        self._log.setMaximumHeight(120)
        layout.addWidget(self._log)

        # ── Fortschritt ──
        self._progress = QProgressBar()
        self._progress.setValue(0)
        layout.addWidget(self._progress)

        # ── Buttons ──
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self._btn_flash = QPushButton("Jetzt flashen")
        self._btn_flash.setStyleSheet(
            f"background:{THEME['accent']}; color:white; font-weight:bold;"
            f" border:none; border-radius:5px; padding:7px 18px;"
        )
        self._btn_flash.clicked.connect(self._start_flash)
        btn_row.addWidget(self._btn_flash)
        btn_close = QPushButton("Schließen")
        btn_close.clicked.connect(self._on_close_clicked)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

        # Initiales UI-Update
        self._update_board_ui()

    def _confirm_abort_if_flashing(self) -> bool:
        """True, wenn geschlossen werden darf (kein Flash läuft oder Nutzer bestätigt)."""
        if not self._flashing:
            return True
        reply = QMessageBox.question(
            self, "Flashvorgang läuft",
            "Es wird gerade Firmware auf das Gerät geschrieben.\n\n"
            "Wenn du jetzt abbrichst, kann das Gerät in einem unbrauchbaren "
            "Zustand zurückbleiben und muss neu geflasht werden.\n\n"
            "Trotzdem schließen?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return reply == QMessageBox.StandardButton.Yes

    def _on_close_clicked(self):
        if self._confirm_abort_if_flashing():
            self.accept()

    def closeEvent(self, event):
        # Fenster-X / Esc ebenfalls absichern, solange ein Flash läuft.
        if self._confirm_abort_if_flashing():
            event.accept()
        else:
            event.ignore()

    def _on_board_changed(self, index: int):
        self._board = self._board_combo_dlg.itemData(index)
        self._update_board_ui()

    def _update_board_ui(self):
        """Aktualisiert alle board-abhängigen UI-Elemente dynamisch."""
        board_info = SUPPORTED_BOARDS.get(self._board, {})
        self._flash_cmd = board_info.get("flash_cmd", "esp32")
        self._is_uf2 = self._flash_cmd in ("rp2", "microbit")

        if self._flash_cmd == "rp2":
            self._rb_online.setText("Neueste Firmware automatisch von micropython.org laden")
            self._hint_lbl.setText(
                "💡 <b>Pico:</b> BOOTSEL-Taste gedrückt halten, USB einstecken, "
                "Taste loslassen – das Programm kopiert die Firmware automatisch!"
            )
            self._hint_lbl.setVisible(True)
        elif self._flash_cmd == "microbit":
            self._rb_online.setText("Passende Firmware automatisch laden (v1/v2-Erkennung)")
            self._hint_lbl.setText(
                "💡 <b>micro:bit:</b> Gerät anschließen – die Hardwareversion (v1/v2) "
                "wird erkannt und die passende HEX geladen.<br>"
                "Falls die Erkennung fehlschlägt: v1/v2-HEX lokal auswählen."
            )
            self._hint_lbl.setVisible(True)
        else:
            self._rb_online.setText("Neueste Firmware automatisch von micropython.org laden")
            self._hint_lbl.setText(
                "💡 <b>ESP32:</b> Manche Boards brauchen die BOOT-Taste: gedrückt halten, "
                "„Jetzt flashen“ klicken und erst loslassen, wenn in der Konsole "
                "„Verbunden“ steht."
            )
            self._hint_lbl.setVisible(True)

        # Für jedes Board setzen – sonst bliebe die Zeile nach micro:bit → Pico stehen.
        is_microbit = self._flash_cmd == "microbit"
        self._microbit_mode_lbl.setVisible(is_microbit)
        self._microbit_mode.setVisible(is_microbit)
        self._port_group.setVisible(not self._is_uf2)

        ext = ".uf2" if self._flash_cmd == "rp2" else ".hex" if self._flash_cmd == "microbit" else ".bin"
        self._local_path.setPlaceholderText(f"Pfad zur {ext} Datei ...")
        # Online-Modus lädt automatisch die neueste stabile Version für dieses Board.
        # Das URL-Feld ist nur ein optionaler Override für eine bestimmte Version.
        self._online_url.clear()
        self._online_url.setPlaceholderText(
            f"leer lassen = neueste Version · oder eigener {ext}-Direktlink"
        )
        self._url_lbl.setText("Erweitert (optional): eigene Download-URL")

    def _refresh_ports(self):
        import serial.tools.list_ports
        self._port_combo.clear()
        ports = [p.device for p in serial.tools.list_ports.comports()]
        if not ports:
            self._port_combo.addItem("Kein Gerät gefunden")
        else:
            for p in ports:
                self._port_combo.addItem(p)
            # Den im Hauptfenster gewählten Port vorauswählen
            pref = getattr(self, "_preferred_port", "")
            if pref:
                idx = self._port_combo.findText(pref)
                if idx >= 0:
                    self._port_combo.setCurrentIndex(idx)

    def _browse_firmware(self):
        flash_cmd = getattr(self, "_flash_cmd", "esp32")
        if flash_cmd == "rp2":
            file_filter = "UF2-Firmware (*.uf2);;Alle Dateien (*)"
        elif flash_cmd == "microbit":
            file_filter = "HEX-Firmware (*.hex);;Alle Dateien (*)"
        else:
            file_filter = "BIN-Firmware (*.bin);;Alle Dateien (*)"
        path, _ = QFileDialog.getOpenFileName(
            self, "Firmware wählen", str(Path.home()), file_filter
        )
        if path:
            self._local_path.setText(path)
            self._firmware_path = path

    def _log_append(self, text: str):
        self._log.append(text.rstrip())

    def _start_flash(self):
        board_info = SUPPORTED_BOARDS.get(self._board, {})
        port = self._port_combo.currentText() if not self._is_uf2 else "n/a"
        if not self._is_uf2 and "Kein" in port:
            QMessageBox.warning(self, "Kein Port", "Bitte einen seriellen Port auswählen.")
            return

        if self._rb_online.isChecked():
            url = self._online_url.text().strip()
            ext = ".uf2" if self._flash_cmd == "rp2" else ".hex" if self._flash_cmd == "microbit" else ".bin"
            dest = str(Path.home() / f"micropython_firmware{ext}")
            if url:
                # Optionaler manueller Override: muss ein direkter Datei-Link sein.
                if not any(url.endswith(e) for e in (".bin", ".uf2", ".hex")):
                    QMessageBox.information(
                        self, "Hinweis",
                        f"Das Feld „Eigene URL“ muss ein direkter {ext}-Download-Link sein.\n"
                        "Leer lassen, um automatisch die neueste Version zu laden."
                    )
                    return
                self._downloader = FirmwareDownloader(dest, url=url)
            else:
                # Standard: neueste stabile Firmware für dieses Board automatisch holen.
                download_page = board_info.get("download_page", "")
                if self._flash_cmd == "microbit":
                    sel = self._microbit_mode.currentData()
                    if sel == "v1":
                        download_page = "MICROBIT"
                    elif sel == "v2":
                        download_page = "MICROBIT_V2"
                    else:
                        download_page = "MICROBIT_AUTO"
                if not download_page:
                    QMessageBox.warning(
                        self, "Kein Board",
                        "Für dieses Board ist keine Download-Seite hinterlegt."
                    )
                    return
                self._downloader = FirmwareDownloader(
                    dest, download_page=download_page, ext=ext
                )
            self._downloader.log.connect(self._log_append)
            self._downloader.progress.connect(self._progress.setValue)
            self._downloader.done.connect(
                lambda ok, r: self._after_download(ok, r, port)
            )
            self._btn_flash.setEnabled(False)
            self._downloader.start()
        else:
            fw = self._local_path.text().strip()
            if not fw or not os.path.isfile(fw):
                QMessageBox.warning(self, "Datei fehlt", "Bitte eine gültige Firmware-Datei wählen.")
                return
            self._do_flash(port, fw)

    def _after_download(self, ok: bool, result: str, port: str):
        self._btn_flash.setEnabled(True)
        if ok:
            self._log_append(f"Download abgeschlossen: {result}\n")
            self._do_flash(port, result)
        else:
            self._log_append(f"Download fehlgeschlagen: {result}\n")

    def _do_flash(self, port: str, fw: str):
        self._worker = FlashWorker(self._board, port, fw)
        self._worker.log.connect(self._log_append)
        self._worker.progress.connect(self._progress.setValue)
        self._worker.done.connect(self._on_flash_done)
        self._btn_flash.setEnabled(False)
        self._btn_flash.setText("Flashe …")
        self._flashing = True
        self._worker.start()

    def _on_flash_done(self, ok: bool, msg: str):
        self._flashing = False
        self._btn_flash.setEnabled(True)
        self._btn_flash.setText("Jetzt flashen")
        self._log_append(f"\n{'✓ ' if ok else '✗ '}{msg}\n")
        if ok:
            self.flashed = True
            QMessageBox.information(self, "Fertig", msg)
        else:
            box = QMessageBox(self)
            box.setWindowTitle("Fehler")
            box.setIcon(QMessageBox.Icon.Critical)
            box.setText(msg)
            box.setStandardButtons(QMessageBox.StandardButton.Ok)
            box.exec()


# ──────────────────────────────────────────────────────────────────────────────
# Deploy-Worker: iPad-Programmierung (Standalone-Firmware, MicroPython-Editor) auf den Controller spielen
# ──────────────────────────────────────────────────────────────────────────────
class IpadDeployOptionsDialog(QDialog):
    """Board-Name und WLAN-Passwort für das Aufspielen der iPad-Firmware abfragen."""

    def __init__(self, default_password: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Board-Name und WLAN-Passwort")
        self.setMinimumWidth(480)
        self.setStyleSheet(_dialog_style())
        self._default_password = default_password

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        intro = QLabel(
            "Nummer/Name für dieses Board (wird zur WLAN-SSID „NIT-ESP32-<Name>“ bzw. "
            "„NIT-PICO-<Name>“). Leer lassen = automatisch eindeutige SSID aus der "
            "Chip-Kennung."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self._name = QLineEdit()
        self._name.setPlaceholderText("z. B. 01")
        form.addRow("Board-Name:", self._name)
        self._password = QLineEdit(default_password)
        form.addRow("WLAN-Passwort (mind. 8 Zeichen):", self._password)
        self._txpower = ThemedComboBox()
        for label, dbm in ipad_wlan.TXPOWER_OPTIONS:
            self._txpower.addItem(label, dbm)
        form.addRow("Sendeleistung:", self._txpower)
        self._channel = QLabel("")
        form.addRow("Funkkanal:", self._channel)
        self._radio = ThemedComboBox()
        for label, mode in ipad_wlan.RADIO_MODE_OPTIONS:
            self._radio.addItem(label, mode)
        form.addRow("Verbindung zum iPad:", self._radio)
        layout.addLayout(form)
        self._name.textChanged.connect(self._update_channel)
        self._update_channel()

        hint = QLabel(
            "Das Standardpasswort steht öffentlich im Quelltext. Wer es kennt und in "
            "Funkreichweite ist, kann Programme auf dem Board ausführen – am besten "
            "pro Klasse ein eigenes Passwort vergeben."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color:{THEME['text_dim']};")
        layout.addWidget(hint)

        self._error = QLabel("")
        self._error.setStyleSheet(f"color:{THEME['error']};")
        self._error.setWordWrap(True)
        layout.addWidget(self._error)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _update_channel(self):
        ch = ipad_wlan.channel_for_name(IpadDeployWorker._sanitize_name(self._name.text()))
        if ch is None:
            self._channel.setText("automatisch aus der Chip-Kennung (1, 6 oder 11)")
        else:
            self._channel.setText(
                "%d  (Nummer 1, 4, 7 … → 1 · 2, 5, 8 … → 6 · 3, 6, 9 … → 11)" % ch)

    def _accept(self):
        msg = ap_password.validate(self._password.text().strip())
        if msg:
            self._error.setText(msg)
            return
        self.accept()

    def board_name(self) -> str:
        return self._name.text().strip()

    def password(self) -> str:
        """Gewähltes Passwort; leer, wenn es dem Standard der Firmware entspricht."""
        pw = self._password.text().strip()
        return "" if pw == self._default_password else pw

    def txpower(self):
        """Sendeleistung in dBm; None = Firmware-Standard (keine ap_txpower.txt)."""
        return self._txpower.currentData()

    def radio_mode(self) -> str:
        """"wifi", "ble" oder "both"."""
        return self._radio.currentData()


class IpadDeployWorker(QThread):
    """Kopiert die Firmware-Module (*.py) und den Ordner www/ per mpremote auf ein Board,
    auf dem bereits MicroPython laeuft, und startet es anschliessend neu.

    Setzt kein Flashen voraus – nur ein laufendes MicroPython (mpremote-faehig).
    """
    log = pyqtSignal(str)
    done = pyqtSignal(bool, str)

    def __init__(self, port: str, firmware_dir, install_libs: bool = False,
                 board_name: str = "", lib_dir=None, wifi_password: str = "",
                 txpower=None, radio_mode: str = "wifi"):
        super().__init__()
        self.port = port
        # Mitgelieferte nitbw_-Module (koalino/assets/nit_lib); None -> GitHub
        self.lib_dir = Path(lib_dir) if lib_dir else None
        self.firmware_dir = Path(firmware_dir)
        # nitbw_-Bibliotheken mitinstallieren (zum Importieren in eigenen Programmen)
        self.install_libs = install_libs
        # Board-Name für die SSID (NIT-ESP32-<Name>). Leer -> automatisch (Chip-ID).
        self.board_name = self._sanitize_name(board_name)
        # Eigenes WLAN-Passwort (ap_password.txt). Leer -> Standard aus board_settings.py.
        self.wifi_password = wifi_password.strip()
        # Sendeleistung in dBm (ap_txpower.txt). None -> DEFAULT_TXPOWER aus board_settings.py.
        self.txpower = txpower
        # Funkmodus (radio_mode.txt): "wifi" (Standard, keine Datei), "ble", "both"
        self.radio_mode = radio_mode if radio_mode in ("wifi", "ble", "both") else "wifi"

    @staticmethod
    def _sanitize_name(name: str) -> str:
        """Nur SSID-taugliche Zeichen; Leerzeichen -> '-'; max. 24 Zeichen."""
        name = (name or "").strip().replace(" ", "-")
        return "".join(c for c in name if c.isalnum() or c in "-_")[:24]

    def _run(self, desc: str, cmd):
        """Fuehrt einen mpremote-Befehl aus; Rueckgabe (ok, fehlermeldung)."""
        import subprocess
        if desc:
            self.log.emit(desc + "\n")
        import time
        proc = None
        for attempt in range(4):
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            except FileNotFoundError:
                return False, "mpremote nicht gefunden. Bitte installieren: pip install mpremote"
            except Exception as e:
                return False, str(e)
            # Board noch beschäftigt/startet gerade -> kurz warten, erneut versuchen
            if proc.returncode != 0 and "raw repl" in (proc.stderr or "").lower() and attempt < 3:
                time.sleep(2)
                continue
            break
        if proc.stdout:
            self.log.emit(proc.stdout)
        if proc.returncode != 0:
            return False, (proc.stderr or proc.stdout or "Unbekannter Fehler").strip()
        return True, ""

    def run(self):
        mp = tool_command("mpremote")
        # Alle Module der Firmware (boot.py, main.py, board_settings.py,
        # wifi_ap.py, ble_*.py); Hilfsprogramme in Unterordnern nicht.
        modules = sorted(str(p) for p in self.firmware_dir.glob("*.py"))
        www_dir = str(self.firmware_dir / "www")

        ok, err = self._run("Kopiere die Firmware-Module ...",
                            [*mp, "connect", self.port, "cp", *modules, ":"])
        if not ok:
            self.done.emit(False, err); return
        # Reste der frueheren Blockly-Oberflaeche (www/blockly) vom Board entfernen,
        # damit der Flash nicht unnoetig belegt bleibt. Fehler (nicht vorhanden) egal.
        import subprocess
        try:
            subprocess.run([*mp, "connect", self.port, "fs", "rm", "-r", ":www/blockly"],
                           capture_output=True, text=True, timeout=60)
        except Exception:
            pass
        ok, err = self._run("Kopiere die Oberflaeche (www/) ...",
                            [*mp, "connect", self.port, "cp", "-r", www_dir, ":"])
        if not ok:
            self.done.emit(False, err); return

        # Board-Namen für die SSID setzen bzw. auf automatisch (Chip-ID) zurücksetzen
        ok, err = self._apply_board_name(mp)
        if not ok:
            self.done.emit(False, err); return
        ok, err = self._apply_wifi_password(mp)
        if not ok:
            self.done.emit(False, err); return
        ok, err = self._apply_txpower(mp)
        if not ok:
            self.done.emit(False, err); return
        ok, err = self._apply_radio_mode(mp)
        if not ok:
            self.done.emit(False, err); return
        ssid = self._resolve_ssid(mp)

        if self.install_libs:
            ok, err = self._install_libraries()
            if not ok:
                self.done.emit(False, err); return

        ok, err = self._run("Starte den Controller neu ...",
                            [*mp, "connect", self.port, "reset"])
        if not ok:
            self.done.emit(False, err); return

        wlan = ssid or "NIT-ESP32-…"
        pw = self.wifi_password or ap_password.read_default(self.firmware_dir)
        ch = ipad_wlan.channel_for_name(self.board_name)
        ch_text = ", Kanal {}".format(ch) if ch else ""
        if self.radio_mode == "ble":
            msg = ("iPad-Programmierung (MicroPython) wurde aufgespielt – nur Bluetooth. "
                   "Board in der Koalino-iPad-App: '{}' (Passwort: {}). Board am besten "
                   "damit beschriften.".format(wlan, pw))
        else:
            msg = ("iPad-Programmierung (MicroPython) wurde aufgespielt. WLAN dieses Boards: '{}' "
                   "(Passwort: {}{}). Board am besten damit beschriften. Verbinde Laptop/iPad mit "
                   "diesem WLAN und oeffne http://192.168.4.1/".format(wlan, pw, ch_text))
            if self.radio_mode == "both":
                msg += " – zusätzlich per Bluetooth in der Koalino-iPad-App erreichbar."
        self.done.emit(True, msg)

    def _apply_board_name(self, mp):
        """Schreibt ap_name.txt (bei gesetztem Namen) oder entfernt sie (automatisch)."""
        import subprocess, tempfile
        if self.board_name:
            self.log.emit("Setze Board-Name '{}' ...\n".format(self.board_name))
            try:
                with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as tmp:
                    tmp.write(self.board_name)
                    tmp_path = tmp.name
            except Exception as e:
                return False, str(e)
            ok, err = self._run("", [*mp, "connect", self.port, "cp", tmp_path, ":ap_name.txt"])
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            return ok, err
        # Kein Name: evtl. vorhandene ap_name.txt entfernen -> automatische Chip-ID
        self.log.emit("Kein Name gesetzt – Board bekommt automatisch eine eindeutige SSID.\n")
        subprocess.run([*mp, "connect", self.port, "fs", "rm", ":ap_name.txt"],
                       capture_output=True, text=True, timeout=30)
        return True, ""

    def _apply_wifi_password(self, mp):
        """Schreibt ap_password.txt (eigenes Passwort) oder entfernt sie (Standard aus board_settings.py)."""
        import subprocess, tempfile
        if not self.wifi_password:
            self.log.emit("Standard-WLAN-Passwort der Firmware wird verwendet.\n")
            subprocess.run([*mp, "connect", self.port, "fs", "rm", ":ap_password.txt"],
                           capture_output=True, text=True, timeout=30)
            return True, ""
        msg = ap_password.validate(self.wifi_password)
        if msg:
            return False, msg
        self.log.emit("Setze eigenes WLAN-Passwort ...\n")
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as tmp:
                tmp.write(self.wifi_password)
                tmp_path = tmp.name
        except Exception as e:
            return False, str(e)
        try:
            return self._run("", [*mp, "connect", self.port, "cp", tmp_path, ":ap_password.txt"])
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    def _apply_txpower(self, mp):
        """Schreibt ap_txpower.txt (gewählte Leistung) oder entfernt sie (Standard aus board_settings.py)."""
        import subprocess, tempfile
        if self.txpower is None:
            self.log.emit("Sendeleistung: Standard der Firmware ({:g} dBm).\n".format(
                ipad_wlan.read_default_txpower(self.firmware_dir)))
            subprocess.run([*mp, "connect", self.port, "fs", "rm", ":ap_txpower.txt"],
                           capture_output=True, text=True, timeout=30)
            return True, ""
        self.log.emit("Setze Sendeleistung {:g} dBm ...\n".format(self.txpower))
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as tmp:
                tmp.write("{:g}".format(self.txpower))
                tmp_path = tmp.name
        except Exception as e:
            return False, str(e)
        try:
            return self._run("", [*mp, "connect", self.port, "cp", tmp_path, ":ap_txpower.txt"])
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    def _apply_radio_mode(self, mp):
        """Schreibt radio_mode.txt ("ble"/"both") oder entfernt sie (Standard: WLAN)."""
        import subprocess, tempfile
        if self.radio_mode == ipad_wlan.DEFAULT_RADIO_MODE:
            subprocess.run([*mp, "connect", self.port, "fs", "rm", ":radio_mode.txt"],
                           capture_output=True, text=True, timeout=30)
            return True, ""
        self.log.emit("Setze Funkmodus '{}' ...\n".format(self.radio_mode))
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as tmp:
                tmp.write(self.radio_mode)
                tmp_path = tmp.name
        except Exception as e:
            return False, str(e)
        try:
            return self._run("", [*mp, "connect", self.port, "cp", tmp_path, ":radio_mode.txt"])
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    def _resolve_ssid(self, mp):
        """Ermittelt die SSID, die die Firmware verwenden wird (Name bzw. Chip-ID)."""
        import subprocess
        # Praefix und Chip-ID vom Board holen (gleiche Logik wie board_settings.py):
        # Pico (Port rp2) -> NIT-PICO-, sonst NIT-ESP32-
        prefix, chip_id = "NIT-ESP32-", ""
        try:
            proc = subprocess.run(
                [*mp, "connect", self.port, "exec",
                 "import sys,machine,ubinascii;"
                 "print('PF='+('NIT-PICO-' if sys.platform=='rp2' else 'NIT-ESP32-'));"
                 "print('ID='+ubinascii.hexlify(machine.unique_id()).decode().upper()[-4:])"],
                capture_output=True, text=True, timeout=30)
            for line in (proc.stdout or "").splitlines():
                if line.startswith("PF="):
                    prefix = line[3:].strip()
                elif line.startswith("ID="):
                    chip_id = line[3:].strip()
        except Exception:
            pass
        if self.board_name:
            return prefix + self.board_name
        return (prefix + chip_id) if chip_id else ""

    def _install_libraries(self):
        """Installiert die nitbw_-Bibliotheken nach ``:lib`` auf dem Controller.

        Zuerst der aktuelle Stand von GitHub (ein einziger ZIP-Download, ohne
        API-Limit); schlaegt das fehl (kein Internet, GitHub gesperrt), die mit
        Koalino gelieferten Module. Eigene Programme koennen sie dann per
        ``from nitbw_xxx import ...`` importieren.
        """
        import shutil, tempfile
        tmp = tempfile.mkdtemp(prefix="koalino_lib_")
        try:
            files, quelle = [], ""
            self.log.emit("Lade aktuelle nitbw_-Bibliotheken von GitHub ...\n")
            try:
                root = download_lib_repo(tmp)
                files = [p for e in list_lib_entries(root) for _, p in e["files"]
                         if Path(p).name.startswith("nitbw_")]
                quelle = "GitHub"
            except Exception as e:
                self.log.emit("⚠ GitHub nicht erreichbar (%s) – nehme die mit Koalino "
                              "gelieferten Bibliotheken.\n" % str(e).splitlines()[0][:120])
            if not files:
                bundled = bundled_lib_dir() if self.lib_dir is None else self.lib_dir
                files = [str(p) for p in sorted(Path(bundled).glob("nitbw_*.py"))]
                quelle = "mitgeliefert"
            if not files:
                return False, "Keine Bibliotheken gefunden (weder GitHub noch mitgeliefert)."
            return self._copy_libraries(files, quelle)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _copy_libraries(self, files, quelle):
        """Kopiert die Module in einem mpremote-Aufruf nach :lib (eine Verbindung statt einer pro Datei)."""
        self.log.emit("Installiere %d nitbw_-Bibliotheken (%s) ...\n" % (len(files), quelle))
        self.log.emit(_ensure_remote_lib_dir(self.port) + "\n")
        ok, err = self._run("", [*tool_command("mpremote"), "connect", self.port,
                                 "cp", *[str(f) for f in files], ":lib/"])
        if not ok:
            return False, "Fehler beim Kopieren der Bibliotheken: " + err
        self.log.emit("✓ %d Bibliotheks-Dateien installiert.\n" % len(files))
        return True, ""


# ──────────────────────────────────────────────────────────────────────────────
# Gemeinsame Helfer: NIT-Bibliotheken auf den Controller installieren
# (genutzt von LibInstallWorker und IpadDeployWorker)
# ──────────────────────────────────────────────────────────────────────────────
def _ensure_remote_lib_dir(port: str) -> str:
    """Stellt den Ordner ``:lib`` auf dem Controller sicher; liefert eine Log-Zeile.

    EEXIST gilt als Erfolg. Andere Fehler werden nur gemeldet – die
    nachfolgenden cp-Befehle melden ein echtes Problem ohnehin.
    """
    from . import ble_board
    try:
        mk = ble_board.run(
            [*tool_command("mpremote"), "connect", port, "mkdir", ":lib"],
            capture_output=True, text=True, timeout=30,
        )
    except Exception as e:
        return f"⚠ Ordner 'lib' konnte nicht geprüft werden: {e}"
    if mk.returncode == 0:
        return "✓ Ordner 'lib' angelegt."
    stderr = mk.stderr or ""
    if "EEXIST" in stderr or "exist" in stderr.lower():
        return "✓ Ordner 'lib' ist bereits vorhanden."
    return f"⚠ Konnte 'lib' nicht anlegen: {stderr.strip()}"


def _copy_to_remote_lib(port: str, name: str, local_path: str) -> tuple[bool, str]:
    """Kopiert eine lokale Datei nach ``:lib/<name>`` auf den Controller.

    Rückgabe ``(ok, fehlermeldung)``.
    """
    from . import ble_board
    try:
        res = ble_board.run(
            [*tool_command("mpremote"), "connect", port,
             "cp", local_path, f":lib/{name}"],
            capture_output=True, text=True, timeout=30,
        )
    except FileNotFoundError:
        return False, "mpremote nicht gefunden. Bitte installieren: pip install mpremote"
    except Exception as e:
        return False, str(e)
    if res.returncode != 0:
        return False, (res.stderr or "").strip() or "Übertragung fehlgeschlagen"
    return True, ""


def collect_local_lib_files(folder) -> list[tuple[str, str]]:
    """Sammelt Bibliotheks-Dateien aus einem lokalen Ordner (Offline-Installation).

    Erwartet die Struktur des NIT_Bibliotheken-Repos, z. B. als ZIP von GitHub
    geladen und entpackt: ``.py``-Dateien im Wurzelordner und in Unterordnern
    (Beispiel-Dateien werden wie beim Online-Weg übersprungen). Enthält der
    gewählte Ordner selbst keine Bibliotheken, aber genau einen Unterordner
    (typisch: ``NIT_Bibliotheken-main`` direkt nach dem Entpacken), wird
    automatisch dorthin abgestiegen.

    Rückgabe: Liste ``(dateiname, absoluter_pfad)``.
    """
    folder = Path(folder)

    def _scan(base: Path) -> list[tuple[str, str]]:
        files: list[tuple[str, str]] = []
        try:
            entries = sorted(base.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            return files
        for entry in entries:
            if entry.name.startswith("."):
                continue
            if entry.is_file() and entry.suffix == ".py":
                files.append((entry.name, str(entry.resolve())))
            elif entry.is_dir():
                try:
                    subs = sorted(entry.iterdir(), key=lambda p: p.name.lower())
                except OSError:
                    continue
                for f in subs:
                    if (f.is_file() and f.suffix == ".py"
                            and not f.name.lower().startswith("beispiel")):
                        files.append((f.name, str(f.resolve())))
        return files

    files = _scan(folder)
    if not files:
        # ZIP-Entpack-Wurzel: genau ein Unterordner → dort suchen.
        try:
            subdirs = [d for d in folder.iterdir()
                       if d.is_dir() and not d.name.startswith(".")]
        except OSError:
            subdirs = []
        if len(subdirs) == 1:
            files = _scan(subdirs[0])
    return files


def bundled_lib_dir() -> Path:
    """Mit Koalino gelieferte nitbw_-Module (Rueckfall ohne Internet)."""
    return Path(__file__).resolve().parent / "assets" / "nit_lib"


def download_lib_repo(dest: str) -> Path:
    """Laedt NIT_Bibliotheken als ZIP (eine Anfrage, kein API-Limit) und entpackt es.

    Rueckgabe: Wurzelordner des entpackten Repos. Wirft bei Netzwerkfehlern.
    """
    import io, zipfile
    resp = requests.get(LIB_REPO_ZIP, timeout=30)
    resp.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        zf.extractall(dest)   # zipfile entfernt ".."/absolute Pfade selbst
    subdirs = [d for d in Path(dest).iterdir() if d.is_dir()]
    return subdirs[0] if len(subdirs) == 1 else Path(dest)


def list_lib_entries(root) -> list[dict]:
    """Bibliotheken eines entpackten Repos (oder des mitgelieferten Ordners).

    Jeder Unterordner ist eine Bibliothek: ``{"name", "files": [(dateiname, pfad)],
    "readme": pfad|None}``. Dateien: nitbw_*.py, sonst alle .py ausser Beispielen.
    Liegen die Module direkt im Ordner (mitgeliefert), ist jedes Modul ein Eintrag.
    """
    root = Path(root)
    entries = []
    for d in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if d.name.startswith("."):
            continue
        if d.is_dir():
            pys = [f for f in sorted(d.glob("*.py")) if not f.name.lower().startswith("beispiel")]
            libs = [f for f in pys if f.name.startswith("nitbw_")] or pys
            if not libs:
                continue
            readme = d / "README.md"
            entries.append({"name": d.name,
                            "files": [(f.name, str(f)) for f in libs],
                            "readme": str(readme) if readme.is_file() else None})
        elif d.suffix == ".py" and not d.name.lower().startswith("beispiel"):
            entries.append({"name": d.stem, "files": [(d.name, str(d))], "readme": None})
    return entries


class LocalLibInstallWorker(QThread):
    """Installiert Bibliotheken aus einem lokalen Ordner auf den Controller.

    Offline-Weg für Schulnetze, in denen der Proxy GitHub blockiert: Das Repo
    NIT_Bibliotheken einmal zu Hause als ZIP laden, entpacken und hier den
    Ordner auswählen – die Übertragung aufs Board braucht kein Internet.
    """
    log  = pyqtSignal(str)
    done = pyqtSignal(bool, str)

    def __init__(self, folder: str, port: str, files=None):
        super().__init__()
        self.folder = folder
        self.port = port
        self.files = files   # optional: fertige Liste (dateiname, pfad)

    def run(self):
        files = self.files if self.files is not None else collect_local_lib_files(self.folder)
        if not files:
            self.done.emit(
                False,
                "Im gewählten Ordner wurden keine Bibliotheks-Dateien (.py) "
                "gefunden.\nBitte den entpackten Ordner des NIT_Bibliotheken-"
                "ZIPs auswählen.",
            )
            return
        self.log.emit(f"{len(files)} Bibliotheks-Datei(en) im Ordner gefunden.\n")
        self.log.emit(_ensure_remote_lib_dir(self.port) + "\n")
        for name, path in files:
            self.log.emit(f"Übertrage {name} nach lib/ ({self.port}) ...\n")
            ok, err = _copy_to_remote_lib(self.port, name, path)
            if not ok:
                self.log.emit(f"✗ Fehler bei {name}: {err}\n")
                self.done.emit(False, f"Fehler bei {name}")
                return
            self.log.emit(f"✓ lib/{name}\n")
        self.done.emit(True, f"{len(files)} Bibliothek(en) aus lokalem Ordner übertragen.")


# ──────────────────────────────────────────────────────────────────────────────
# Bibliotheks-Liste fuer den Manager laden (ZIP von GitHub, sonst mitgeliefert)
# ──────────────────────────────────────────────────────────────────────────────
class _LibListWorker(QThread):
    result = pyqtSignal(object, str, str)   # entries, tmp_dir, quelle
    error = pyqtSignal(str)

    def run(self):
        import tempfile
        tmp = tempfile.mkdtemp(prefix="koalino_lib_")
        try:
            root = download_lib_repo(tmp)
            self.result.emit(list_lib_entries(root), tmp, "GitHub")
            return
        except Exception as e:
            self.error.emit(with_network_hint(e))
        bundled = bundled_lib_dir()
        if bundled.is_dir():
            self.result.emit(list_lib_entries(bundled), "", "mitgeliefert")


class LibraryManagerDialog(QDialog):
    def __init__(self, port: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("NIT Bibliotheken")
        self.setMinimumSize(600, 500)
        self.setStyleSheet(_dialog_style())
        self._port = port
        self._files: list[dict] = []
        self._worker = None   # LocalLibInstallWorker
        self._list_worker: _LibListWorker | None = None
        self._tmp_dir = ""    # entpacktes GitHub-ZIP (wird beim Schliessen geloescht)
        self._setup_ui()
        self._fetch_libs()

    def done(self, result: int):
        """Beim Schließen laufende Worker sauber abwarten (QThread-Absturz vermeiden)."""
        if self._worker is not None and self._worker.isRunning():
            QMessageBox.information(
                self, "Bitte warten",
                "Es läuft noch eine Installation – bitte warten, bis sie fertig ist.",
            )
            return
        if self._list_worker is not None and self._list_worker.isRunning():
            self._list_worker.wait(5000)
        if self._tmp_dir:
            import shutil
            shutil.rmtree(self._tmp_dir, ignore_errors=True)
            self._tmp_dir = ""
        super().done(result)

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        lbl = QLabel("Bibliotheken aus <b>NIT_Bibliotheken</b> (GitHub, sonst mitgeliefert)")
        lbl.setStyleSheet(f"color:{THEME['accent']}; font-size:13px;")
        layout.addWidget(lbl)

        # Port
        port_row = QHBoxLayout()
        port_row.addWidget(QLabel("Serieller Port:"))
        self._port_combo = ThemedComboBox()
        self._refresh_ports()
        if self._port:
            idx = self._port_combo.findText(self._port)
            if idx >= 0:
                self._port_combo.setCurrentIndex(idx)
        port_row.addWidget(self._port_combo)
        btn_ref = QPushButton("↻")
        btn_ref.setFixedWidth(32)
        btn_ref.clicked.connect(self._refresh_ports)
        port_row.addWidget(btn_ref)
        port_row.addStretch()
        layout.addLayout(port_row)

        # Splitter: Dateiliste | Vorschau
        splitter = QSplitter(Qt.Orientation.Horizontal)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(QLabel("Verfügbare Dateien:"))
        self._list = QListWidget()
        self._list.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
        self._list.currentItemChanged.connect(self._on_select)
        ll.addWidget(self._list)
        splitter.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(QLabel("Vorschau:"))
        self._preview = QTextEdit()
        self._preview.setReadOnly(True)
        rl.addWidget(self._preview)
        splitter.addWidget(right)

        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, stretch=1)

        # Log
        self._log = QTextEdit()
        self._log.setReadOnly(True)
        self._log.setMaximumHeight(100)
        layout.addWidget(self._log)

        # Buttons
        btn_row = QHBoxLayout()
        # Offline-Weg: funktioniert auch, wenn GitHub im Schulnetz gesperrt ist.
        self._btn_local = QPushButton("📁 Aus Ordner installieren …")
        self._btn_local.setToolTip(
            "Installiert die Bibliotheken aus einem lokalen Ordner – ohne Internet.\n"
            "Vorbereitung (einmalig, z. B. zu Hause): github.com/juchemGDG/NIT_Bibliotheken\n"
            "öffnen → grüner Knopf „Code“ → „Download ZIP“ → ZIP entpacken.\n"
            "Hier dann den entpackten Ordner auswählen."
        )
        self._btn_local.clicked.connect(self._install_from_folder)
        btn_row.addWidget(self._btn_local)
        btn_row.addStretch()
        self._btn_install = QPushButton("Ausgewählte installieren")
        self._btn_install.setStyleSheet(
            f"background:{THEME['accent']}; color:white; font-weight:bold;"
            f" border:none; border-radius:5px; padding:7px 18px;"
        )
        self._btn_install.clicked.connect(self._install_selected)
        self._btn_install.setEnabled(False)
        btn_row.addWidget(self._btn_install)
        btn_close = QPushButton("Schließen")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

    def _refresh_ports(self):
        import serial.tools.list_ports
        from . import ble_board
        self._port_combo.clear()
        ports = [p.device for p in serial.tools.list_ports.comports()]
        if ble_board.is_ble(self._port):
            ports.insert(0, self._port)
        if not ports:
            self._port_combo.addItem("Kein Gerät")
        else:
            for p in ports:
                self._port_combo.addItem(p)

    def _fetch_libs(self):
        self._log.append("Lade Bibliotheken von GitHub (ein ZIP-Download) ...")
        self._list_worker = _LibListWorker(self)
        self._list_worker.result.connect(self._populate_list)
        self._list_worker.error.connect(self._on_fetch_error)
        self._list_worker.start()

    def _on_fetch_error(self, msg: str):
        self._log.append(f"GitHub nicht erreichbar: {msg}")
        self._log.append("→ Es werden die mit Koalino gelieferten Bibliotheken angezeigt. "
                         "Oder unten „📁 Aus Ordner installieren …“ nutzen.")

    def _populate_list(self, entries: list, tmp_dir: str, quelle: str):
        self._tmp_dir = tmp_dir
        self._files = entries
        self._list.clear()
        for e in self._files:
            item = QListWidgetItem(e["name"])
            item.setData(Qt.ItemDataRole.UserRole, e)
            self._list.addItem(item)
        if self._files:
            self._btn_install.setEnabled(True)
            self._log.append(f"{len(self._files)} Bibliotheken gefunden ({quelle}).")
        else:
            self._log.append("Keine Bibliotheken gefunden.")

    def _on_select(self, current, _):
        if not current:
            return
        e = current.data(Qt.ItemDataRole.UserRole)
        if not e:
            return
        if e.get("readme"):
            try:
                self._preview.setPlainText(
                    Path(e["readme"]).read_text(encoding="utf-8", errors="replace")[:4000])
                return
            except OSError:
                pass
        self._preview.setPlainText(
            "Enthaltene Dateien:\n" + "\n".join(f"  • {n}" for n, _p in e["files"]))

    def _install_selected(self):
        selected = [item.data(Qt.ItemDataRole.UserRole)
                    for item in self._list.selectedItems()
                    if item.data(Qt.ItemDataRole.UserRole)]
        if not selected:
            QMessageBox.information(self, "Nichts ausgewählt",
                                    "Bitte mindestens eine Datei auswählen.")
            return
        port = self._port_combo.currentText()
        if "Kein" in port:
            QMessageBox.warning(self, "Kein Port",
                                "Bitte einen seriellen Port auswählen.")
            return
        files = [f for e in selected for f in e["files"]]
        self._worker = LocalLibInstallWorker("", port, files=files)
        self._start_install_worker(self._worker)

    def _install_from_folder(self):
        """Offline-Installation: Bibliotheken aus einem lokalen Ordner aufs Board."""
        port = self._port_combo.currentText()
        if "Kein" in port:
            QMessageBox.warning(self, "Kein Port",
                                "Bitte einen seriellen Port auswählen.")
            return
        folder = QFileDialog.getExistingDirectory(
            self, "Ordner mit NIT-Bibliotheken wählen (entpacktes ZIP)")
        if not folder:
            return
        self._worker = LocalLibInstallWorker(folder, port)
        self._start_install_worker(self._worker)

    def _start_install_worker(self, worker):
        worker.log.connect(lambda t: self._log.append(t.rstrip()))
        worker.done.connect(self._on_install_done)
        self._btn_install.setEnabled(False)
        self._btn_local.setEnabled(False)
        worker.start()

    def _on_install_done(self, ok: bool, msg: str):
        self._btn_install.setEnabled(True)
        self._btn_local.setEnabled(True)
        self._log.append(f"\n{'✓ ' if ok else '✗ '}{msg}")
        if ok:
            QMessageBox.information(self, "Fertig", msg)
        else:
            QMessageBox.critical(self, "Fehler", msg)


# ──────────────────────────────────────────────────────────────────────────────
# pip-Paketmanager (lokaler Python-Modus)
# ──────────────────────────────────────────────────────────────────────────────

# Kuratierte Liste für Schüler/Einsteiger
_PIP_CATALOG: list[dict] = [
    # Daten & Mathematik
    {"name": "numpy",        "cat": "Daten & Mathematik", "desc": "Numerische Arrays und Matrizenrechnung"},
    {"name": "pandas",       "cat": "Daten & Mathematik", "desc": "Datenanalyse mit DataFrames"},
    {"name": "matplotlib",   "cat": "Daten & Mathematik", "desc": "Diagramme und Grafiken erstellen"},
    {"name": "scipy",        "cat": "Daten & Mathematik", "desc": "Wissenschaftliche Berechnungen"},
    {"name": "sympy",        "cat": "Daten & Mathematik", "desc": "Symbolische Mathematik (CAS)"},
    # Spiele & Grafik
    {"name": "pygame",       "cat": "Spiele & Grafik",    "desc": "2D-Spiele und Animationen programmieren"},
    {"name": "pyglet",       "cat": "Spiele & Grafik",    "desc": "OpenGL-Fenster und Multimedia"},
    {"name": "Pillow",       "cat": "Spiele & Grafik",    "desc": "Bilder öffnen, bearbeiten, speichern"},
    # Web & Netzwerk
    {"name": "requests",     "cat": "Web & Netzwerk",     "desc": "HTTP-Anfragen (APIs abrufen)"},
    {"name": "flask",        "cat": "Web & Netzwerk",     "desc": "Einfacher Webserver"},
    {"name": "beautifulsoup4","cat": "Web & Netzwerk",    "desc": "HTML/XML aus Webseiten auslesen"},
    {"name": "httpx",        "cat": "Web & Netzwerk",     "desc": "Moderner HTTP-Client"},
    # Maschinen­lernen & KI
    {"name": "scikit-learn", "cat": "KI & ML",            "desc": "Machine-Learning-Algorithmen"},
    {"name": "tensorflow",   "cat": "KI & ML",            "desc": "Deep Learning (Google)"},
    {"name": "torch",        "cat": "KI & ML",            "desc": "Deep Learning (PyTorch)"},
    {"name": "openai",       "cat": "KI & ML",            "desc": "OpenAI-API (ChatGPT, DALL·E …)"},
    # Hardware & Sensoren
    {"name": "pyserial",     "cat": "Hardware",           "desc": "Serielle Schnittstelle (COM/USB)"},
    {"name": "gpiozero",     "cat": "Hardware",           "desc": "GPIO-Pins am Raspberry Pi steuern"},
    {"name": "smbus2",       "cat": "Hardware",           "desc": "I²C-Kommunikation"},
    # Sonstiges
    {"name": "qrcode",       "cat": "Sonstiges",          "desc": "QR-Codes generieren"},
    {"name": "rich",         "cat": "Sonstiges",          "desc": "Bunte Terminal-Ausgaben"},
    {"name": "pyqt6",        "cat": "Sonstiges",          "desc": "Grafische Benutzeroberflächen (GUI)"},
    {"name": "pydantic",     "cat": "Sonstiges",          "desc": "Daten validieren und parsen"},
]


# Standardbibliotheks-Module, die Einsteiger erfahrungsgemäß versehentlich
# per pip installieren wollen – sie sind bereits in Python enthalten und
# führen sonst zu „No matching distribution found“.
_STDLIB_MODULES: set[str] = {
    "tkinter", "turtle", "random", "math", "os", "sys", "time", "json",
    "csv", "datetime", "re", "statistics", "collections", "itertools",
    "functools", "pathlib", "sqlite3", "threading", "subprocess", "socket",
    "http", "urllib", "tk", "tcl", "decimal", "fractions", "string",
}


class _PipWorker(QThread):
    log    = pyqtSignal(str)
    done   = pyqtSignal(bool, str)

    def __init__(self, packages: list[str], action: str = "install",
                 python_exec: str = "", parent=None, upgrade: bool = False):
        super().__init__(parent)
        self._packages = packages
        self._action   = action   # "install" | "uninstall"
        self._upgrade  = upgrade and action == "install"   # vorhandene Version ersetzen
        self._python   = python_exec or python_executable()

    def run(self):
        import subprocess
        self.log.emit(f"Verwende Interpreter: {self._python}\n")
        for pkg in self._packages:
            # Standardbibliothek abfangen – nicht per pip installierbar.
            if self._action == "install" and pkg.lower() in _STDLIB_MODULES:
                self.log.emit(
                    f"ℹ {pkg} gehört zur Python-Standardbibliothek und ist "
                    f"bereits enthalten – keine Installation nötig.\n"
                )
                if pkg.lower() in ("tkinter", "turtle", "tk", "tcl"):
                    self.log.emit(
                        "   Falls 'import tkinter' fehlschlägt, fehlt das "
                        "Tk-Paket des Betriebssystems (z. B. unter Linux: "
                        "'sudo apt install python3-tk').\n"
                    )
                continue

            self.log.emit(f"{'Installiere' if self._action == 'install' else 'Deinstalliere'} {pkg} …\n")
            cmd = [self._python, "-m", "pip", self._action]
            # Mitgelieferte Runtime: ins Benutzerverzeichnis installieren
            # (PYTHONUSERBASE aus python_env), nie ins Programmpaket.
            if self._action == "install" and is_embedded_python(self._python):
                cmd.append("--user")
            if self._upgrade:
                cmd.append("--upgrade")
            cmd.append(pkg)
            if self._action == "uninstall":
                cmd.append("-y")
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=300,
                                   env=python_env(self._python))
                self.log.emit(r.stdout)
                if r.returncode == 0:
                    self.log.emit(f"✓ {pkg} erfolgreich.\n")
                    continue

                # PEP 668: system-verwalteter Interpreter blockiert pip.
                # Einmaliger Wiederholungsversuch mit --user bzw.
                # --break-system-packages, damit Schüler nicht hängenbleiben.
                if (self._action == "install"
                        and "externally-managed-environment" in (r.stderr or "").lower()):
                    self.log.emit(
                        "ℹ Dieser Python ist vom System verwaltet – "
                        "versuche Installation ins Benutzerverzeichnis …\n"
                    )
                    retry = subprocess.run(
                        [self._python, "-m", "pip", "install", "--user",
                         "--break-system-packages"]
                        + (["--upgrade"] if self._upgrade else []) + [pkg],
                        capture_output=True, text=True, timeout=300,
                        env=python_env(self._python),
                    )
                    self.log.emit(retry.stdout)
                    if retry.returncode == 0:
                        self.log.emit(f"✓ {pkg} erfolgreich (Benutzerverzeichnis).\n")
                        continue
                    self.log.emit(retry.stderr)

                self.log.emit(r.stderr)
                self.done.emit(False, self._explain_error(pkg, r.stderr or r.stdout))
                return
            except subprocess.TimeoutExpired:
                self.done.emit(False, f"Zeitüberschreitung bei {pkg} (Netzwerk?).")
                return
            except Exception as e:
                self.done.emit(False, str(e))
                return
        action_word = "installiert" if self._action == "install" else "deinstalliert"
        self.done.emit(True, f"Alle Pakete {action_word}.")

    @staticmethod
    def _explain_error(pkg: str, stderr: str) -> str:
        """Liefert eine schülerfreundliche Kurzerklärung des pip-Fehlers."""
        low = (stderr or "").lower()
        if "no matching distribution" in low or "could not find a version" in low:
            return (f"Paket „{pkg}“ wurde auf PyPI nicht gefunden. "
                    f"Tippfehler im Namen? Oder es ist kein pip-Paket.")
        if "no module named pip" in low or "no module named ensurepip" in low:
            return ("Der gewählte Python-Interpreter hat kein pip. "
                    "Bitte in den Einstellungen einen anderen Interpreter wählen.")
        if "could not connect" in low or "temporary failure in name resolution" in low \
                or "network is unreachable" in low or "timed out" in low:
            return "Keine Verbindung zu PyPI – Internetverbindung prüfen."
        if "permission denied" in low or "winerror 5" in low:
            return (f"Keine Schreibrechte für die Installation von „{pkg}“. "
                    f"Evtl. einen Benutzer-Interpreter wählen.")
        return f"Fehler bei {pkg}"


class _PipListWorker(QThread):
    """Liest die installierten Pakete (``pip list``) im Hintergrund.

    Synchron würde das den Dialog beim Öffnen bis zu 60 s einfrieren
    (z. B. bei langsamem Netzlaufwerk-Python auf Schulservern).
    """
    result = pyqtSignal(list)   # Ausgabezeilen (ohne Header)
    error  = pyqtSignal(str)

    def __init__(self, python_exec: str, parent=None):
        super().__init__(parent)
        self._python = python_exec

    def run(self):
        import subprocess
        try:
            r = subprocess.run(
                [self._python, "-m", "pip", "list", "--format=columns"],
                capture_output=True, text=True, timeout=60,
                env=python_env(self._python),
            )
            lines = [ln for ln in r.stdout.splitlines()[2:] if ln.strip()]
            self.result.emit(lines)
        except subprocess.TimeoutExpired:
            self.error.emit(
                "Zeitüberschreitung beim Lesen der Paketliste (60 s) – "
                "der Python-Interpreter reagiert sehr langsam."
            )
        except Exception as e:
            self.error.emit(str(e))


class PipManagerDialog(QDialog):
    def __init__(self, parent=None, python_exec: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Python-Pakete (pip)")
        self.setMinimumSize(700, 540)
        self.setStyleSheet(_dialog_style())
        self._python = (python_exec or "").strip() or python_executable()
        self._worker: _PipWorker | None = None
        self._list_worker: _PipListWorker | None = None
        self._installed: set[str] = set()
        self._setup_ui()
        self._load_installed()

    # ── UI ────────────────────────────────────────────────────────────────
    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        lbl = QLabel("📦  <b>Python-Pakete installieren / deinstallieren</b>")
        lbl.setStyleSheet(f"color:{THEME['accent']}; font-size:13px;")
        layout.addWidget(lbl)

        # Suche
        search_row = QHBoxLayout()
        self._search = QLineEdit()
        self._search.setPlaceholderText("Paket suchen …")
        self._search.textChanged.connect(self._filter_list)
        search_row.addWidget(self._search)
        layout.addLayout(search_row)

        # Hauptbereich: Katalog-Liste | Details
        splitter = QSplitter(Qt.Orientation.Horizontal)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(QLabel("Verfügbare Pakete:"))
        self._list = QListWidget()
        self._list.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
        self._list.currentItemChanged.connect(self._on_select)
        ll.addWidget(self._list)
        splitter.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(QLabel("Details:"))
        self._detail = QTextEdit()
        self._detail.setReadOnly(True)
        rl.addWidget(self._detail)
        rl.addWidget(QLabel("Installierte Pakete:"))
        self._installed_list = QListWidget()
        self._installed_list.setMaximumHeight(130)
        self._installed_list.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
        rl.addWidget(self._installed_list)
        splitter.addWidget(right)

        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, stretch=1)

        # Log
        self._log = QTextEdit()
        self._log.setReadOnly(True)
        self._log.setMaximumHeight(100)
        layout.addWidget(self._log)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self._btn_install = QPushButton("⬇  Ausgewählte installieren")
        self._btn_install.setStyleSheet(
            f"background:{THEME['accent']}; color:white; font-weight:bold;"
            f" border:none; border-radius:5px; padding:7px 18px;"
        )
        self._btn_install.clicked.connect(self._install_selected)
        btn_row.addWidget(self._btn_install)
        self._btn_uninstall = QPushButton("🗑  Markierte deinstallieren")
        self._btn_uninstall.setStyleSheet(
            f"background:{THEME['bg_panel']}; color:{THEME['text']};"
            f" border:1px solid {THEME['border']}; border-radius:5px; padding:7px 18px;"
        )
        self._btn_uninstall.clicked.connect(self._uninstall_selected)
        btn_row.addWidget(self._btn_uninstall)
        btn_close = QPushButton("Schließen")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

        self._fill_catalog()

    def _fill_catalog(self, filter_text: str = ""):
        self._list.clear()
        ft = filter_text.lower()
        last_cat = ""
        for entry in _PIP_CATALOG:
            if ft and ft not in entry["name"].lower() and ft not in entry["desc"].lower():
                continue
            if entry["cat"] != last_cat and not ft:
                sep = QListWidgetItem(f"── {entry['cat']} ──")
                sep.setFlags(Qt.ItemFlag.NoItemFlags)
                sep.setForeground(QColor(THEME["text_dim"]))
                self._list.addItem(sep)
                last_cat = entry["cat"]
            item = QListWidgetItem(f"  {entry['name']}")
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self._list.addItem(item)

    def _filter_list(self, text: str):
        self._fill_catalog(text)

    def _on_select(self, current, _):
        if not current:
            return
        entry = current.data(Qt.ItemDataRole.UserRole)
        if not entry:
            self._detail.clear()
            return
        status = "✓ installiert" if entry["name"].lower() in self._installed else "nicht installiert"
        self._detail.setPlainText(
            f"Paket:     {entry['name']}\n"
            f"Kategorie: {entry['cat']}\n"
            f"Status:    {status}\n\n"
            f"{entry['desc']}\n\n"
            f"PyPI: https://pypi.org/project/{entry['name']}/"
        )

    # ── Installierte Pakete laden (im Hintergrund) ────────────────────────
    def _load_installed(self):
        self._log.append("Lade installierte Pakete …")
        worker = _PipListWorker(self._python, self)
        worker.result.connect(self._on_installed_loaded)
        worker.error.connect(lambda e: self._log.append(f"Fehler: {e}"))
        self._list_worker = worker
        worker.start()

    def _on_installed_loaded(self, lines: list):
        self._installed = {line.split()[0].lower() for line in lines}
        self._installed_list.clear()
        for line in sorted(lines, key=lambda l: l.lower()):
            self._installed_list.addItem(line.strip())
        self._log.append(f"{len(self._installed)} Pakete installiert.")

    def done(self, result: int):
        """Schließen abfangen (X-Button UND Schließen-Knopf laufen hier durch)."""
        # Laufende Installation nicht durch Schließen abwürgen (QThread-Absturz).
        if self._worker is not None and self._worker.isRunning():
            QMessageBox.information(
                self, "Bitte warten",
                "Es läuft noch eine Paket-Installation – bitte warten, "
                "bis sie abgeschlossen ist.",
            )
            return
        if self._list_worker is not None and self._list_worker.isRunning():
            self._list_worker.wait(3000)
        super().done(result)

    # ── Aktionen ─────────────────────────────────────────────────────────
    def _get_selected_packages(self) -> list[str]:
        return [
            item.data(Qt.ItemDataRole.UserRole)["name"]
            for item in self._list.selectedItems()
            if item.data(Qt.ItemDataRole.UserRole)
        ]

    def _install_selected(self):
        pkgs = self._get_selected_packages()
        # Auch manuell eingetippter Name aus Suchfeld, falls nicht in Liste
        typed = self._search.text().strip()
        if typed and typed not in pkgs and not self._list.selectedItems():
            pkgs = [typed]
        if not pkgs:
            QMessageBox.information(self, "Nichts ausgewählt",
                                    "Bitte Pakete in der Liste markieren.")
            return
        self._run_pip(pkgs, "install")

    def _uninstall_selected(self):
        pkgs = [item.text().split()[0]
                for item in self._installed_list.selectedItems()]
        if not pkgs:
            QMessageBox.information(self, "Nichts ausgewählt",
                                    "Bitte Pakete in der Liste installierter Pakete markieren.")
            return
        reply = QMessageBox.question(
            self, "Deinstallieren?",
            f"Folgende Pakete deinstallieren?\n{', '.join(pkgs)}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._run_pip(pkgs, "uninstall")

    def _run_pip(self, packages: list[str], action: str, upgrade: bool = False):
        self._btn_install.setEnabled(False)
        self._btn_uninstall.setEnabled(False)
        self._worker = _PipWorker(packages, action, self._python, self, upgrade=upgrade)
        self._worker.log.connect(lambda t: self._log.append(t.rstrip()))
        self._worker.done.connect(self._on_done)
        self._worker.start()

    def _on_done(self, ok: bool, msg: str):
        self._btn_install.setEnabled(True)
        self._btn_uninstall.setEnabled(True)
        self._log.append(f"\n{'✓' if ok else '✗'} {msg}")
        self._load_installed()
        if not ok:
            QMessageBox.critical(self, "Fehler", msg)

