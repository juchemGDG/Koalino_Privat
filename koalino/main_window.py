"""Haupt-Fenster von Koalino."""
import os
import re
import shutil
import sys
import traceback
from pathlib import Path

from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer, QSettings, QSize
from PyQt6.QtGui import (
    QAction, QIcon, QKeySequence, QColor, QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QSplitter, QStackedWidget, QTabWidget, QLabel, QToolButton,
    QFileDialog, QMessageBox, QInputDialog, QMenu,
    QDialog, QTextEdit, QLineEdit, QCheckBox, QPlainTextEdit,
)

try:   # Webansichten (KI-Fenster, Arbeitsblatt) – optional installiert
    from PyQt6.QtWebEngineCore import QWebEnginePage
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    _WEBVIEW_TYPES: tuple = (QWebEngineView,)
    _WebAction = QWebEnginePage.WebAction
except ImportError:
    _WEBVIEW_TYPES = ()
    _WebAction = None

from .config import (
    APP_NAME,
    FOBIZZ_URL,
    APP_VERSION,
    python_env,
    dev_tools_enabled,
    THEME,
    SUPPORTED_BOARDS,
    python_executable,
    tool_command,
    set_mono_font,
    set_theme,
    set_code_scheme,
    _SKETCHBOOK_MAX_DEPTH,
    _skip_sketchbook_dir,
)
from .editor_widget import CodeEditor
from .file_panel import FilePanel, DeviceFilePanel, DeviceListWorker
from .console_panel import ConsolePanel, ProcessRunner, MicroPythonRunner
from .icons import make_icon
from .qt_utils import CloseButtonTabBar, retain_thread, find_logo
from . import ble_board, offline_cache
from .block_panel import BlockEditorWindow
from .parsons_panel import ParsonsWindow
from .ais_chat_panel import AisChatPanel
from .worksheet_panel import WorksheetPanel
from .help_dialog import HelpDialog, guide_path, kubix_ref_path
from .pap_editor import IbdEditorWindow, PapEditorWindow, SchaltLabWindow
from .statplot_window import StatPlotWindow
from .settings_dialog import SettingsDialog
from .app_settings import AppSettings, normalize_sketchbook_dir
from .toolbar_widgets import ModeSwitch, PortPicker
from .git_integration import GitIntegrationMixin
from .styles import build_global_style



def _note(msg: str) -> None:
    from . import crash_log
    crash_log.note(msg)

# ──────────────────────────────────────────────────────────────────────────────
# Tab-Daten
# ──────────────────────────────────────────────────────────────────────────────
class EditorTab:
    def __init__(self, filepath: str | None = None):
        self.filepath: str | None = filepath
        self.editor = CodeEditor()
        self.modified = False
        # Datei liegt auf dem Controller: filepath ist dann nur die lokale
        # Arbeitskopie, Strg+S schreibt zusätzlich nach device_path zurück.
        self.device_port: str | None = None
        self.device_path: str | None = None
        # Lokal gespeichert, aber noch nicht auf den Controller übertragen
        self.device_dirty = False
        # Speichern am Ziel (z. B. Schulserver) ist fehlgeschlagen: Stand liegt
        # nur in der lokalen Zwischenkopie (offline_cache).
        self.offline = False

    @property
    def display_name(self) -> str:
        if self.filepath:
            return os.path.basename(self.filepath)
        return "Unbenannt"


class _SaveAsDialog(QFileDialog):
    """„Speichern als“-Dialog, der gleichnamige Ordner nicht mit Dateien verwechselt.

    Tippt man im Qt-Dialog einen Namen ohne Endung ein und gibt es im Ordner
    bereits einen Unterordner gleichen Namens, öffnet Qt beim Bestätigen nur
    diesen Ordner – gespeichert wird nichts. Hier wird in dem Fall die Endung
    des gewählten Filters (z. B. „.py“) angehängt, sodass die Datei neben dem
    Ordner gespeichert wird. Qt fragt dann bei Bedarf selbst nach dem Überschreiben.
    """

    def accept(self):
        edit = self.findChild(QLineEdit, "fileNameEdit")
        name = edit.text().strip() if edit is not None else ""
        m = re.search(r"\(\*(\.\w+)", self.selectedNameFilter())
        if name and m and not os.path.splitext(name)[1]:
            target = os.path.join(self.directory().absolutePath(), name)
            if os.path.isdir(target):
                edit.setText(name + m.group(1))
        super().accept()


def _scan_ports_qt() -> list | None:
    """Port-Liste über QSerialPortInfo; None, wenn QtSerialPort fehlt."""
    try:
        from PyQt6.QtSerialPort import QSerialPortInfo
    except ImportError:
        return None
    try:
        ports = [(p.portName(), p.description() or p.portName(), p.serialNumber() or "")
                 for p in QSerialPortInfo.availablePorts()]
    except Exception:
        return None
    # Gleiche Reihenfolge wie bisher (COM3 vor COM11).
    def _key(dt):
        d = dt[0]
        num = d[3:] if d.upper().startswith("COM") else ""
        return (0, int(num), d) if num.isdigit() else (1, 0, d)
    return sorted(ports, key=_key)


class _PortScanWorker(QThread):
    """Scannt serielle Ports in einem Hintergrund-Thread.

    Der Port-Scan (``comports()``) liest unter Windows die SetupAPI/Registry und
    kann gelegentlich zehntel Sekunden dauern. Da er alle paar Sekunden läuft,
    würde er im UI-Thread ein regelmäßiges Ruckeln verursachen.
    """
    result = pyqtSignal(list)   # list[(device, description)]

    def run(self):
        try:
            from . import crash_log
            crash_log.note("Port-Scan: comports() startet")
            import serial.tools.list_ports
            # Dritter Wert: Seriennummer – erkennt einen anderen Controller am selben Port
            # (Boards mit USB im Chip, z. B. ESP32-C3, melden eine eindeutige Nummer).
            ports = [(p.device, p.description, p.serial_number or "")
                     for p in serial.tools.list_ports.comports()]
            if sys.platform == "darwin":
                # Systemeigene Pseudo-Ports (Debug-Konsole, Bluetooth) sind keine Controller;
                # USB-Geräte zuerst, damit beim ersten Befüllen nicht das falsche gewählt wird.
                ports = [p for p in ports
                         if "debug-console" not in p[0] and "Bluetooth-Incoming" not in p[0]]
                ports.sort(key=lambda p: 0 if ("usb" in p[0].lower()) else 1)
        except Exception:
            ports = []
        from . import crash_log
        crash_log.note(f"Port-Scan: fertig ({len(ports)} Ports)")
        self.result.emit(ports)


# ──────────────────────────────────────────────────────────────────────────────
# Haupt-Fenster
# ──────────────────────────────────────────────────────────────────────────────
class MainWindow(GitIntegrationMixin, QMainWindow):
    def __init__(self, initial_file: str | None = None):
        super().__init__()
        self._tabs: list[EditorTab] = []
        self._mode = "python"       # "python" | "micropython"
        self._debug_session = None  # laufende Debug-Sitzung (nur lokales Python)
        self._debug_tab = None
        self._board = "ESP32"
        self._process: ProcessRunner | None = None
        self._retired_threads: list = []   # hält QThread-Referenzen bis finished
        self._aux_workers: list = []   # kurzlebige Hilfs-Threads (Port-Scan, Geräte-Listing)
        self._port_scan_busy = False   # verhindert überlappende Port-Scans
        self._run_stderr_buf: list[str] = []   # stderr des laufenden Programms (für Fehlerhinweis)
        self._last_error_traceback = ""        # letzter Traceback (Fehlerhilfe, Protokoll)
        self._last_run_file: str | None = None  # zuletzt gestartete Datei (für <stdin>-Tracebacks)
        self._user_stopped = False             # True wenn Lauf per Stopp-Knopf beendet
        self._port_busy = False     # verhindert gleichzeitige mpremote-Prozesse
        self._ble_ports: list[str] = []   # verbundene Bluetooth-Boards ("ble:<Name>")
        self._device_cmd_busy = False  # Datei-Vorgang im Controller-Panel läuft
        self._cfg = AppSettings()   # alle Einstellungen (Standardwerte; _load_persistent_settings liest QSettings)
        # Fehlersuche (Konsole, Fehlerprotokoll, Hilfe) immer nach dem Cheatsheet Klasse 8/9 –
        # für die SuS einfacher; die Daten für 10/KS bleiben in debug_guide erhalten.
        self._debug_level: str = "kl89"
        self._snapshots = None                          # SnapshotStore (lazy)
        self._run_snapshot: tuple[str, str] | None = None   # (Datei, Stand-ID) des laufenden Programms
        self._run_change_text = ""                      # Änderung seit dem letzten Lauf (für Protokoll)
        self._danger_shown = False                      # Schritt-0-Kasten in diesem Lauf schon gezeigt
        self._busy_shown = False                        # Schritt-1-Hinweis in diesem Lauf schon gezeigt
        self._last_own_line: int | None = None          # Zeile in der eigenen Datei (Schritt 2)
        self._kp_partial = ""                           # unvollständige Ausgabezeile (Kontrollpunkte)
        self._kp_reached: list[int] = []                # erreichte Kontrollpunkte in diesem Lauf
        self._last_hint = None                          # ErrorHint des letzten Fehlers
        self._hint_stage = 0                            # angezeigte Hilfestufe
        self._settings_store = QSettings()
        self._autosave_timer = QTimer(self)
        self._autosave_timer.timeout.connect(self._autosave_all)
        self._load_persistent_settings()
        self._setup_window()
        self._setup_menubar()
        self._setup_toolbar()
        self._setup_central()
        self._setup_statusbar()
        self._update_git_status_label()
        self._new_tab()             # Startdatei
        self._apply_settings()      # Standard-Einstellungen sofort anwenden
        # currentIndexChanged feuerte beim addItem noch nicht (Signal erst danach verbunden)
        # → Modus einmalig manuell initialisieren
        QTimer.singleShot(0, lambda: self._on_mode_changed("python"))
        # Alte Zwischenkopien und Stände aufräumen – nach dem Start, damit er nicht wartet.
        QTimer.singleShot(5000, self._prune_local_data)
        # Beim Start übergebene Datei öffnen (z. B. Doppelklick auf .py in Windows).
        if initial_file and os.path.isfile(initial_file):
            self._open_file_path(initial_file)

    def _prune_local_data(self):
        """Löscht lange unbenutzte Offline-Kopien und Stände (Fristen in config.py)."""
        try:
            from .snapshots import prune_orphans
            n_cache = offline_cache.prune()
            n_snap = prune_orphans()
            if n_cache or n_snap:
                _note(f"Aufgeräumt: {n_cache} Zwischenkopien, {n_snap} Stände-Ordner")
        except Exception as exc:
            _note(f"Aufräumen der lokalen Daten fehlgeschlagen: {exc}")

    # ──────────────────────────────────────────────────────────────────────
    # Fenster
    # ──────────────────────────────────────────────────────────────────────
    def _setup_window(self):
        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        self.resize(1280, 780)
        self.setStyleSheet(build_global_style())
        # Window-Icon (falls Logo noch nicht per app.setWindowIcon gesetzt)
        logo = find_logo()
        if not logo.isNull():
            self.setWindowIcon(logo)

    # ──────────────────────────────────────────────────────────────────────
    # Menüleiste
    # ──────────────────────────────────────────────────────────────────────
    def _setup_menubar(self):
        mb = self.menuBar()

        # ── Datei ──
        m_file = mb.addMenu("Datei")
        self._m_file = m_file
        self._add_action(m_file, "Neu",          self._new_tab,       "Ctrl+N")
        self._add_action(m_file, "Öffnen …",     self._open_file,     "Ctrl+O")
        self._add_action(m_file, "Speichern",    self._save_file,     "Ctrl+S")
        self._add_action(m_file, "Speichern als …", self._save_file_as, "Ctrl+Shift+S")
        self._m_sketchbook = m_file.addMenu("Sketchbook")
        self._m_sketchbook.aboutToShow.connect(self._rebuild_sketchbook_menu)
        m_file.addSeparator()
        self._add_action(m_file, "⚙  Einstellungen …", self._open_settings, "Ctrl+,")
        m_file.addSeparator()
        self._add_action(m_file, "Beenden",      self.close,          "Ctrl+Q")

        # ── Bearbeiten ──
        m_edit = mb.addMenu("Bearbeiten")
        self._add_action(m_edit, "Rückgängig",   self._undo,  "Ctrl+Z")
        self._add_action(m_edit, "Wiederholen",  self._redo,  "Ctrl+Y")
        m_edit.addSeparator()
        self._add_action(m_edit, "Ausschneiden", self._cut,   "Ctrl+X")
        self._add_action(m_edit, "Kopieren",     self._copy,  "Ctrl+C")
        self._add_action(m_edit, "Einfügen",     self._paste, "Ctrl+V")
        m_edit.addSeparator()
        self._add_action(m_edit, "Suchen …",            self._show_find,    "Ctrl+F")
        self._add_action(m_edit, "Suchen und ersetzen …", self._show_replace, "Ctrl+H")
        m_edit.addSeparator()
        self._add_action(m_edit, "Auskommentieren",      self._comment_selection,   "Ctrl+Shift+C")
        self._add_action(m_edit, "Einkommentieren",      self._uncomment_selection, "Ctrl+Shift+U")
        self._add_action(m_edit, "Kommentar umschalten", self._toggle_comment,      "Ctrl+/")

        # ── Ausführen ──
        m_run = mb.addMenu("Ausführen")
        self._add_action(m_run, "Programm starten",  self._run_program, "F5")
        self._add_action(m_run, "Stoppen",           self._stop_program, "F6")
        m_run.addSeparator()
        self._act_upload = self._add_action(
            m_run, "Auf Controller hochladen", self._upload_to_device, "F7"
        )
        self._act_upload.setVisible(False)
        self._act_upload_many = self._add_action(
            m_run, "Dateien/Ordner auf Controller hochladen …",
            self._upload_many_dialog,
        )
        self._act_upload_many.setVisible(False)

        # ── Blöcke (in Einstellungen abschaltbar) ──
        self._m_blocks = mb.addMenu("Blöcke")
        self._add_action(self._m_blocks, "🧩  Block-Editor öffnen …", self._open_block_editor)
        self._add_action(
            self._m_blocks, "🔁  Code → Blöcke (aktuelle Datei)  (BETA)",
            self._blocks_from_current_code,
        )

        # ── Visualisieren ──
        m_viz = mb.addMenu("Visualisieren")
        # Serial Plotter – checkbare Aktion, gemeinsam mit der Toolbar genutzt.
        self._act_plotter = QAction("📈  Serial Plotter", self)
        self._act_plotter.setCheckable(True)
        self._act_plotter.setToolTip("Zahlenausgabe eines laufenden Programms live als Graph anzeigen")
        self._act_plotter.toggled.connect(self._toggle_plotter)
        m_viz.addAction(self._act_plotter)
        self._add_action(m_viz, "📊  Datenauswertung (CSV) …", self._open_csv_plot)

        # ── Debuggen (Fehler finden: Schritt für Schritt) ──
        m_dbg = mb.addMenu("Debuggen")
        self._dbg_actions = [
            self._add_action(m_dbg, "🐞  Debugger starten (bis zum Haltepunkt)",
                             lambda: self._start_debug(step=False), "Ctrl+F5"),
            self._add_action(m_dbg, "⏯  Schritt für Schritt starten",
                             lambda: self._debug_step_key("next"), "F10"),
            self._add_action(m_dbg, "▶  Weiter bis zum nächsten Haltepunkt",
                             lambda: self._debug_command("continue"), "F8"),
            self._add_action(m_dbg, "⤵  Hinein in die Funktion",
                             lambda: self._debug_step_key("step"), "F11"),
            self._add_action(m_dbg, "⤴  Heraus aus der Funktion",
                             lambda: self._debug_command("out"), "Shift+F11"),
            self._add_action(m_dbg, "●  Haltepunkt setzen / entfernen",
                             self._toggle_breakpoint_here, "F9"),
            self._add_action(m_dbg, "Alle Haltepunkte entfernen", self._clear_breakpoints),
        ]
        m_dbg.addSeparator()
        self._add_action(m_dbg, "📝  Fehlerprotokoll", self._toggle_debug_log, "Ctrl+Shift+P")
        m_dbg.addSeparator()
        self._add_action(m_dbg, "📍  Kontrollpunkt einfügen", self._insert_checkpoint, "Ctrl+K")
        self._add_action(m_dbg, "Alle Kontrollpunkte entfernen", self._remove_checkpoints, "Ctrl+Shift+K")
        m_dbg.addSeparator()
        self._add_action(m_dbg, "📌  Stand merken …", self._pin_snapshot, "Ctrl+Alt+S")
        self._add_action(m_dbg, "⏪  Zurück zum letzten funktionierenden Stand",
                         self._restore_last_good, "Ctrl+Alt+Z")
        self._add_action(m_dbg, "🕘  Stände anzeigen …", self._show_snapshots)
        m_dbg.addSeparator()
        self._act_i2c_scan_dbg = self._add_action(m_dbg, "🔍  I2C-Scan …", self._open_i2c_scan)
        self._act_i2c_scan_dbg.setEnabled(False)     # nur im MicroPython-Modus
        m_dbg.addSeparator()
        self._add_action(m_dbg, "🗺  Fehler finden: Schritt für Schritt", self._show_debug_map)

        # ── Python ──
        self._m_python = mb.addMenu("Python")
        self._add_action(self._m_python, "📦  Pakete installieren (pip) …", self._open_pip_manager)
        self._add_action(self._m_python, "🧊  kubix-Aufgaben …", self._open_kubix_aufgaben)
        self._add_action(self._m_python, "🧱  kubix-Aufgabe erstellen …", self._open_kubix_builder)
        self._add_action(self._m_python, "📘  kubix-Kurzreferenz", self._show_kubix_reference)
        self._m_upy = mb.addMenu("MicroPython")
        self._m_upy.setEnabled(False)

        self._act_flash = self._add_action(
            self._m_upy, "Firmware flashen …", self._flash_firmware
        )
        self._act_flash_ipad = self._add_action(
            self._m_upy, "📲  iPad-Programmierung aufs Board spielen …  (BETA)", self._deploy_ipad_firmware
        )
        self._act_libs = self._add_action(
            self._m_upy, "Bibliotheken installieren …", self._open_library_manager
        )
        self._m_upy.addSeparator()
        self._add_action(
            self._m_upy, "ℹ️  Firmware-Version abfragen", self._query_firmware_version
        )
        self._add_action(
            self._m_upy, "🔄  Controller neu starten", self._reset_controller
        )
        self._add_action(self._m_upy, "🔍  I2C-Scan …", self._open_i2c_scan)
        self._m_upy.addSeparator()

        # ── Git ──
        self._m_git = mb.addMenu("Git")
        self._add_action(self._m_git, "Repository klonen …", self._git_clone)
        self._add_action(self._m_git, "Repository auswählen …", self._git_select_repo)
        self._m_git.addSeparator()
        self._add_action(self._m_git, "Status", self._git_status)
        self._add_action(self._m_git, "Fetch", self._git_fetch)
        self._add_action(self._m_git, "Pull", self._git_pull)
        self._add_action(self._m_git, "Push", self._git_push)
        self._m_git.addSeparator()
        self._add_action(self._m_git, "Aktuellen Branch anzeigen", self._git_show_branch)
        self._add_action(self._m_git, "Branch wechseln …", self._git_switch_branch)
        self._add_action(self._m_git, "Neuen Branch anlegen …", self._git_create_branch)
        self._add_action(self._m_git, "Branch mergen …", self._git_merge_branch)
        self._add_action(self._m_git, "Merge-Konflikte lösen …", self._git_resolve_conflicts)
        self._add_action(self._m_git, "Vergleichen (Diff) …", self._git_diff)
        self._add_action(self._m_git, "Historie anzeigen …", self._git_show_history)
        self._m_git.addSeparator()
        self._add_action(self._m_git, "Commit …", self._git_commit)
        self._update_git_menu_visibility()

        # ── Hilfe ──
        m_help = mb.addMenu("Hilfe")
        self._add_action(m_help, "📖  Kurzanleitung", self._show_quickstart, "F1")
        self._add_action(m_help, "📘  kubix-Kurzreferenz", self._show_kubix_reference)
        self._add_action(m_help, "🗺  Fehler finden: Schritt für Schritt", self._show_debug_map)
        m_help.addSeparator()
        self._add_action(m_help, "🤖  NiT_Coder (ais.chat) …", self._show_ais_prompt)
        m_help.addSeparator()
        self._add_action(m_help, "🐞  Fehler melden …", self._report_bug)
        self._add_action(m_help, "🧯  Absturzprotokoll anzeigen …", self._show_crash_log)
        m_help.addSeparator()
        self._add_action(m_help, "⬆  Auf die neueste Version aktualisieren …", self._check_for_update)
        self._add_action(m_help, f"Über {APP_NAME}", self._show_about)

    def _add_action(self, menu, label: str, slot, shortcut: str | None = None):
        act = QAction(label, self)
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
        act.triggered.connect(slot)
        menu.addAction(act)
        return act

    # ──────────────────────────────────────────────────────────────────────
    # Toolbar
    # ──────────────────────────────────────────────────────────────────────
    def _setup_toolbar(self):
        tb = self.addToolBar("Hauptleiste")
        tb.setMovable(False)

        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        tb.setIconSize(QSize(18, 18))
        self._toolbar_icons: list[tuple[QAction, str, bool]] = []   # (Aktion, Icon, weiß?)

        def tbtn(label, slot, tooltip="", icon=None, on_accent=False):
            act = QAction(label, self)
            act.setToolTip(tooltip)
            act.triggered.connect(slot)
            tb.addAction(act)
            if icon:
                self._toolbar_icons.append((act, icon, on_accent))
            return act

        run_act = tbtn("Starten", self._run_program, "Programm ausführen (F5)", "play", True)
        stop_act = tbtn("Stoppen", self._stop_program, "Ausführung stoppen (F6)", "stop")
        self._debug_btn_act = tbtn("Debuggen", lambda: self._start_debug(step=False),
                                   "Mit Haltepunkten und Variablenanzeige starten (Strg+F5)")
        tb.widgetForAction(run_act).setObjectName("runButton")
        tb.widgetForAction(stop_act).setObjectName("stopButton")
        tb.addSeparator()

        # Modus-Schalter (segmentiert) – ersetzt die frühere Combobox
        self._mode_switch = ModeSwitch([
            ("python", "Python", "Programme lokal auf diesem Computer ausführen"),
            ("micropython", "MicroPython", "Programme auf einem angeschlossenen Controller ausführen"),
        ])
        self._mode_switch.set_mode("python")
        self._mode_switch.modeChanged.connect(self._on_mode_changed)
        tb.addWidget(self._mode_switch)

        # Geräte-Auswahl (nur im MicroPython-Modus sichtbar)
        self._port_sep_act = tb.addSeparator()
        self._port_combo = PortPicker()
        self._port_combo.apply_theme()
        self._port_combo.currentIndexChanged.connect(self._on_port_selected)
        self._port_combo.bluetooth_requested.connect(self._connect_bluetooth)
        self._port_combo_act = tb.addWidget(self._port_combo)

        self._port_refresh_act = tbtn("", self._refresh_ports, "Geräte aktualisieren", "refresh")
        self._port_sep_act.setVisible(False)
        self._port_combo_act.setVisible(False)
        self._port_refresh_act.setVisible(False)

        tb.addSeparator()
        self._upload_btn_act = tbtn("Hochladen", self._upload_to_device,
                                     "Code auf Controller übertragen (F7)", "upload")
        self._reset_btn_act = tbtn("Neustart", self._reset_controller,
                                    "Controller neu starten", "reset")
        self._upload_btn_act.setVisible(False)
        self._reset_btn_act.setVisible(False)

        self._apply_toolbar_icons()

        # Timer für automatisches Port-Scanning im MicroPython-Modus
        self._port_scan_timer = QTimer(self)
        self._port_scan_timer.setInterval(3000)
        self._port_scan_timer.timeout.connect(self._refresh_ports)

    def _apply_toolbar_icons(self):
        """Toolbar-Icons in den Farben des aktiven Themes (neu) rendern."""
        for act, name, on_accent in getattr(self, "_toolbar_icons", []):
            act.setIcon(make_icon(name, "#ffffff" if on_accent else THEME["text"],
                                  disabled_color=THEME["text_dim"]))

    # ──────────────────────────────────────────────────────────────────────
    # Seitenleiste (Activity-Bar) – Schnellzugriff wie die Sidebar der MINT-Checker-Seiten
    # ──────────────────────────────────────────────────────────────────────
    def _build_activity_bar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("activityBar")
        bar.setFixedWidth(56)
        lay = QVBoxLayout(bar)
        lay.setContentsMargins(6, 10, 6, 10)
        lay.setSpacing(6)
        self._activity_buttons: dict[str, QToolButton] = {}
        self._files_width = 230

        def add(key, icon, tip, slot, checkable=False, bottom=False):
            btn = QToolButton()
            btn.setObjectName("activityButton")
            btn.setToolTip(tip)
            btn.setCheckable(checkable)
            btn.setIconSize(QSize(22, 22))
            btn.setFixedSize(44, 44)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setProperty("icon_name", icon)
            btn.clicked.connect(slot)
            self._activity_buttons[key] = btn
            lay.addWidget(btn)
            return btn

        add("files", "files", "Dateien ein-/ausblenden", self._toggle_file_panel, True)
        add("ai", "ai", "KI-Assistent ein-/ausblenden", self._toggle_ai_panel, True)
        add("debuglog", "log", "Fehlerprotokoll ein-/ausblenden (Strg+Umschalt+P)",
            self._toggle_debug_log, True)
        add("pysite", "web", "Lehrgang py.nitbw.de ein-/ausblenden", self._toggle_py_site, True)
        add("blocks", "blocks", "Block-Editor öffnen …", self._open_block_editor)
        add("plotter", "plotter", "Serial Plotter ein-/ausblenden",
            lambda: self._act_plotter.setChecked(not self._act_plotter.isChecked()), True)
        add("pap", "flow", "PAP-Editor – Programmablaufplan zeichnen", self._open_pap_editor)
        add("ibd", "ibd", "IBD-Editor – Informationsfluss darstellen", self._open_ibd_editor)
        add("schaltlab", "circuit", "SchaltLab – Schaltplan zeichnen", self._open_schaltlab)
        add("stats", "stats", "Datenauswertung – CSV-Daten darstellen und statistisch testen",
            self._open_csv_plot)
        lay.addStretch(1)
        add("help", "help", "Kurzanleitung (F1)", self._show_quickstart)
        add("settings", "settings", "Einstellungen (Strg+,)", self._open_settings)

        self._act_plotter.toggled.connect(
            lambda on: self._activity_buttons["plotter"].setChecked(on)
        )
        self._refresh_activity_icons()
        self._apply_activity_visibility()
        return bar

    def _refresh_activity_icons(self):
        """Icons der Seitenleiste neu einfärben (ruhig, aktiv und deaktiviert)."""
        for btn in getattr(self, "_activity_buttons", {}).values():
            name = btn.property("icon_name")
            icon = QIcon()
            icon.addPixmap(make_icon(name, "#94a3b8", 22).pixmap(22, 22), QIcon.Mode.Normal, QIcon.State.Off)
            icon.addPixmap(make_icon(name, "#ffffff", 22).pixmap(22, 22), QIcon.Mode.Normal, QIcon.State.On)
            icon.addPixmap(make_icon(name, "#ffffff", 22).pixmap(22, 22), QIcon.Mode.Active, QIcon.State.Off)
            icon.addPixmap(make_icon(name, "#ffffff", 22).pixmap(22, 22), QIcon.Mode.Active, QIcon.State.On)
            btn.setIcon(icon)

    def _sync_activity_bar(self):
        """Hält die Schalter der Seitenleiste mit dem tatsächlichen Zustand synchron."""
        if not hasattr(self, "_activity_buttons"):
            return
        self._activity_buttons["files"].setChecked(not self._left_splitter.isHidden())
        # Rechts ist höchstens eins sichtbar: KI-Assistent oder Fehlerprotokoll
        self._activity_buttons["ai"].setChecked(self._ai_page_visible())
        self._activity_buttons["debuglog"].setChecked(self._debug_log_visible())
        self._activity_buttons["pysite"].setChecked(self._py_site_visible())
        self._activity_buttons["plotter"].setChecked(self._act_plotter.isChecked())
        self._apply_activity_visibility()

    def _apply_activity_visibility(self):
        """Knöpfe gemäß Einstellung „Seitenleiste“ ein-/ausblenden. Hilfe und
        Einstellungen bleiben immer sichtbar; der Block-Editor-Knopf folgt
        zusätzlich der Block-Editor-Einstellung."""
        for key, btn in getattr(self, "_activity_buttons", {}).items():
            visible = key not in self._cfg.hidden_activity
            if key == "blocks" and hasattr(self, "_m_blocks"):
                visible = visible and self._m_blocks.menuAction().isVisible()
            btn.setVisible(visible)

    def _toggle_file_panel(self):
        if self._left_splitter.isHidden():
            self._left_splitter.setVisible(True)
            # Der Splitter merkt sich für ausgeblendete Bereiche Breite 0 –
            # beim Einblenden die frühere Breite (mind. 230 px) wiederherstellen.
            sizes = self._main_splitter.sizes()
            width = max(self._files_width, 230)
            if len(sizes) == 3 and sizes[0] < 100:
                self._main_splitter.setSizes([width, max(0, sizes[1] - (width - sizes[0])), sizes[2]])
        else:
            self._files_width = self._main_splitter.sizes()[0]
            self._left_splitter.setVisible(False)
        self._sync_activity_bar()

    def _ai_page_visible(self) -> bool:
        """True, wenn rechts ein Chatbot-Panel (ais.chat, fobizz) zu sehen ist."""
        return (not self._ai_stack.isHidden()
                and self._ai_stack.currentWidget() in (self._aischat_panel, self._fobizz_panel))

    def _py_site_visible(self) -> bool:
        return (not self._ai_stack.isHidden()
                and hasattr(self, "_py_site_panel")
                and self._ai_stack.currentWidget() is self._py_site_panel)

    def _debug_log_visible(self) -> bool:
        return (not self._ai_stack.isHidden()
                and hasattr(self, "_debug_log_panel")
                and self._ai_stack.currentWidget() is self._debug_log_panel)

    def _toggle_ai_panel(self):
        """KI-Assistent ein/aus. Ist rechts gerade etwas anderes offen (z. B. das
        Fehlerprotokoll oder py.nitbw.de), wird auf den KI-Assistenten umgeschaltet."""
        if self._ai_page_visible():
            self._ai_stack.setVisible(False)
        elif self._cfg.tutor_mode == "none":
            QMessageBox.information(
                self, "KI-Assistent",
                "Es ist kein KI-Assistent aktiv.\n"
                "Wähle unter Datei → Einstellungen → Chatbot ais.chat oder fobizz.com aus.",
            )
        else:
            if self._debug_log_visible():
                self._debug_log_panel.save()
            self._show_chatbot_panel()
        self._sync_activity_bar()

    def _toggle_py_site(self):
        """py.nitbw.de ein/aus. Ist rechts etwas anderes offen, wird umgeschaltet."""
        if self._py_site_visible():
            self._ai_stack.setVisible(False)
        else:
            if self._debug_log_visible():
                self._debug_log_panel.save()
            self._open_py_site()
        self._sync_activity_bar()

    def _open_py_site(self):
        self._main_splitter.setCollapsible(2, False)
        self._ai_stack.setMinimumWidth(0)
        self._ai_stack.setMaximumWidth(16777215)
        self._ai_stack.setCurrentWidget(self._py_site_panel)
        self._ai_stack.setVisible(True)
        sizes = self._main_splitter.sizes()
        if sizes[2] == 0:
            total = sum(sizes)
            self._main_splitter.setSizes([sizes[0], max(200, total - sizes[0] - 480), 480])
        self._py_site_panel.ensure_loaded()

    # ──────────────────────────────────────────────────────────────────────
    # Zentralbereich
    # ──────────────────────────────────────────────────────────────────────
    def _setup_central(self):
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Haupt-Splitter: Links (Dateien) | Rechts (Editor + Konsole)
        self._main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self._main_splitter.setHandleWidth(1)

        # Linker Bereich: vertikaler Splitter (lokale Dateien + Controller-Dateien)
        self._left_splitter = QSplitter(Qt.Orientation.Vertical)
        self._left_splitter.setHandleWidth(1)
        # Breit genug, damit der Aktualisieren-Button (↻) der Controller-
        # Dateiansicht von Anfang an sichtbar ist.
        self._left_splitter.setMinimumWidth(210)
        self._left_splitter.setMaximumWidth(340)

        self._file_panel = FilePanel()
        self._file_panel.setMinimumWidth(0)
        self._file_panel.setMaximumWidth(10000)
        self._file_panel.file_open_requested.connect(self._open_file_path)
        self._file_panel.save_to_device_requested.connect(self._upload_local_file_to_device)
        self._file_panel.worksheet_preview_requested.connect(self._open_worksheet_preview)
        self._file_panel.set_root(self._cfg.sketchbook)
        self._left_splitter.addWidget(self._file_panel)

        self._device_panel = DeviceFilePanel()
        self._device_panel.file_open_requested.connect(self._open_file_path)
        self._device_panel.device_file_open_requested.connect(self._open_device_file)
        self._device_panel.upload_requested.connect(self._upload_paths_to_device)
        self._device_panel.setVisible(False)
        self._left_splitter.addWidget(self._device_panel)
        # FilePanel wächst mit, DeviceFilePanel bleibt kompakt
        self._left_splitter.setStretchFactor(0, 1)
        self._left_splitter.setStretchFactor(1, 0)

        self._main_splitter.addWidget(self._left_splitter)

        # Rechter Bereich: vertikaler Splitter (Editor oben, Konsole unten)
        self._right_splitter = QSplitter(Qt.Orientation.Vertical)
        self._right_splitter.setHandleWidth(1)

        # Editor-Tabs
        self._tab_widget = QTabWidget()
        self._tab_widget.setTabBar(CloseButtonTabBar())
        self._tab_widget.setTabsClosable(True)
        self._tab_widget.tabCloseRequested.connect(self._close_tab)
        self._tab_widget.currentChanged.connect(self._on_tab_changed)
        self._right_splitter.addWidget(self._tab_widget)

        # Debugger-Leiste (nur während einer Debug-Sitzung sichtbar)
        from .debugger import DebugPanel
        self._debug_panel = DebugPanel()
        self._debug_panel.command.connect(self._debug_command)
        self._debug_panel.watches_changed.connect(self._debug_watches_changed)
        self._debug_panel.frame_selected.connect(self._debug_select_frame)
        self._right_splitter.addWidget(self._debug_panel)

        # Konsole
        self._console = ConsolePanel()
        self._console.error_link_clicked.connect(self._jump_to_error)
        self._console.action_requested.connect(self._on_console_action)
        self._device_panel.refresh_started.connect(self._on_device_refresh_start)
        self._device_panel.refresh_done.connect(self._on_device_refresh_done)
        self._device_panel.busy_changed.connect(
            lambda busy: setattr(self, "_device_cmd_busy", busy))
        self._device_panel.set_port_guard(
            program_running=self._device_program_running,
            stop_program=self._stop_program,
            port_busy_elsewhere=lambda: self._port_busy,
        )
        self._device_panel.firmware_info.connect(
            lambda info: self._console.append_success(f"✓  MicroPython {info}\n")
        )
        self._right_splitter.addWidget(self._console)

        self._right_splitter.setSizes([520, 0, 200])
        self._main_splitter.addWidget(self._right_splitter)

        # Rechter Bereich: Chatbots, Arbeitsblatt-Vorschau, Fehlerprotokoll, py.nitbw.de
        # im Stapel – Zugriff immer über setCurrentWidget, nie über Indizes.
        self._ai_stack = QStackedWidget()
        self._aischat_panel  = AisChatPanel()
        self._fobizz_panel   = AisChatPanel(url=FOBIZZ_URL, title="🎓  fobizz", portal_fix=False, lazy=True)
        self._claude_terminal_panel = self._create_claude_terminal_panel()
        self._worksheet_panel = WorksheetPanel()
        self._ai_stack.addWidget(self._aischat_panel)
        if self._claude_terminal_panel is not None:
            self._ai_stack.addWidget(self._claude_terminal_panel)  # Claude-Terminal (Entwickler-Werkzeug)
        self._ai_stack.addWidget(self._worksheet_panel)
        from .debug_log_panel import DebugLogPanel
        self._debug_log_panel = DebugLogPanel()
        self._debug_log_panel.set_level(self._debug_level)
        self._debug_log_panel.set_mode(self._mode)
        self._ai_stack.addWidget(self._debug_log_panel)
        self._debug_log_panel.close_requested.connect(self._close_debug_log)
        from .py_site_panel import PySitePanel
        self._py_site_panel = PySitePanel()
        self._ai_stack.addWidget(self._py_site_panel)
        self._py_site_panel.close_requested.connect(self._toggle_py_site)
        self._py_site_panel.insert_into_editor_requested.connect(self._on_worksheet_insert_code)
        self._ai_stack.addWidget(self._fobizz_panel)
        self._debug_log_panel.restore_requested.connect(self._restore_last_good)
        self._debug_log_panel.pin_requested.connect(self._pin_snapshot)
        self._worksheet_panel.insert_into_editor_requested.connect(self._on_worksheet_insert_code)
        self._worksheet_panel.close_requested.connect(self._close_worksheet_preview)
        self._ai_stack.setVisible(False)
        self._main_splitter.addWidget(self._ai_stack)

        # Entwickler-Werkzeug: Terminal mit `claude` im Sketchbook-Ordner. Nur mit
        # KOALINO_DEV_TOOLS=1 vorhanden (sonst gibt es Panel und Kürzel nicht) und
        # zusätzlich nur wirksam, wenn die `claude`-CLI installiert ist. Kein
        # Menüpunkt, keine Einstellung. Siehe release/README.md.
        if self._claude_terminal_panel is not None:
            self._claude_terminal_shortcut = QShortcut(
                QKeySequence("Ctrl+Alt+Shift+C"), self,
            )
            self._claude_terminal_shortcut.activated.connect(self._toggle_claude_terminal)

        self._main_splitter.setSizes([230, 980, 0])
        # Nur der Editor-Bereich wächst beim Vergrößern des Fensters
        self._main_splitter.setStretchFactor(0, 0)  # Datei-Panel: feste Breite
        self._main_splitter.setStretchFactor(1, 1)  # Editor: nimmt Extra-Platz
        self._main_splitter.setStretchFactor(2, 0)  # KI-Panel: feste Breite

        root_layout.addWidget(self._build_activity_bar())
        root_layout.addWidget(self._main_splitter)

    # ──────────────────────────────────────────────────────────────────────
    # Statusleiste
    # ──────────────────────────────────────────────────────────────────────
    def _setup_statusbar(self):
        sb = self.statusBar()
        self._status_mode = QLabel("Python (lokal)")
        self._status_mode.setStyleSheet(
            f"background:transparent; color:{THEME['accent']}; font-weight:bold; padding:0 8px;"
        )
        sb.addPermanentWidget(self._status_mode)

        self._status_git = QLabel("Git: —")
        self._status_git.setStyleSheet(f"background:transparent; color:{THEME['text_dim']}; padding:0 8px;")
        sb.addPermanentWidget(self._status_git)

        self._status_board = QLabel("")
        self._status_board.setStyleSheet(f"background:transparent; color:{THEME['text_dim']}; padding:0 8px;")
        sb.addPermanentWidget(self._status_board)

        self._status_file = QLabel("Bereit")
        self._status_file.setStyleSheet("background:transparent; padding:0 6px;")
        sb.addWidget(self._status_file)

        # Syntaxfehler im aktuellen Tab (Prüfung beim Tippen); Klick springt zur Zeile
        self._status_syntax = QLabel("")
        self._status_syntax.setTextFormat(Qt.TextFormat.RichText)
        self._status_syntax.setVisible(False)
        self._status_syntax.linkActivated.connect(self._goto_syntax_issue)
        sb.addWidget(self._status_syntax, 1)

    # ──────────────────────────────────────────────────────────────────────
    # Port-Busy-Verwaltung (verhindert parallele mpremote-Prozesse)
    # ──────────────────────────────────────────────────────────────────────
    def _acquire_port(self) -> bool:
        """True wenn Port frei war und jetzt reserviert wird, sonst False."""
        if self._port_busy or self._device_cmd_busy:
            # Den Port belegt Koalino selbst (nicht ein anderes Programm) – sagen, womit.
            what = ("die Dateiliste des Controllers wird gerade geladen"
                    if self._device_panel.is_busy() else "ein anderer Vorgang läuft noch")
            self._console.append_error(
                f"⚠  Port wird gerade verwendet ({what}). Bitte kurz warten.\n"
            )
            return False
        self._port_busy = True
        return True

    def _release_port(self):
        self._port_busy = False

    def _device_program_running(self) -> bool:
        """Läuft gerade ein Programm auf dem Controller (hält den Port offen)?"""
        proc = self._process
        return isinstance(proc, (MicroPythonRunner, ble_board.BleRunner)) and proc.isRunning()

    def _retire_process(self):
        """Alten self._process sicher aufbewahren bis QThread.finished feuert.
        Verhindert 'QThread destroyed while still running' → abort()."""
        old = self._process
        if old is None:
            return
        if old.isRunning():
            old.terminate_process()
            retain_thread(self._retired_threads, old)

    def _on_device_refresh_start(self):
        self._port_busy = True

    def _on_device_refresh_done(self):
        self._port_busy = False

    def _new_tab(self, filepath: str | None = None):
        tab = EditorTab(filepath)
        tab.editor.set_filepath(filepath)
        if filepath:
            text, err = None, None
            try:
                if os.path.isfile(filepath):
                    with open(filepath, encoding="utf-8") as f:
                        text = f.read()
            except Exception as e:
                err = e
            if text is not None:
                tab.editor.set_text(text)
                offline_cache.store(filepath, text)
            else:
                cached = offline_cache.load(filepath)
                if cached is not None:
                    tab.editor.set_text(cached)
                    tab.offline = True
                    self._console.append_info(
                        f"⚠  {os.path.basename(filepath)} ist nicht erreichbar (Server offline?). "
                        "Geöffnet wurde die zuletzt gespeicherte lokale Kopie – sie lässt sich "
                        "ausführen und mit „Speichern unter“ woanders ablegen.\n")
                elif err is not None:
                    self._console.append_error(f"Datei konnte nicht geladen werden: {err}\n")

        tab.editor.set_context_actions(self._editor_context_actions())
        tab.editor.breakpoints_changed.connect(lambda t=tab: self._on_breakpoints_changed(t))
        tab.editor.syntax_issue_changed.connect(
            lambda _i, t=tab: self._show_syntax_issue() if t is self._current_tab() else None)
        tab.editor.set_live_check(self._cfg.live_check)

        self._tabs.append(tab)
        idx = self._tab_widget.addTab(tab.editor, tab.display_name)
        self._tab_widget.setCurrentIndex(idx)
        if tab.offline:
            self._update_tab_title(tab)
        return tab

    def _editor_context_actions(self) -> list:
        """Rechtsklick-Einträge für die Kontrollpunkte (einmal angelegt, von allen Tabs geteilt)."""
        if not hasattr(self, "_ctx_actions"):
            ins = QAction("📍  Kontrollpunkt hier einfügen  (Strg+K)", self)
            ins.triggered.connect(self._insert_checkpoint)
            rem = QAction("Alle Kontrollpunkte entfernen", self)
            rem.triggered.connect(self._remove_checkpoints)
            self._ctx_actions = [ins, rem]
        return self._ctx_actions

    def _close_tab(self, index: int):
        tab = self._tabs[index]
        if tab.editor.is_modified() or tab.device_dirty:
            ort = " auf dem Controller" if tab.device_path else ""
            reply = QMessageBox.question(
                self, "Ungespeicherte Änderungen",
                f'"{tab.display_name}" hat{ort} ungespeicherte Änderungen.\nTrotzdem schließen?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        self._tabs.pop(index)
        self._tab_widget.removeTab(index)
        if not self._tabs:
            self._new_tab()

    def _current_tab(self) -> EditorTab | None:
        idx = self._tab_widget.currentIndex()
        if 0 <= idx < len(self._tabs):
            return self._tabs[idx]
        return None

    def _on_tab_changed(self, index: int):
        tab = self._tabs[index] if 0 <= index < len(self._tabs) else None
        if tab:
            self._status_file.setText(self._tab_location(tab))
        self._show_syntax_issue()
        if hasattr(self, "_debug_log_panel"):
            self._debug_log_panel.set_program(self._protocol_program(tab))

    def _show_syntax_issue(self):
        """Zeigt den Syntaxfehler des aktuellen Tabs in der Statusleiste (oder nichts)."""
        if not hasattr(self, "_status_syntax"):
            return
        tab = self._current_tab()
        issue = tab.editor.syntax_issue if tab else None
        if issue is None:
            self._status_syntax.setVisible(False)
            return
        from html import escape
        kurz = issue.text_de.split(" – ")[0]   # Kern der Erklärung; Rest im Tooltip
        self._status_syntax.setText(
            f'<a href="#" style="color:{THEME["error"]}; text-decoration:none;">'
            f'⚠ Zeile {issue.line}: {escape(kurz)}</a>')
        self._status_syntax.setToolTip(
            f"{issue.text_de}\n\nPython meldet: {issue.etype}: {issue.message}\n"
            f"Klicken springt zur Zeile {issue.line}.")
        self._status_syntax.setVisible(True)

    def _goto_syntax_issue(self, *_args):
        tab = self._current_tab()
        issue = tab.editor.syntax_issue if tab else None
        if issue:
            tab.editor.goto_line(issue.line)
            tab.editor.sci.setFocus()

    def _tab_location(self, tab: EditorTab) -> str:
        """Pfad für die Statusleiste – bei Controller-Dateien der Pfad dort."""
        if tab.device_path:
            return f"📟  Controller ({tab.device_port}): /{tab.device_path}"
        return tab.filepath or tab.display_name

    def _update_tab_title(self, tab: EditorTab):
        idx = self._tabs.index(tab)
        dirty = tab.editor.is_modified() or tab.device_dirty
        prefix = "📟 " if tab.device_path else ""
        if tab.offline:
            prefix += "⚠ "
        title = ("● " if dirty else "") + prefix + tab.display_name
        self._tab_widget.setTabText(idx, title)
        bar = self._tab_widget.tabBar()
        if tab.device_path:
            bar.setTabTextColor(idx, QColor(THEME["warning"]))
            bar.setTabToolTip(
                idx, f"Datei auf dem Controller ({tab.device_port}): /{tab.device_path}\n"
                     "Strg+S speichert direkt auf den Controller."
            )
        elif tab.offline:
            bar.setTabTextColor(idx, QColor(THEME["warning"]))
            bar.setTabToolTip(
                idx, f"{tab.filepath}\nServer nicht erreichbar – es gilt die lokale Kopie.\n"
                     "Mit „Speichern unter“ lässt sich die Datei woanders ablegen.")
        else:
            bar.setTabTextColor(idx, QColor())
            bar.setTabToolTip(idx, tab.filepath or "")

    # ──────────────────────────────────────────────────────────────────────
    # Dateioperationen
    # ──────────────────────────────────────────────────────────────────────
    def _open_file(self):
        start_dir = self._cfg.sketchbook if os.path.isdir(self._cfg.sketchbook) else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self, "Datei öffnen", start_dir,
            "Python-Dateien (*.py);;Alle Dateien (*)"
        )
        if path:
            self._open_file_path(path)

    def _open_file_path(self, path: str):
        # Prüfen ob bereits geöffnet
        for i, tab in enumerate(self._tabs):
            if tab.filepath == path:
                self._tab_widget.setCurrentIndex(i)
                return
        self._new_tab(path)

    def _open_device_file(self, local_path: str, port: str, remote_path: str):
        """Öffnet eine vom Controller geladene Datei zum direkten Bearbeiten."""
        for i, tab in enumerate(self._tabs):
            if tab.filepath == local_path:
                # Erneut geöffnet: unveränderten Tab mit dem frischen Stand
                # vom Controller aktualisieren, Änderungen aber nie verwerfen.
                if not tab.editor.is_modified() and not tab.device_dirty:
                    try:
                        with open(local_path, encoding="utf-8") as f:
                            tab.editor.set_text(f.read())
                        if hasattr(tab.editor, "sci"):
                            tab.editor.sci.setModified(False)
                    except Exception as e:
                        self._console.append_error(f"Datei konnte nicht geladen werden: {e}\n")
                tab.device_port = port
                self._tab_widget.setCurrentIndex(i)
                return
        tab = self._new_tab(local_path)
        if hasattr(tab.editor, "sci"):
            tab.editor.sci.setModified(False)   # frisch geladen = unverändert
        self._mark_device_tab(tab, port, remote_path)

    def _mark_device_tab(self, tab: EditorTab, port: str | None, remote_path: str | None):
        """Kennzeichnet einen Tab als Controller-Datei (oder hebt das auf)."""
        tab.device_port = port if remote_path else None
        tab.device_path = remote_path
        tab.device_dirty = False
        tab.editor.set_device_banner(
            f"📟  Datei auf dem Controller ({port}): /{remote_path}"
            "  –  Strg+S speichert direkt auf den Controller"
            if remote_path else None
        )
        self._update_tab_title(tab)
        if tab is self._current_tab():
            self._status_file.setText(self._tab_location(tab))

    def _save_file(self):
        tab = self._current_tab()
        if not tab:
            return
        if tab.filepath:
            if tab.device_path:
                self._do_save(tab, tab.filepath, silent=True)
                self._save_tab_to_device(tab)
            else:
                self._do_save(tab, tab.filepath)
        else:
            self._save_file_as()

    def _save_tab_to_device(self, tab: EditorTab):
        """Schreibt die lokale Arbeitskopie zurück auf den Controller."""
        if not self._acquire_port():
            return
        port, remote = tab.device_port, tab.device_path
        self._console.append_info(f"↑  Speichere /{remote} auf dem Controller ({port}) …\n")
        cmd = [*tool_command("mpremote"), "connect", port,
               "cp", tab.filepath, f":{remote}"]
        proc = ProcessRunner(cmd)

        def _done(rc: int):
            self._release_port()
            if tab not in self._tabs:
                return
            if rc == 0:
                # Nur als übertragen markieren, wenn seither nichts mehr
                # lokal gespeichert wurde – sonst bleibt der Punkt stehen.
                if not tab.editor.is_modified():
                    tab.device_dirty = False
                self._console.append_success(f"✓  Auf dem Controller gespeichert: /{remote}\n")
                self._status_file.setText(f"💾  Auf dem Controller gespeichert: /{remote}")
            else:
                tab.device_dirty = True
                self._console.append_error(
                    "✗  Speichern auf dem Controller fehlgeschlagen – ist er noch "
                    "angeschlossen und läuft gerade kein Programm?\n"
                )
            self._update_tab_title(tab)

        proc.output.connect(
            lambda text, kind: self._console.append_error(text) if kind != "stdout" else None
        )
        proc.finished_run.connect(_done)
        self._retire_process()
        proc.start()
        self._process = proc

    def _save_file_as(self):
        tab = self._current_tab()
        if not tab:
            return
        start_dir = self._cfg.sketchbook if os.path.isdir(self._cfg.sketchbook) else str(Path.home())
        dlg = _SaveAsDialog(
            self,
            "Speichern als",
            start_dir,
            "Python-Dateien (*.py);;Textdateien (*.txt);;"
            "JSON-Dateien (*.json);;CSV-Dateien (*.csv);;Alle Dateien (*)",
        )
        dlg.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dlg.setFileMode(QFileDialog.FileMode.AnyFile)
        # Nicht-nativer Dialog verhindert Fullscreen-Verhalten auf manchen Linux-Setups.
        dlg.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        dlg.resize(900, 620)
        dlg.setWindowState(dlg.windowState() & ~Qt.WindowState.WindowFullScreen)

        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selectedFiles():
            path = dlg.selectedFiles()[0]
            # Der nicht-native Dialog hängt die Endung des gewählten Filters
            # nicht selbst an – ohne Endung im Namen ergänzen wir sie hier.
            m = re.search(r"\(\*(\.\w+)", dlg.selectedNameFilter())
            if m and not os.path.splitext(path)[1]:
                path += m.group(1)
                if os.path.exists(path) and QMessageBox.question(
                    self, "Überschreiben?",
                    f'"{os.path.basename(path)}" existiert bereits. Ersetzen?',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                ) != QMessageBox.StandardButton.Yes:
                    return
            tab.filepath = path
            tab.editor.set_filepath(path)
            # „Speichern als“ legt eine Datei auf dem Rechner an – der Tab
            # gehört ab jetzt nicht mehr zum Controller.
            if tab.device_path:
                self._mark_device_tab(tab, None, None)
            self._do_save(tab, path)
            self._update_tab_title(tab)

    def _do_save(self, tab: EditorTab, path: str, silent: bool = False):
        try:
            # newline="\n": kein Umschreiben in \r\n auf Windows – die Datei
            # bleibt beim Laden/Speichern-Zyklus byte-identisch.
            text = tab.editor.get_text()
            offline_cache.store(path, text)   # zuerst lokal sichern – der Server kann hängen
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            if tab.offline:
                tab.offline = False
                self._console.append_success(f"Server wieder erreichbar – gespeichert: {path}\n")
            if hasattr(tab.editor, "sci"):
                tab.editor.sci.setModified(False)
            if tab.device_path:
                # Nur die lokale Arbeitskopie ist aktuell; _save_tab_to_device
                # setzt das nach erfolgreicher Übertragung wieder zurück.
                tab.device_dirty = True
            self._update_tab_title(tab)
            self._status_file.setText(f"💾  Gespeichert: {os.path.basename(path)}")
            # Statusmeldung nach 3 Sekunden zurücksetzen
            from PyQt6.QtCore import QTimer
            QTimer.singleShot(3000, lambda: self._status_file.setText(path))
            if not silent:
                self._console.append_success(f"Gespeichert: {path}\n")
        except Exception as e:
            first = not tab.offline
            tab.offline = True
            if silent:
                # Kein Dialog bei Autosave/Ausführen: eine Meldung pro Ausfall genügt.
                if first:
                    self._console.append_error(
                        f"Speichern auf {path} nicht möglich ({e}). Die Änderungen sind lokal "
                        "gesichert; das Programm läuft von der lokalen Kopie. Mit „Speichern "
                        "unter“ lässt es sich woanders ablegen.\n")
            else:
                QMessageBox.critical(
                    self, "Fehler beim Speichern",
                    f"{e}\n\nDie Änderungen sind lokal gesichert. Mit „Speichern unter“ "
                    "kannst du die Datei an einem anderen Ort ablegen.")
            self._update_tab_title(tab)

    # ──────────────────────────────────────────────────────────────────────
    # Bearbeiten-Aktionen
    # ──────────────────────────────────────────────────────────────────────
    def _undo(self):
        tab = self._current_tab()
        if tab and hasattr(tab.editor, "sci"):
            tab.editor.sci.undo()

    def _redo(self):
        tab = self._current_tab()
        if tab and hasattr(tab.editor, "sci"):
            tab.editor.sci.redo()

    def _focus_target(self):
        """Widget mit Tastaturfokus – aber nur, wenn es NICHT der Code-Editor ist.

        Die Menü-Kürzel Strg/Cmd+X/C/V gelten fensterweit und würden sonst immer
        den Editor ansprechen, selbst wenn Ausgabe, Shell, Eingabefelder oder das
        KI-Fenster (Webansicht) den Fokus haben.
        """
        w = QApplication.focusWidget()
        while w is not None:
            if isinstance(w, (QTextEdit, QPlainTextEdit, QLineEdit)):
                return w
            if _WEBVIEW_TYPES and isinstance(w, _WEBVIEW_TYPES):
                return w
            if hasattr(w, "SCI_GETTEXT"):      # QsciScintilla → normaler Editor-Pfad
                return None
            w = w.parentWidget()
        return None

    def _edit_command(self, name: str):
        """Führt cut/copy/paste im fokussierten Widget aus, sonst im Editor."""
        target = self._focus_target()
        if target is not None:
            if _WEBVIEW_TYPES and isinstance(target, _WEBVIEW_TYPES):
                action = {"cut": "Cut", "copy": "Copy", "paste": "Paste"}[name]
                target.page().triggerAction(getattr(_WebAction, action))
            else:
                getattr(target, name)()
            return
        tab = self._current_tab()
        if tab and hasattr(tab.editor, "sci"):
            getattr(tab.editor.sci, name)()

    def _cut(self):
        self._edit_command("cut")

    def _copy(self):
        self._edit_command("copy")

    def _paste(self):
        self._edit_command("paste")

    def _show_find(self):
        tab = self._current_tab()
        if tab and hasattr(tab.editor, "show_find"):
            tab.editor.show_find()

    def _show_replace(self):
        tab = self._current_tab()
        if tab and hasattr(tab.editor, "show_replace"):
            tab.editor.show_replace()

    def _comment_selection(self):
        tab = self._current_tab()
        if tab:
            tab.editor.comment_selection()

    def _uncomment_selection(self):
        tab = self._current_tab()
        if tab:
            tab.editor.uncomment_selection()

    def _toggle_comment(self):
        tab = self._current_tab()
        if tab:
            tab.editor.toggle_comment()

    # ────────────────────────────────────────────────────────────────────��─
    # Modus & Board
    # ──────────────────────────────────────────────────────────────────────
    def _on_mode_changed(self, mode: str):
        self._mode = mode
        is_upy = self._mode == "micropython"
        _note(f"Moduswechsel → {self._mode}")
        self._m_upy.setEnabled(is_upy)
        self._m_python.setEnabled(not is_upy)
        for act in getattr(self, "_dbg_actions", []):
            act.setEnabled(not is_upy)
        self._act_i2c_scan_dbg.setEnabled(is_upy)
        self._debug_btn_act.setVisible(not is_upy)
        if hasattr(self, "_debug_log_panel"):
            self._debug_log_panel.set_mode(self._mode)   # Leitfaden: lokal ohne Hardware-Schritte
        if is_upy:
            self._debug_end()
        self._port_sep_act.setVisible(is_upy)
        self._port_combo_act.setVisible(is_upy)
        self._port_refresh_act.setVisible(is_upy)
        self._act_upload.setVisible(is_upy)
        self._act_upload_many.setVisible(is_upy)
        self._upload_btn_act.setVisible(is_upy)
        self._reset_btn_act.setVisible(is_upy)
        self._device_panel.setVisible(is_upy)
        if is_upy:
            port = self._get_serial_port(silent=True)
            self._file_panel.set_device_connected(bool(port))
            _note(f"Port im Modus: {port}")
            if port:
                # Beim Zurückwechseln ist die Port-Liste unverändert, der Scan löst dann
                # nichts mehr aus – Dateiliste hier selbst neu aufbauen.
                self._device_panel.refresh(port)
                _note("Dateiliste angestoßen")
            self._refresh_ports()
            _note("Port-Scan angestoßen")
            self._port_scan_timer.start()
            self._status_mode.setText("MicroPython")
            self._left_splitter.setSizes([300, 250])
        else:
            self._port_scan_timer.stop()
            ble_board.release_others(None)   # andere Geräte sollen das Board wieder finden
            self._status_mode.setText("Python (lokal)")
            self._file_panel.set_device_connected(False)
            self._device_panel.refresh("")
            self._left_splitter.setSizes([600, 0])

    def _set_board(self, board_id: str):
        self._board = board_id

    # ──────────────────────────────────────────────────────────────────────
    # Programmausführung
    # ──────────────────────────────────────────────────────────────────────
    # ── Block-Editor ──────────────────────────────────────────────────────
    def _open_block_editor(self):
        """Öffnet das Blockly-Extrafenster (einmalig, dann nach vorne holen)."""
        win = getattr(self, "_block_window", None)
        if win is None:
            win = BlockEditorWindow(self)
            win.code_generated.connect(self._insert_block_code)
            self._block_window = win
        win.show()
        win.raise_()
        win.activateWindow()

    # ── PAP-Editor ────────────────────────────────────────────────────────
    def _open_pap_editor(self):
        """Öffnet den PAP-Editor im Extrafenster (einmalig, dann nach vorne holen).

        Das Fenster bleibt beim Schließen erhalten, damit ein gezeichneter
        Ablaufplan beim nächsten Öffnen noch da ist.
        """
        win = getattr(self, "_pap_window", None)
        if win is None:
            # Als Callable, damit ein spaeter geaenderter Sketchbook-Ordner
            # beim Speichern automatisch greift.
            win = PapEditorWindow(self, sketchbook_dir=lambda: self._cfg.sketchbook)
            self._pap_window = win
        win.show()
        win.raise_()
        win.activateWindow()

    # ── IBD-Editor ────────────────────────────────────────────────────────
    def _open_ibd_editor(self):
        """Öffnet den IBD-Editor (Informationsfluss) im Extrafenster – wie der PAP-Editor."""
        win = getattr(self, "_ibd_window", None)
        if win is None:
            win = IbdEditorWindow(self, sketchbook_dir=lambda: self._cfg.sketchbook)
            self._ibd_window = win
        win.show()
        win.raise_()
        win.activateWindow()

    # ── SchaltLab (Schaltplan-Editor) ─────────────────────────────────────
    def _open_schaltlab(self):
        """Öffnet SchaltLab im Extrafenster – wie PAP- und IBD-Editor."""
        win = getattr(self, "_schaltlab_window", None)
        if win is None:
            win = SchaltLabWindow(self, sketchbook_dir=self._schaltlab_start_dir)
            self._schaltlab_window = win
        win.show()
        win.raise_()
        win.activateWindow()

    def _schaltlab_start_dir(self) -> str:
        """Ordner des aktuellen Programms (Projekt), sonst der Sketchbook-Ordner."""
        tab = self._current_tab()
        if tab is not None and tab.filepath and not tab.device_path:
            return os.path.dirname(os.path.abspath(tab.filepath))
        return self._cfg.sketchbook

    # ── Lernen: Parsons-Puzzle ────────────────────────────────────────────
    def _open_parsons(self):
        """Öffnet das Parsons-Puzzle (Puzzle-Datei laden oder aus Code erstellen)."""
        win = getattr(self, "_parsons_window", None)
        if win is None:
            win = ParsonsWindow(self)
            win.set_code_provider(self._current_editor_text)
            self._parsons_window = win
        win.show()
        win.raise_()
        win.activateWindow()

    def _open_csv_plot(self):
        """Öffnet die Datenauswertung (StatPlot); die Datei lädt man im Fenster selbst."""
        win = getattr(self, "_csv_window", None)
        if win is None:
            win = StatPlotWindow(self, sketchbook_dir=lambda: self._cfg.sketchbook,
                                 offline_first=self._cfg.statplot_offline)
            win.set_code_sink(self._open_code_in_new_tab)
            self._csv_window = win
        win.show()
        win.raise_()
        win.activateWindow()

    def _open_code_in_new_tab(self, code: str):
        """Erzeugten Code (z. B. aus der Datenauswertung) in einem neuen Tab öffnen."""
        tab = self._new_tab()
        tab.editor.set_text(code)
        self.raise_()
        self.activateWindow()

    def _run_predict_mode(self):
        """Vorhersage-Modus: erst Ausgabe vorhersagen, dann Programm starten."""
        tab = self._current_tab()
        if not tab:
            return
        from .predict_mode import PredictionDialog
        dlg = PredictionDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._pending_prediction = dlg.prediction()
        self._run_program()

    def _apply_blocks_enabled(self):
        """Blendet das Block-Editor-Feature je nach Einstellung ein/aus."""
        enabled = self._cfg.blocks_enabled
        if hasattr(self, "_m_blocks"):
            self._m_blocks.menuAction().setVisible(enabled)
        # Falls deaktiviert und ein Block-Fenster offen ist: schließen.
        if not enabled:
            win = getattr(self, "_block_window", None)
            if win is not None:
                win.close()

    def _blocks_from_current_code(self):
        """Menü „Blöcke": Code des aktiven Editor-Tabs als Blöcke anzeigen.

        Deterministischer Python→Blockly-Umwandler (py2blockly, AST-basiert –
        keine KI nötig). Nicht abbildbare Zeilen landen in Roh-Python-Blöcken,
        das Programm bleibt dadurch immer vollständig.
        """
        code = self._current_editor_text().strip()
        if not code:
            QMessageBox.information(
                self,
                "Code → Blöcke",
                "Der aktuelle Editor-Tab ist leer.\n\n"
                "Bitte zuerst eine Python-Datei öffnen oder Code schreiben.",
            )
            return
        self._open_blocks_from_code(code)

    def _open_blocks_from_code(self, code: str):
        """Python-Code als Blöcke im Block-Editor zeigen."""
        from .py2blockly import python_to_block_state
        try:
            state = python_to_block_state(code)
        except Exception as exc:
            self._console.append_error(f"Blöcke konnten nicht erzeugt werden: {exc}\n")
            return
        self._open_block_editor()
        win = getattr(self, "_block_window", None)
        if win is not None:
            win.load_block_state(state)

    def _insert_block_code(self, code: str):
        """Erzeugten Block-Code in den Editor schreiben.

        Wurde dasselbe Block-Programm bereits einmal umgewandelt, wird der
        bestehende Tab aktualisiert statt ein neuer geöffnet. Konvention (wie
        KI-Codegenerator): KEINE Kommentare im erzeugten Code – das Kommentieren
        ist Aufgabe der Schülerinnen und Schüler.
        """
        existing = getattr(self, "_block_tab", None)
        if existing is not None and existing in self._tabs:
            existing.editor.set_text(code)
            self._tab_widget.setCurrentWidget(existing.editor)
            self._console.append_info("🧩  Block-Code aktualisiert.\n")
        else:
            tab = self._new_tab()
            tab.editor.set_text(code)
            self._block_tab = tab
            self._console.append_info("🧩  Block-Code in neuen Tab übernommen.\n")
        self.raise_()
        self.activateWindow()

    def _run_program(self):
        self._launch_program()

    def _launch_program(self, debug_step: bool | None = None):
        """Startet das Programm. ``debug_step``: None = normaler Lauf, sonst Debugger
        (False = bis zum ersten Haltepunkt, True = Einzelschritt ab Zeile 1)."""
        # Vorhersage-Modus: am Anfang abgreifen, damit ein Abbruch (z. B.
        # „Speichern als" verworfen) keine Vorhersage für den nächsten Lauf liegen lässt.
        prediction = getattr(self, "_pending_prediction", None)
        self._pending_prediction = None

        tab = self._current_tab()
        if not tab:
            return
        # Unbenannte Datei: einmal Speichern-Dialog zeigen
        if not tab.filepath:
            self._save_file_as()
            if not tab.filepath:
                return
        else:
            # Lautlos speichern – kein Popup, nur Statusleiste
            self._do_save(tab, tab.filepath, silent=True)

        # Server nicht erreichbar → von der lokalen Zwischenkopie starten.
        run_file = tab.filepath
        if tab.offline:
            local = offline_cache.cache_path(tab.filepath)
            if local.is_file():
                run_file = str(local)

        tab.editor.clear_error_markers()
        self._console.clear_output()
        self._console.append_info(
            f"{'🐞' if debug_step is not None else '▶'}  Starte{' mit Debugger' if debug_step is not None else ''}: {tab.filepath}\n")
        if run_file != tab.filepath:
            self._console.append_info("   (Server nicht erreichbar – läuft von der lokalen Kopie)\n")
        self._last_run_file = run_file
        # Fehler-Zustand für diesen Lauf zurücksetzen
        self._run_stderr_buf = []
        self._last_error_traceback = ""
        self._user_stopped = False
        self._debug_before_run(tab)

        # Vorhersage-Modus für diesen Lauf aktivieren (Ausgabe sammeln + vergleichen)
        self._prediction = prediction
        self._predict_mode = prediction is not None
        self._run_stdout_buf = []

        self._debug_end()
        self._retire_process()
        if self._mode == "python":
            python = self._get_python_executable()
            cmd = [python, "-u", run_file]
            # Ungepufferte, UTF-8-Ausgabe erzwingen – greift auch für
            # Subprozesse, die das Schüler-Programm selbst startet, sodass
            # Ausgaben/Fehler sofort statt verzögert erscheinen.
            env = python_env(python)   # inkl. Benutzer-Paketordner der Runtime
            env["PYTHONUNBUFFERED"] = "1"
            env["PYTHONIOENCODING"] = "utf-8"
            if debug_step is not None:
                cmd = self._debug_begin(tab, python, debug_step, run_file)
                if cmd is None:
                    return
            self._process = ProcessRunner(cmd, cwd=os.path.dirname(run_file), env=env)
        else:
            # MicroPython: Raw-REPL über pyserial (stdin-Forwarding)
            port = self._get_serial_port()
            if not port:
                return
            if self._port_busy or self._device_cmd_busy:
                # Unter Windows kann nur ein Prozess den COM-Port öffnen – ein
                # gleichzeitiger Start würde mit „Zugriff verweigert“ scheitern.
                self._console.append_error(
                    "⚠  Der Controller ist gerade beschäftigt (Dateiliste, Download "
                    "oder Upload). Bitte einen Moment warten und erneut starten.\n")
                return
            runner = ble_board.BleRunner if ble_board.is_ble(port) else MicroPythonRunner
            self._process = runner(port, run_file)
        self._process.output.connect(self._on_process_output)
        self._process.finished_run.connect(self._on_process_done)
        self._process.start()
        self._console.set_active_runner(self._process)

    # ── Debugger (lokales Python) ──────────────────────────────────────────
    def _start_debug(self, step: bool):
        if self._mode != "python":
            self._console.append_info(
                "Der Debugger gibt es für lokales Python. Auf dem Controller helfen "
                "Kontrollpunkte (Rechtsklick im Editor).\n")
            return
        self._launch_program(debug_step=step)

    def _debug_step_key(self, cmd: str):
        """F10/F11: laufende Sitzung weiterschalten, sonst im Einzelschritt starten."""
        if self._debug_session is None:
            self._start_debug(step=True)
        else:
            self._debug_command(cmd)

    def _debug_begin(self, tab, python: str, step: bool, run_file: str | None = None):
        from .debugger import DebugSession, runner_script
        runner = runner_script()
        if not runner:
            self._console.append_error("Debugger-Datei nicht gefunden (assets/debug).\n")
            return None
        try:
            session = DebugSession(tab.editor.breakpoint_lines(), self._debug_panel.watches(), step)
        except OSError as e:
            self._console.append_error(f"Debugger konnte nicht starten: {e}\n")
            return None
        session.paused.connect(self._on_debug_paused)
        self._debug_session = session
        self._debug_tab = tab
        self._debug_panel.start(step)
        if not step and not tab.editor.breakpoint_lines():
            self._console.append_info(
                "   Kein Haltepunkt gesetzt – das Programm läuft durch. Klick links neben die "
                "Zeilennummer setzt einen (F9), F10 startet Schritt für Schritt.\n")
        sizes = self._right_splitter.sizes()
        if len(sizes) == 3 and sizes[1] < 180:
            want = 240
            self._right_splitter.setSizes([max(120, sizes[0] - (want - sizes[1])), want, sizes[2]])
        return [python, "-u", runner, str(session.port), run_file or tab.filepath]

    def _debug_end(self):
        session, tab = self._debug_session, self._debug_tab
        self._debug_session = self._debug_tab = None
        if session is not None:
            session.close()
            session.deleteLater()
        if tab is not None:
            tab.editor.set_debug_line(None)
        self._debug_panel.finish()

    def _on_debug_paused(self, msg: dict):
        self._debug_panel.show_paused(msg)
        if msg.get("reason", "stop") == "stop" and self._debug_tab is not None:
            if self._tab_widget.indexOf(self._debug_tab.editor) >= 0:
                self._tab_widget.setCurrentWidget(self._debug_tab.editor)
            self._debug_tab.editor.set_debug_line(msg.get("line"))
        elif self._debug_tab is not None:
            self._debug_tab.editor.set_debug_line(msg.get("line"))

    def _debug_command(self, cmd: str):
        if cmd == "stop":
            self._stop_program()
            return
        if self._debug_session is None or not self._debug_panel.is_paused():
            return
        self._debug_panel.set_running()
        if self._debug_tab is not None:
            self._debug_tab.editor.set_debug_line(None)
        self._debug_session.send({"cmd": cmd})

    def _debug_watches_changed(self, exprs: list):
        if self._debug_session is None:
            return
        self._debug_session.send({"cmd": "watches", "exprs": exprs})
        if self._debug_panel.is_paused():
            self._debug_session.send({"cmd": "select", "index": self._debug_panel.current_index()})

    def _debug_select_frame(self, index: int):
        if self._debug_session is not None:
            self._debug_session.send({"cmd": "select", "index": index})

    def _on_breakpoints_changed(self, tab):
        if self._debug_session is not None and tab is self._debug_tab:
            self._debug_session.send({"cmd": "breakpoints", "lines": tab.editor.breakpoint_lines()})

    def _toggle_breakpoint_here(self):
        tab = self._current_tab()
        if tab:
            tab.editor.toggle_breakpoint(tab.editor.cursor_line())

    def _clear_breakpoints(self):
        tab = self._current_tab()
        if tab:
            tab.editor.clear_breakpoints()

    def _stop_program(self):
        if self._process and self._process.isRunning():
            self._user_stopped = True   # kein Fehlerhinweis für bewussten Abbruch
            self._process.terminate_process()
            self._console.flush_now()
            self._console.append_info("\n■  Abgebrochen.\n")
        self._console.set_active_runner(None)

    def _toggle_plotter(self, checked: bool):
        """Blendet den Serial Plotter (Live-Graph der Zahlenausgabe) ein/aus."""
        self._console.set_plotter_visible(checked)

    def _create_claude_terminal_panel(self):
        """Claude-Terminal nur mit KOALINO_DEV_TOOLS=1; sonst wird terminal_panel
        (und damit pyte) gar nicht erst importiert. Fehlt pyte (Release-Build),
        bleibt das Werkzeug einfach aus."""
        if not dev_tools_enabled():
            return None
        try:
            from .terminal_panel import ClaudeTerminalPanel
        except ImportError as exc:
            _note(f"Claude-Terminal nicht verfügbar: {exc}")
            return None
        return ClaudeTerminalPanel()

    def _toggle_claude_terminal(self):
        """Entwickler-Werkzeug (Ctrl+Alt+Shift+C, nur mit KOALINO_DEV_TOOLS=1):
        Terminal mit `claude` im Sketchbook-Ordner ein-/ausblenden.

        Bewusst kein Fehlerdialog, wenn `claude` fehlt – ohne die CLI soll das
        Kürzel einfach gar nichts tun.
        """
        if self._claude_terminal_panel is None:
            return
        from .terminal_panel import find_claude_binary, pty_available
        if not pty_available() or not find_claude_binary():
            return
        currently_shown = (
            self._ai_stack.isVisible()
            and self._ai_stack.currentWidget() is self._claude_terminal_panel
        )
        if currently_shown:
            self._apply_settings()   # zurück zum regulären KI-Panel-Zustand
            return
        self._main_splitter.setCollapsible(2, False)
        self._ai_stack.setMinimumWidth(0)
        self._ai_stack.setMaximumWidth(16777215)
        self._ai_stack.setCurrentWidget(self._claude_terminal_panel)
        self._ai_stack.setVisible(True)
        sizes = self._main_splitter.sizes()
        if sizes[2] == 0:
            total = sum(sizes)
            self._main_splitter.setSizes([sizes[0], total - sizes[0] - 520, 520])
        self._claude_terminal_panel.start_claude(self._cfg.sketchbook)
        self._claude_terminal_panel.focus_terminal()

    def _open_worksheet_preview(self, path: str):
        """Arbeitsblatt-Vorschau öffnen – unabhängig vom eingestellten
        Chatbot-Modus (Settings bleiben unverändert)."""
        self._main_splitter.setCollapsible(2, False)
        self._ai_stack.setMinimumWidth(0)
        self._ai_stack.setMaximumWidth(16777215)
        self._ai_stack.setCurrentWidget(self._worksheet_panel)
        self._ai_stack.setVisible(True)
        sizes = self._main_splitter.sizes()
        if sizes[2] == 0:
            total = sum(sizes)
            self._main_splitter.setSizes([sizes[0], total - sizes[0] - 520, 520])
        self._worksheet_panel.load_file(path)
        self._sync_activity_bar()

    def _close_worksheet_preview(self):
        self._apply_settings()   # zurück zum regulären, Settings-gesteuerten KI-Panel

    def _on_worksheet_insert_code(self, code: str):
        tab = self._current_tab()
        if tab is None:
            self.statusBar().showMessage(
                "Kein Editor-Tab geöffnet – Code konnte nicht eingefügt werden.", 4000
            )
            return
        tab.editor.insert_at_cursor(code)
        self._update_tab_title(tab)

    def _current_editor_text(self) -> str:
        """Liefert den Code des aktuell aktiven Editor-Tabs."""
        tab = self._current_tab()
        return tab.editor.get_text() if tab else ""

    def _on_process_output(self, text: str, kind: str):
        self._debug_track_output(text, kind)
        if kind == "stderr":
            self._console.append_program_error(text)
            self._run_stderr_buf.append(text)   # für Fehlerhinweis nach Programmende
            # Fehlerzeilen im Editor markieren
            import re
            for m in re.finditer(r'File "([^"]+)", line (\d+)', text):
                fp, ln = m.group(1), int(m.group(2))
                resolved_fp = self._resolve_traceback_file(fp)
                tab = self._current_tab()
                if (
                    tab
                    and tab.filepath
                    and resolved_fp
                    and os.path.abspath(resolved_fp) == os.path.abspath(tab.filepath)
                ):
                    tab.editor.mark_error_line(ln)
        else:
            self._console.append_program_output(text)
            if getattr(self, "_predict_mode", False):
                self._run_stdout_buf.append(text)

    def _on_process_done(self, code: int):
        if self.sender() in (None, self._process):   # nicht für einen abgelösten Lauf
            self._debug_end()
        # Restpuffer leeren, damit die Abschlussmeldung wirklich zuletzt erscheint
        self._console.flush_now()
        self._console.set_active_runner(None)
        if self._mode == "micropython":
            # Nach Lauf/Stop im MicroPython-Modus Dateiliste automatisch aktualisieren.
            QTimer.singleShot(250, self._refresh_device_files_after_run)
        if code == 0:
            self._console.append_success(f"\n✓  Programm beendet (Code {code})\n")
        else:
            self._console.append_error(f"\n✗  Programm beendet mit Code {code}\n")
            self._handle_program_error()
        self._debug_after_run(code)

        # Vorhersage-Modus: Vorhersage mit tatsächlicher Ausgabe vergleichen
        if getattr(self, "_predict_mode", False):
            self._predict_mode = False
            self._show_prediction_result()

    def _show_prediction_result(self):
        from .predict_mode import ResultDialog, compare_outputs
        actual = "".join(getattr(self, "_run_stdout_buf", []))
        matches, _, _ = compare_outputs(self._prediction or "", actual)
        ResultDialog(self._prediction or "", actual, matches, self).exec()

    def _handle_program_error(self):
        """Nach einem Absturz: verständlichen Hinweis zeigen (Fehlerhilfe in Stufen)."""
        if self._user_stopped:
            return   # vom Nutzer abgebrochen – kein echter Programmfehler
        traceback_text = "".join(self._run_stderr_buf).strip()
        if not traceback_text:
            return
        self._last_error_traceback = traceback_text
        self._sync_debug_log()      # offene Runde gehört zur gerade gelaufenen Datei
        self._console.flush_now()   # Traceback steht sicher vor den Hinweisen
        from .error_hints import analyze, detect_busy, traceback_frames
        hint = analyze(traceback_text, self._debug_level)
        if hint is None and not traceback_frames(traceback_text):
            # Keine Python-Meldung, sondern ein Problem mit dem Board selbst (Start nicht
            # bestätigt, Verbindung weg): Schritt 0 bzw. 1 sagen schon, was zu tun ist.
            # Ein „Schritt 2 · Beobachten“ ohne Meldung wäre verwirrend.
            if self._mode == "micropython" and detect_busy(traceback_text) and not self._busy_shown:
                self._busy_shown = True
                self._show_busy()
            return
        self._show_observation(traceback_text)
        self._last_hint = hint
        self._hint_stage = 0
        if hint:
            stepped = self._cfg.debug_stepped
            final = hint.final_stage
            self._show_hint_stage(1, with_links=stepped or final == 1)
            if not stepped:
                for st in range(2, final + 1):
                    self._show_hint_stage(st, with_links=(st == final))

    # ──────────────────────────────────────────────────────────────────────
    # Fehler finden (Fehlerhilfe, Stände, Kontrollpunkte, Protokoll)
    # ──────────────────────────────────────────────────────────────────────
    def _snapshot_store(self):
        if self._snapshots is None:
            from .snapshots import SnapshotStore
            self._snapshots = SnapshotStore()
        return self._snapshots

    @staticmethod
    def _protocol_program(tab) -> str | None:
        """Programmdatei, neben der das Fehlerprotokoll liegt (nicht bei Controller-Dateien)."""
        if tab is None or tab.device_path:
            return None
        return tab.filepath

    def _sync_debug_log(self):
        self._debug_log_panel.set_program(self._protocol_program(self._current_tab()))

    def _run_tab(self):
        """Tab der zuletzt gestarteten Datei (Fallback: aktueller Tab)."""
        if self._last_run_file:
            target = os.path.abspath(self._last_run_file)
            cur = self._current_tab()
            if cur and cur.filepath and os.path.abspath(cur.filepath) == target:
                return cur   # gleiche Datei evtl. in mehreren Tabs – der aktive zählt
            for tab in self._tabs:
                if tab.filepath and os.path.abspath(tab.filepath) == target:
                    return tab
        return self._current_tab()

    def _debug_before_run(self, tab):
        """Lauf-Stand anlegen und Änderung seit dem letzten Lauf melden."""
        self._danger_shown = False
        self._busy_shown = False
        self._danger_tail = ""
        self._last_own_line = None
        self._kp_partial = ""
        self._kp_reached = []
        self._last_hint = None
        self._hint_stage = 0
        self._run_snapshot = None
        self._run_change_text = ""
        if not tab or not tab.filepath:
            return
        from .snapshots import change_summary
        text = tab.editor.get_text()
        store = self._snapshot_store()
        try:
            prev = store.previous(tab.filepath)
            prev_text = store.read(tab.filepath, prev.id) if prev else None
            stand = store.add(tab.filepath, text)
        except OSError:
            return
        self._run_snapshot = (tab.filepath, stand.id)
        if prev_text is None:
            return
        lines = change_summary(prev_text, text)
        n = len(lines)
        zeilen = ", ".join(map(str, lines[:6])) + (" …" if n > 6 else "")
        if n == 0:
            self._run_change_text = "keine Änderung"
            msg = "   Seit dem letzten Lauf: nichts geändert.\n"
        elif n == 1:
            self._run_change_text = f"1 Stelle, Zeile {lines[0]}"
            msg = f"   Seit dem letzten Lauf: 1 Stelle geändert (Zeile {lines[0]}).\n"
        else:
            self._run_change_text = f"{n} Stellen, Zeilen {zeilen}"
            msg = (f"   Seit dem letzten Lauf: {n} Stellen geändert (Zeilen {zeilen}) – "
                   "im Zyklus testest du eine Änderung nach der anderen.\n")
        if self._cfg.debug_change_hint:
            self._console.append_info(msg)

    def _debug_track_output(self, text: str, kind: str):
        """Ausgabe mitlesen: Kontrollpunkte (K1, K2 …) und Schritt-0-Anzeichen."""
        if self._mode == "micropython" and not self._danger_shown:
            from .error_hints import detect_danger
            self._danger_tail = (getattr(self, "_danger_tail", "") + text)[-400:]
            danger = detect_danger(self._danger_tail)
            if danger:
                self._danger_shown = True
                QTimer.singleShot(0, lambda d=danger: self._show_danger(d))
        if kind == "stdout":
            parts = (self._kp_partial + text).split("\n")
            self._kp_partial = parts.pop()[-200:]
            self._collect_checkpoints(parts)

    def _collect_checkpoints(self, lines):
        from .checkpoints import reached_in_output
        for ln in lines:
            self._kp_reached.extend(reached_in_output(ln.strip()))

    def _flush_kp_partial(self):
        if self._kp_partial:
            self._collect_checkpoints([self._kp_partial])
            self._kp_partial = ""

    def _show_busy(self):
        """Schritt 1 · Läuft schon was? – das Board hat den Programmstart nicht bestätigt."""
        from . import debug_guide as guide
        self._console.flush_now()
        self._console.append_info(guide.step1_text(self._debug_level))

    def _show_danger(self, kind: str):
        from .error_hints import danger_text
        self._console.flush_now()
        self._console.append_warning(danger_text(kind, self._debug_level))

    def _checkpoint_line(self, error: bool) -> str | None:
        """Satz zu den Kontrollpunkten dieses Laufs (None, wenn das Programm keine hat)."""
        from .checkpoints import is_checkpoint, line_of
        tab = self._run_tab()
        code = tab.editor.get_text() if tab else ""
        if not any(is_checkpoint(ln) for ln in code.split("\n")):
            return None
        from .error_hints import is_compile_error
        if error and not self._kp_reached and is_compile_error(self._last_error_traceback):
            # SyntaxError & Co.: Python hat die Datei gar nicht erst ausgeführt –
            # „vor K1" wäre falsch, die Kontrollpunkte konnten nichts zeigen.
            return ("📍  Kontrollpunkte helfen hier nicht: Bei diesem Fehler liest Python dein "
                    "Programm gar nicht erst ein – keine Zeile läuft, auch K1 nicht.")
        if self._kp_reached:
            last = self._kp_reached[-1]
            if error:
                ln = line_of(code, last)
                return (f"📍  Letzter erreichter Kontrollpunkt: K{last}"
                        + (f" (Zeile {ln})" if ln else "") + " – der Fehler liegt dahinter.")
            return "📍  Erreichte Kontrollpunkte: " + ", ".join(
                f"K{n}" for n in dict.fromkeys(self._kp_reached))
        return ("📍  Kein Kontrollpunkt erreicht – der Fehler liegt vor K1." if error
                else "📍  Kein Kontrollpunkt erreicht.")

    def _show_observation(self, traceback_text: str):
        """Schritt 2 · Beobachten: „Hier beginnt deine Suche“ (eigene Datei vs. Bibliothek)
        und die Kontrollpunkte des Laufs."""
        from . import debug_guide as guide
        from .error_hints import search_start, traceback_frames
        self._flush_kp_partial()
        target = os.path.abspath(self._last_run_file) if self._last_run_file else None

        def is_own(fname: str) -> bool:
            resolved = self._resolve_traceback_file(fname)
            return bool(resolved and target and os.path.abspath(resolved) == target)

        lvl = self._debug_level
        lines = [guide.step_header("beobachten", lvl),
                 "   Lies die Meldung von unten und beachte die Zeilennummer." if lvl == "kl89"
                 else "   Schreib die Meldung wörtlich ab – mit Zeilennummer."]
        own, origin = search_start(traceback_frames(traceback_text), is_own)
        self._last_own_line = own[1] if own else None
        if own is not None:
            tab = self._run_tab()
            code_lines = tab.editor.get_text().split("\n") if tab else []
            code_line = code_lines[own[1] - 1].strip() if 0 < own[1] <= len(code_lines) else ""
            lines.append(f"   📍 Hier beginnt deine Suche: Zeile {own[1]} in deiner Datei"
                         + (f":   {code_line}" if code_line else ""))
            if origin:
                name = os.path.basename(origin[0])
                lib = (name.startswith("nitbw_") or "site-packages" in origin[0]
                       or "/lib/" in origin[0].replace("\\", "/")
                       or not os.path.isfile(self._resolve_traceback_file(origin[0]) or ""))
                art = "Bibliothek – dort nichts ändern" if lib else "andere Datei"
                lines.append(f"      Die Meldung entsteht in {name}, Zeile {origin[1]} ({art}).")
        kp = self._checkpoint_line(error=True)
        if kp:
            lines.append("   " + kp)
        self._console.append_hint("\n".join(lines) + "\n")

    def _append_console_links(self, links: list[tuple[str, str]]):
        """Klickbare Schritte unter einer Konsolenmeldung."""
        if not links:
            return
        self._console.append_info("   ")
        for label, action in links:
            self._console.append_action_link(label, action)
        self._console.append_info("\n")

    def _show_hint_stage(self, stage: int, with_links: bool = True):
        """Eine Hilfestufe von „Eingrenzen“ anzeigen (Stufen siehe ErrorHint.final_stage)."""
        hint = self._last_hint
        if hint is None or stage != self._hint_stage + 1:
            return
        self._hint_stage = stage
        self._console.append_hint(hint.render(stage))
        if not with_links:
            return
        links: list[tuple[str, str]] = []
        final = hint.final_stage
        if self._cfg.debug_stepped and stage < final:
            if hint.level == "kl89":
                links.append(("▸ Was prüfe ich?", f"hint{stage + 1}"))
            else:
                links.append(("▸ Wo suche ich?" if stage == 1 else "▸ Verdächtige & erster Test",
                              f"hint{stage + 1}"))
        if stage == final and hint.aktion == "i2c_scan" and self._mode == "micropython":
            links.append(("🔍 I2C-Scan starten", "i2c_scan"))
        # Ist schon eine Runde offen, geht es dort weiter – kein neuer Eintrag.
        if (stage == final or (hint.level != "kl89" and stage == 1)) \
                and self._debug_log_panel.open_round() is None:
            links.append(("📝 Neue Zeile im Protokoll" if hint.level == "kl89"
                          else "📝 Neue Runde im Protokoll", "protokoll"))
        self._append_console_links(links)

    def _on_console_action(self, action: str):
        if action == "hint2":
            self._show_hint_stage(2)
        elif action == "hint3":
            self._show_hint_stage(3)
        elif action == "i2c_scan":
            self._open_i2c_scan()
        elif action == "protokoll":
            lines = [ln for ln in self._last_error_traceback.strip().splitlines() if ln.strip()]
            ist = lines[-1].strip() if lines else ""
            if ist and self._last_own_line:
                ist += f", Zeile {self._last_own_line}"
            self._open_debug_log()
            self._debug_log_panel.new_round(ist=ist)
        elif action == "ergebnis":
            self._open_debug_log()
            self._debug_log_panel.focus_result()
        elif action == "zurueck":
            self._restore_last_good()

    def _debug_after_run(self, code: int):
        """Ergebnis am Lauf-Stand eintragen, Lauf im Fehlerprotokoll vermerken und
        bei offener Runde Schritt 6 („Geklappt?“) anstoßen."""
        self._flush_kp_partial()
        if self._user_stopped:
            ergebnis = "stopped"
        else:
            ergebnis = "ok" if code == 0 else "error"
        meldung = ""
        if ergebnis == "error":
            lines = [ln for ln in self._last_error_traceback.strip().splitlines() if ln.strip()]
            meldung = lines[-1].strip()[:120] if lines else ""
        if self._run_snapshot:
            try:
                self._snapshot_store().set_result(*self._run_snapshot, ergebnis, meldung)
            except OSError:
                pass
        self._sync_debug_log()
        panel = self._debug_log_panel
        panel.record_run(ergebnis, self._run_change_text,
                         kp=self._kp_reached[-1] if self._kp_reached else None)
        if ergebnis == "ok":
            kp = self._checkpoint_line(error=False)
            if kp:
                self._console.append_hint(kp + "\n")
        if ergebnis in ("ok", "error") and panel.open_round() is not None:
            from . import debug_guide as guide
            ok = ergebnis == "ok"
            self._console.append_info(guide.step6_text(ok, panel.failed_in_a_row() >= 3, self._debug_level))
            links = [("📝 Ergebnis eintragen", "ergebnis")]
            if not ok:
                links.insert(0, ("⏪ Zurück zum letzten funktionierenden Stand", "zurueck"))
            self._append_console_links(links)

    # ── Fehlerprotokoll-Panel ──────────────────────────────────────────────
    def _open_debug_log(self):
        self._sync_debug_log()
        self._main_splitter.setCollapsible(2, False)
        self._ai_stack.setMinimumWidth(0)
        self._ai_stack.setMaximumWidth(16777215)
        self._ai_stack.setCurrentWidget(self._debug_log_panel)
        self._ai_stack.setVisible(True)
        sizes = self._main_splitter.sizes()
        if sizes[2] == 0:
            total = sum(sizes)
            self._main_splitter.setSizes([sizes[0], max(200, total - sizes[0] - 420), 420])
        self._sync_activity_bar()

    def _close_debug_log(self):
        """Protokoll schließen – der rechte Bereich bleibt danach leer
        (den KI-Assistenten blendet sein eigener Schalter ein)."""
        self._debug_log_panel.save()
        self._ai_stack.setVisible(False)
        self._sync_activity_bar()

    def _toggle_debug_log(self):
        """Fehlerprotokoll ein/aus. Ist rechts der KI-Assistent offen, wird umgeschaltet."""
        if self._debug_log_visible():
            self._close_debug_log()
        else:
            self._open_debug_log()

    # ── Kontrollpunkte ─────────────────────────────────────────────────────
    def _insert_checkpoint(self):
        tab = self._current_tab()
        if not tab:
            return
        from .checkpoints import insert
        sel = tab.editor.selected_text()
        name = sel if sel and "\n" not in sel else ""
        new_text, line_no = insert(tab.editor.get_text(), tab.editor.cursor_line(), name)
        tab.editor.replace_text_undoable(new_text)
        tab.editor.goto_line(line_no)
        self._update_tab_title(tab)
        self.statusBar().showMessage(
            "📍 Kontrollpunkt eingefügt – die Nummern K1, K2 … folgen der Reihenfolge im Programm.",
            5000)

    def _remove_checkpoints(self):
        tab = self._current_tab()
        if not tab:
            return
        from .checkpoints import remove_all
        new_text, n = remove_all(tab.editor.get_text())
        if n:
            tab.editor.replace_text_undoable(new_text)
            self._update_tab_title(tab)
        self.statusBar().showMessage(
            f"{n} Kontrollpunkt(e) entfernt." if n else "Keine Kontrollpunkte im Programm.", 4000)

    # ── Stände ─────────────────────────────────────────────────────────────
    def _snapshot_tab(self):
        """Aktueller Tab mit gespeicherter Datei (fragt sonst nach „Speichern als")."""
        tab = self._current_tab()
        if tab and not tab.filepath:
            self._save_file_as()
        return tab if (tab and tab.filepath) else None

    def _pin_snapshot(self):
        tab = self._snapshot_tab()
        if not tab:
            return
        from PyQt6.QtWidgets import QInputDialog
        notiz, ok = QInputDialog.getText(
            self, "📌  Stand merken",
            "Kurze Notiz zu diesem Stand (z. B. „läuft, Temperatur plausibel“):")
        if not ok:
            return
        try:
            self._snapshot_store().add(tab.filepath, tab.editor.get_text(),
                                       gemerkt=True, notiz=notiz.strip())
        except OSError as exc:
            QMessageBox.warning(self, "Stand merken", f"Konnte den Stand nicht speichern:\n{exc}")
            return
        self.statusBar().showMessage("📌 Stand gemerkt – „Zurück“ kehrt zu ihm zurück.", 4000)

    def _restore_last_good(self):
        tab = self._snapshot_tab()
        if not tab:
            return
        from .snapshots import change_summary, text_hash
        store = self._snapshot_store()
        current = tab.editor.get_text()
        newest = store.last_good(tab.filepath)
        if newest is None:
            QMessageBox.information(
                self, "Zurück",
                "Es gibt noch keinen funktionierenden Stand.\n\n"
                "Ein Stand gilt als funktionierend, wenn das Programm ohne Fehler "
                "beendet wurde (✓) oder du ihn mit „📌 Stand merken“ gesichert hast.")
            return
        if newest.hash == text_hash(current):
            QMessageBox.information(self, "Zurück",
                                    "Dein Code entspricht schon dem letzten funktionierenden Stand.")
            return
        old = store.read(tab.filepath, newest.id)
        if old is None:
            return
        n = len(change_summary(old, current))
        reply = QMessageBox.question(
            self, "⏪  Zurück zum letzten funktionierenden Stand",
            f"Zurück zum Stand  {newest.label()} ?\n\n"
            f"Dabei werden {n} geänderte Stelle(n) rückgängig gemacht.\n"
            "Mit Strg+Z holst du den jetzigen Code wieder zurück.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        tab.editor.replace_text_undoable(old)
        self._update_tab_title(tab)
        self._console.append_info(f"\n⏪  Zurück zum Stand {newest.label()}\n")

    def _show_snapshots(self):
        tab = self._snapshot_tab()
        if not tab:
            return
        from .snapshots import show_snapshot_dialog
        text = show_snapshot_dialog(self, self._snapshot_store(), tab.filepath, tab.editor.get_text())
        if text is not None:
            tab.editor.replace_text_undoable(text)
            self._update_tab_title(tab)
            self._console.append_info("\n⏪  Gesicherter Stand wiederhergestellt (Strg+Z macht es rückgängig).\n")

    # ── I2C-Scan, Landkarte ────────────────────────────────────────────────
    def _open_i2c_scan(self):
        if self._mode != "micropython":
            QMessageBox.information(
                self, "I2C-Scan",
                "Der I2C-Scan braucht einen Controller.\n"
                "Wechsle oben in der Werkzeugleiste auf den Modus MicroPython.")
            return
        if self._process and self._process.isRunning():
            QMessageBox.information(self, "I2C-Scan", "Bitte zuerst das laufende Programm stoppen.")
            return
        port = self._get_serial_port()
        if not port:
            return
        from .i2c_scan import I2CScanDialog
        tab = self._current_tab()
        dlg = I2CScanDialog(self, port, tab.editor.get_text() if tab else "",
                            self._acquire_port, self._release_port)
        dlg.insert_script.connect(self._insert_scan_script)
        dlg.result_text.connect(self._console.append_info)
        dlg.fact_text.connect(self._on_scan_fact)
        dlg.exec()

    def _on_scan_fact(self, text: str):
        """Scan-Ergebnis als Fakt bei „Eingrenzen“ der offenen Runde eintragen."""
        self._open_debug_log()
        self._debug_log_panel.add_eingrenzen_fact(text)
        self.statusBar().showMessage("📝 Scan-Ergebnis bei „Eingrenzen“ eingetragen.", 4000)

    def _insert_scan_script(self, code: str):
        tab = self._new_tab()
        tab.editor.set_text(code)
        self._update_tab_title(tab)

    def _show_debug_map(self):
        from .debug_map_dialog import DebugMapDialog
        dlg = getattr(self, "_debug_map_dlg", None)
        if dlg is None:
            dlg = DebugMapDialog(self, self._debug_level)
            self._debug_map_dlg = dlg
        dlg.set_level(self._debug_level)    # Blatt passend zu Stufe und aktuellem Modus
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _refresh_device_files_after_run(self):
        port = self._get_serial_port(silent=True)
        if port and hasattr(self, "_device_panel") and self._mode == "micropython":
            self._device_panel.refresh(port)

    # ──────────────────────────────────────────────────────────────────────
    # MicroPython-Aktionen
    # ──────────────────────────────────────────────────────────────────────
    def _upload_to_device(self):
        tab = self._current_tab()
        if not tab:
            return
        if not tab.filepath:
            # Neues, nie gespeichertes Programm: direkt auf den Controller,
            # ohne Umweg über „Speichern als“ auf dem Rechner.
            self._upload_unsaved_tab(tab)
            return
        self._do_save(tab, tab.filepath, silent=True)
        self._upload_local_file_to_device(tab.filepath)

    def _upload_unsaved_tab(self, tab: EditorTab):
        """Lädt ein noch nie gespeichertes Programm direkt auf den Controller.

        Danach ist der Tab eine Controller-Datei (wie beim Öffnen aus der
        Controller-Ansicht): Strg+S speichert direkt dorthin. Eine Kopie auf dem
        Rechner ist optional (Datei → Speichern als …).
        """
        port = self._get_serial_port()
        if not port:
            return
        self._console.append_info("↑  Ermittle Zielordner auf dem Controller …\n")
        worker = DeviceListWorker(port)
        worker.result.connect(lambda files: self._continue_unsaved_upload(tab, port, files))
        worker.error.connect(lambda _msg: self._continue_unsaved_upload(tab, port, []))
        self._track_aux_worker(worker)
        worker.start()

    def _continue_unsaved_upload(self, tab: EditorTab, port: str, files: list):
        if tab not in self._tabs:
            return
        folder = self._choose_device_folder([n for n, _s, is_dir in files if is_dir])
        if folder is None:
            return
        name, ok = self._ask_text_input(
            "Name auf dem Controller",
            "Unter welchem Namen soll das Programm auf dem Controller liegen?\n\n"
            "Tipp: „main.py“ startet automatisch, sobald der Controller Strom bekommt.\n"
            "Auf diesem Rechner muss nichts gespeichert werden – eine Kopie\n"
            "geht jederzeit über „Datei → Speichern als …“.",
            "programm.py",
        )
        name = name.strip().replace("\\", "/").split("/")[-1]
        if not ok or not name:
            return
        if "." not in name:
            name += ".py"
        remote = f"{folder}/{name}" if folder else name
        root_files = {n for n, _s, is_dir in files if not is_dir}
        if not folder and name in root_files and QMessageBox.question(
            self, "Überschreiben?",
            f'Auf dem Controller gibt es schon „{name}“. Ersetzen?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return

        # Lokale Arbeitskopie im selben Zwischenordner wie geöffnete Controller-Dateien.
        from .file_panel import _download_dir
        local = os.path.join(_download_dir(), *remote.split("/"))
        os.makedirs(os.path.dirname(local), exist_ok=True)
        tab.filepath = local
        tab.editor.set_filepath(local)
        self._mark_device_tab(tab, port, remote)
        self._do_save(tab, local, silent=True)

        if folder:
            # Zielordner anlegen (EEXIST egal), dann wie Strg+S übertragen.
            mkdir_proc = ProcessRunner(
                [*tool_command("mpremote"), "connect", port, "mkdir", f":{folder}"])
            mkdir_proc.finished_run.connect(lambda *_: self._save_tab_to_device(tab))
            self._track_aux_worker(mkdir_proc)
            mkdir_proc.start()
        else:
            self._save_tab_to_device(tab)

    def _upload_local_file_to_device(self, local_path: str):
        if not local_path or not os.path.isfile(local_path):
            QMessageBox.warning(
                self, "Datei nicht gefunden",
                "Die ausgewählte Datei konnte nicht gefunden werden."
            )
            return

        port = self._get_serial_port()
        if not port:
            return

        # Ordnerliste des Controllers im Hintergrund holen, dann Auswahl + Upload
        # fortsetzen – so friert die Oberfläche während des Raw-REPL-Zugriffs nicht
        # ein. Nutzt denselben Listing-Worker wie die Controller-Dateiansicht.
        self._console.append_info("↑  Ermittle Zielordner auf dem Controller …\n")
        worker = DeviceListWorker(port)
        worker.result.connect(
            lambda files: self._continue_upload(
                local_path, port, [name for name, _size, is_dir in files if is_dir]
            )
        )
        # Listing fehlgeschlagen → best effort mit leerer Ordnerliste fortfahren
        worker.error.connect(lambda _msg: self._continue_upload(local_path, port, []))
        self._track_aux_worker(worker)
        worker.start()

    def _upload_many_dialog(self):
        """Menü: mehrere Dateien oder einen Ordner wählen und hochladen."""
        box = QMessageBox(self)
        box.setWindowTitle("Hochladen")
        box.setText("Was soll auf den Controller?")
        b_files = box.addButton("Dateien …", QMessageBox.ButtonRole.AcceptRole)
        b_dir = box.addButton("Ordner …", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        start = str(Path.home())
        if box.clickedButton() is b_files:
            paths, _ = QFileDialog.getOpenFileNames(
                self, "Dateien für den Controller wählen", start, "Alle Dateien (*)")
        elif box.clickedButton() is b_dir:
            d = QFileDialog.getExistingDirectory(self, "Ordner für den Controller wählen", start)
            paths = [d] if d else []
        else:
            return
        if paths:
            self._upload_paths_to_device(paths, None)

    def _upload_paths_to_device(self, paths: list, folder: str | None = None):
        """Lädt Dateien und/oder ganze Ordner hoch (beliebige Dateitypen).

        ``folder``: Zielordner auf dem Controller; None = nachfragen.
        """
        paths = [p for p in paths if p and os.path.exists(p)]
        if not paths:
            return
        port = self._get_serial_port()
        if not port:
            return
        if folder is None:
            # Ordnerliste im Hintergrund holen, dann Zielordner wählen
            self._console.append_info("↑  Ermittle Zielordner auf dem Controller …\n")
            worker = DeviceListWorker(port)
            worker.result.connect(lambda files: self._start_multi_upload(
                paths, port, [n for n, _s, is_dir in files if is_dir]))
            worker.error.connect(lambda _m: self._start_multi_upload(paths, port, []))
            self._track_aux_worker(worker)
            worker.start()
            return
        self._run_multi_upload(paths, port, folder)

    def _start_multi_upload(self, paths: list, port: str, dirs: list[str]):
        folder = self._choose_device_folder(dirs)
        if folder is None:
            return
        self._run_multi_upload(paths, port, folder)

    def _run_multi_upload(self, paths: list, port: str, folder: str):
        from .device_upload import plan_upload, UploadWorker
        dirs, files = plan_upload(paths, folder)
        if not files:
            QMessageBox.information(self, "Hochladen", "Es gibt nichts zu übertragen.")
            return
        if len(files) > 150 and QMessageBox.question(
            self, "Viele Dateien",
            f"Das sind {len(files)} Dateien – das kann einige Minuten dauern. Fortfahren?",
        ) != QMessageBox.StandardButton.Yes:
            return
        if not self._acquire_port():
            return
        ziel = f"{folder}/" if folder else "Hauptebene"
        self._console.append_info(f"↑  Lade {len(files)} Datei(en) nach {ziel} auf {port} hoch ...\n")
        worker = UploadWorker(port, dirs, files)
        worker.log.connect(self._console.append_info)

        def _done(ok: bool, msg: str):
            self._release_port()
            if ok:
                self._console.append_success(f"✓  {msg}\n")
                self._device_panel.show_folder(port, folder)
            else:
                self._console.append_error(f"✗  Upload fehlgeschlagen: {msg}\n")

        worker.done.connect(_done)
        self._track_aux_worker(worker)
        worker.start()

    def _continue_upload(self, local_path: str, port: str, dirs: list[str]):
        """Zweiter Teil von :meth:`_upload_to_device` – läuft nach dem Geräte-Listing."""
        folder = self._choose_device_folder(dirs)
        if folder is None:   # abgebrochen
            return

        remote_name = os.path.basename(local_path)
        remote_path = f"{folder}/{remote_name}" if folder else remote_name
        ziel = f"{folder}/" if folder else "Hauptebene"
        self._console.append_info(f"↑  Lade {remote_name} nach {ziel} auf {port} hoch ...\n")

        def _start_copy(*_args):
            cmd = [*tool_command("mpremote"), "connect", port,
                   "cp", local_path, f":{remote_path}"]
            self._retire_process()
            self._process = ProcessRunner(cmd)
            self._process.output.connect(self._on_process_output)
            self._process.finished_run.connect(
                lambda code: self._console.append_success("✓  Upload abgeschlossen.\n")
                if code == 0 else self._console.append_error("✗  Upload fehlgeschlagen.\n")
            )
            # Nach erfolgreichem Upload die Controller-Dateiansicht im Zielordner zeigen
            self._process.finished_run.connect(
                lambda code: self._device_panel.show_folder(port, folder) if code == 0 else None
            )
            self._process.start()

        if folder:
            # Zielordner im Hintergrund anlegen (EEXIST-Fehler ist egal – der
            # anschließende cp meldet echte Probleme), dann kopieren. Läuft als
            # Worker, damit die Oberfläche nicht auf die Raw-REPL warten muss.
            mkdir_proc = ProcessRunner(
                [*tool_command("mpremote"), "connect", port, "mkdir", f":{folder}"]
            )
            mkdir_proc.finished_run.connect(_start_copy)
            self._track_aux_worker(mkdir_proc)
            mkdir_proc.start()
        else:
            _start_copy()

    def _choose_device_folder(self, dirs: list[str]) -> str | None:
        """Lässt den Zielordner für den Upload wählen.

        ``dirs`` ist die zuvor (im Hintergrund) gelesene Ordnerliste des Controllers.
        Rückgabe: "" für die Hauptebene, ein Ordnername, oder None bei Abbruch.
        """
        ROOT = "/ (Hauptebene)"
        NEW = "➕ Neuer Ordner …"
        items = [ROOT] + [f"📁 {d}" for d in sorted(dirs)] + [NEW]
        choice, ok = self._ask_item_input(
            "Zielordner wählen",
            "In welchen Ordner auf dem Controller hochladen?",
            items, 0, editable=False,
        )
        if not ok:
            return None
        if choice == ROOT:
            return ""
        if choice == NEW:
            name, ok2 = self._ask_text_input("Neuer Ordner", "Name des neuen Ordners:")
            name = name.strip().strip("/")
            return name if (ok2 and name) else None
        return choice[len("📁 "):]   # Emoji-Präfix entfernen

    def _track_aux_worker(self, worker: QThread):
        """Hält eine Referenz auf einen kurzlebigen Hilfs-Thread, bis er fertig ist."""
        retain_thread(self._aux_workers, worker)

    def _flash_firmware(self):
        from .micropython_dialogs import FlashDialog
        dlg = FlashDialog(self._board, self, port=self._get_serial_port(silent=True, usb_only=True))
        dlg.exec()
        if dlg.flashed:
            # Frisch geflasht (Flash komplett gelöscht): alte Liste verwerfen, neu einlesen
            port = self._get_serial_port(silent=True)
            if port and self._mode == "micropython":
                self._device_panel.refresh(port, fresh=True)

    def _ipad_firmware_dir(self):
        """Findet den 'firmware'-Ordner (Dev-Modus wie im PyInstaller-Bundle)."""
        candidates = []
        if getattr(sys, "frozen", False):
            if hasattr(sys, "_MEIPASS"):
                candidates.append(Path(sys._MEIPASS) / "firmware")
            candidates.append(Path(sys.executable).resolve().parent / "firmware")
        candidates.append(Path(__file__).resolve().parent.parent / "firmware")
        for c in candidates:
            if (c / "main.py").is_file() and (c / "www").is_dir():
                return c
        return None

    def _deploy_ipad_firmware(self):
        """Spielt die Standalone-Oberfläche zum Programmieren in MicroPython (firmware/) aufs Board.

        Setzt ein bereits geflashtes MicroPython voraus; kopiert boot.py,
        main.py und www/ per mpremote und startet den Controller neu.
        """
        port = self._get_serial_port(usb_only=True)
        if not port:
            return
        fw_dir = self._ipad_firmware_dir()
        if fw_dir is None:
            QMessageBox.warning(
                self, "Dateien nicht gefunden",
                "Die iPad-Dateien (Ordner 'firmware') konnten nicht "
                "gefunden werden."
            )
            return
        # Board-Name/Nummer für die WLAN-SSID (eindeutig im Klassensatz) und WLAN-Passwort.
        from . import ap_password
        from .micropython_dialogs import IpadDeployOptionsDialog, IpadDeployWorker
        opts = IpadDeployOptionsDialog(ap_password.read_default(fw_dir), self)
        if opts.exec() != QDialog.DialogCode.Accepted:
            return
        board_name = opts.board_name()
        wifi_password = opts.password()
        txpower = opts.txpower()
        radio_mode = opts.radio_mode()

        box = QMessageBox(self)
        box.setWindowTitle("iPad-Programmierung aufspielen")
        box.setIcon(QMessageBox.Icon.Question)
        ssid_hint = ("„NIT-ESP32-%s“ (Pico: „NIT-PICO-%s“)" % (board_name, board_name)) if board_name else "automatisch (Chip-Kennung)"
        box.setText(
            "Auf dem angeschlossenen Controller werden boot.py, main.py und der "
            "Ordner www/ mit dem MicroPython-Editor angelegt bzw. überschrieben."
        )
        pw_hint = "eigenes Passwort" if wifi_password else "Standardpasswort (siehe firmware/README.md)"
        from . import ipad_wlan
        ch = ipad_wlan.channel_for_name(IpadDeployWorker._sanitize_name(board_name))
        ch_hint = str(ch) if ch else "automatisch (Chip-Kennung)"
        radio_hint = dict((m, label) for label, m in ipad_wlan.RADIO_MODE_OPTIONS)[radio_mode]
        box.setInformativeText(
            "Board-Name (WLAN/Bluetooth): %s\nPasswort: %s\nFunkkanal (WLAN): %s\n"
            "Verbindung: %s\n\n"
            "Voraussetzung: Auf dem Board läuft bereits MicroPython – sonst zuerst "
            "„Firmware flashen …“ ausführen.\n\nFortfahren?"
            % (ssid_hint, pw_hint, ch_hint, radio_hint)
        )
        cb = QCheckBox("Auch die Sensor-Bibliotheken (nitbw_) installieren – "
                       "zum Importieren in eigenen Programmen")
        cb.setChecked(True)
        box.setCheckBox(cb)
        box.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        install_libs = cb.isChecked()
        if not self._acquire_port():
            return
        self._console.append_info("📲  Spiele die iPad-Oberfläche (MicroPython) auf den Controller …\n")
        worker = IpadDeployWorker(port, fw_dir, install_libs=install_libs,
                                  board_name=board_name,
                                  wifi_password=wifi_password,
                                  txpower=txpower,
                                  radio_mode=radio_mode,
                                  lib_dir=Path(__file__).resolve().parent / "assets" / "nit_lib")
        worker.log.connect(self._console.append_info)
        worker.done.connect(self._on_ipad_deploy_done)
        self._track_aux_worker(worker)
        worker.start()

    def _on_ipad_deploy_done(self, ok: bool, msg: str):
        self._release_port()
        if ok:
            self._console.append_success(f"✓  {msg}\n")
        else:
            self._console.append_error(f"✗  {msg}\n")

    def _query_firmware_version(self):
        port = self._get_serial_port()
        if not port:
            return
        if not self._acquire_port():
            return
        self._console.append_info(f"ℹ️  Lese Firmware-Version von {port} ...\n")
        code = (
            "import sys; "
            "v = sys.implementation; "
            "print('MicroPython', sys.version, 'auf', sys.platform); "
            "print('Implementation:', v.name, v.version)"
        )
        cmd = [*tool_command("mpremote"), "connect", port, "exec", code]
        proc = ProcessRunner(cmd)
        proc.output.connect(
            lambda text, kind: (
                self._console.append_success(text)
                if kind == "stdout"
                else self._console.append_error(text)
            )
        )
        proc.finished_run.connect(
            lambda rc: self._console.append_error(
                "✗  Konnte keine Verbindung herstellen.\n"
                "Bitte Controller anschließen und erneut versuchen.\n"
            ) if rc != 0 else None
        )
        proc.finished_run.connect(lambda _rc: self._release_port())
        self._retire_process()
        proc.start()
        self._process = proc

    def _reset_controller(self):
        port = self._get_serial_port()
        if not port:
            return
        if not self._acquire_port():
            return
        self._console.append_info(f"🔄  Starte Controller auf {port} neu ...\n")
        cmd = [
            *tool_command("mpremote"),
            "connect", port, "reset",
        ]
        proc = ProcessRunner(cmd)
        proc.finished_run.connect(
            lambda rc: self._console.append_success("✓  Controller neu gestartet.\n")
        )
        proc.finished_run.connect(lambda _rc: self._release_port())
        self._retire_process()
        proc.start()
        self._process = proc

    def _open_library_manager(self):
        from .micropython_dialogs import LibraryManagerDialog
        port = self._get_serial_port(silent=True)
        dlg = LibraryManagerDialog(port or "", self)
        dlg.exec()
        # Eventuell neu installierte Bibliotheken in der Dateiansicht zeigen
        if port and self._mode == "micropython":
            self._device_panel.refresh(port)

    def _open_pip_manager(self):
        from .micropython_dialogs import PipManagerDialog
        dlg = PipManagerDialog(self, python_exec=self._get_python_executable())
        dlg.exec()

    def _open_kubix_aufgaben(self):
        """Aufgabe der Lernbibliothek kubix wählen → Vorlage (.py) + Arbeitsblatt (.md) ins Projekt."""
        from . import kubix_aufgaben as ka
        from . import crash_log
        python = self._get_python_executable()
        crash_log.note(f"kubix: Liste laden mit {python}")
        # Kein setCursor(WaitCursor): bricht auf macOS 27 in Chromium (WebEngine) ab.
        self.statusBar().showMessage("kubix: Aufgaben werden geladen …")
        try:
            ok, daten = ka.im_hintergrund(ka.lade_liste, python)
        finally:
            self.statusBar().clearMessage()
        crash_log.note(f"kubix: Liste fertig (ok={ok})")
        if not ok and daten == ka.FEHLT:
            antwort = QMessageBox.question(
                self, "kubix installieren?",
                "Die Lernbibliothek „kubix“ ist in diesem Python noch nicht installiert.\n\n"
                "Jetzt von GitHub installieren? (Internetverbindung nötig)",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if antwort == QMessageBox.StandardButton.Yes:
                self._kubix_installieren(python)
            return
        if not ok:
            QMessageBox.warning(self, "kubix", str(daten))
            return
        ordner = os.path.join(self._cfg.sketchbook, ka.ORDNERNAME)
        dlg = ka.KubixAufgabenDialog(daten, self, ordner=ordner)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        datei = dlg.gewaehlte_datei()
        if datei is None and dlg.gewaehlt() is None:
            return
        crash_log.note(f"kubix: Export nach {ordner}" + (f" (Datei {datei})" if datei else ""))
        self.statusBar().showMessage("kubix: Aufgabe wird angelegt …")
        try:
            if datei:
                # Eigene Aufgabendatei: wird mit in den Aufgabenordner kopiert,
                # damit aufgabe("….kubix.json") sie neben der Vorlage findet.
                ok, res = ka.im_hintergrund(ka.exportiere_datei, python, datei, ordner)
            else:
                ok, res = ka.im_hintergrund(ka.exportiere, python, dlg.gewaehlt(), ordner)
        finally:
            self.statusBar().clearMessage()
        crash_log.note(f"kubix: Export fertig (ok={ok})")
        if not ok and res == ka.ZU_ALT:
            antwort = QMessageBox.question(
                self, "kubix aktualisieren?",
                "Diese kubix-Version kennt noch keine Aufgabendateien.\n\n"
                "Jetzt von GitHub aktualisieren? (Internetverbindung nötig)",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if antwort == QMessageBox.StandardButton.Yes:
                self._kubix_installieren(python, upgrade=True)
            return
        if not ok:
            QMessageBox.warning(self, "kubix", str(res))
            return
        self._open_file_path(res["py"])
        crash_log.note("kubix: Vorlage geöffnet, Arbeitsblatt folgt")
        # Vorschau erst nach dem Schließen des Dialogs und dem Aufbau des Tabs zeigen:
        # eine WebEngine-Ansicht mitten im Umbau anzuzeigen, bricht auf macOS (Chromium) ab.
        QTimer.singleShot(400, lambda md=res["md"]: self._kubix_arbeitsblatt_zeigen(md))

    def _kubix_installieren(self, python: str, upgrade: bool = False):
        """kubix von GitHub installieren (bzw. mit ``upgrade`` auf den neuesten Stand bringen)."""
        from . import kubix_aufgaben as ka
        from .micropython_dialogs import PipManagerDialog
        dlg = PipManagerDialog(self, python_exec=python)
        dlg.show()
        dlg._run_pip([ka.PIP_QUELLE], "install", upgrade=upgrade)
        dlg.exec()

    def _open_kubix_builder(self):
        """Aufgaben-Builder: Welt bauen, Ziel festlegen, als .kubix.json speichern."""
        from . import kubix_aufgaben as ka
        from .kubix_builder import KubixBuilderDialog
        alt = getattr(self, "_kubix_builder", None)
        if alt is not None and alt.isVisible():
            alt.raise_()
            alt.activateWindow()
            return
        python = self._get_python_executable()
        dlg = KubixBuilderDialog(
            python, os.path.join(self._cfg.sketchbook, ka.ORDNERNAME),
            installiere=lambda upgrade=True: self._kubix_installieren(python, upgrade), parent=self)
        dlg.exportiert.connect(self._kubix_builder_exportiert)
        self._kubix_builder = dlg
        dlg.show()

    def _kubix_builder_exportiert(self, py: str, md: str):
        self._open_file_path(py)
        # wie bei den kubix-Aufgaben: Vorschau erst nach dem Aufbau des Tabs (WebEngine/macOS)
        QTimer.singleShot(400, lambda md=md: self._kubix_arbeitsblatt_zeigen(md))

    def _kubix_arbeitsblatt_zeigen(self, md: str):
        from . import crash_log
        crash_log.note("kubix: Arbeitsblatt-Vorschau öffnen")
        self._open_worksheet_preview(md)
        crash_log.note("kubix: Arbeitsblatt-Vorschau offen")

    def _ask_text_input(self, title: str, label: str, default_text: str = "") -> tuple[str, bool]:
        dlg = QInputDialog(self)
        dlg.setInputMode(QInputDialog.InputMode.TextInput)
        dlg.setWindowTitle(title)
        dlg.setLabelText(label)
        dlg.setTextValue(default_text)
        ok = dlg.exec() == QDialog.DialogCode.Accepted
        return dlg.textValue(), ok

    def _ask_item_input(
        self,
        title: str,
        label: str,
        items: list[str],
        current_index: int = 0,
        editable: bool = False,
    ) -> tuple[str, bool]:
        if not items:
            return "", False
        dlg = QInputDialog(self)
        dlg.setInputMode(QInputDialog.InputMode.TextInput)
        dlg.setWindowTitle(title)
        dlg.setLabelText(label)
        dlg.setComboBoxItems(items)
        dlg.setComboBoxEditable(editable)
        if 0 <= current_index < len(items):
            dlg.setTextValue(items[current_index])
        ok = dlg.exec() == QDialog.DialogCode.Accepted
        return dlg.textValue(), ok

    # ──────────────────────────────────────────────────────────────────────
    # Fehlernavigation
    # ──────────────────────────────────────────────────────────────────────
    def _resolve_traceback_file(self, filepath: str) -> str | None:
        """Ordnet Traceback-Dateiangaben einer realen Editor-Datei zu.

        MicroPython meldet Laufzeitfehler oft als ``File "<stdin>", line N``.
        In diesem Fall wird die zuletzt gestartete Datei verwendet.
        """
        raw = (filepath or "").strip()
        if not raw:
            return None

        pseudo_names = {
            "<stdin>",
            "<std>",
            "<string>",
            "<module>",
        }
        if raw in pseudo_names:
            if self._last_run_file:
                return self._last_run_file
            tab = self._current_tab()
            return tab.filepath if (tab and tab.filepath) else None

        if os.path.isabs(raw):
            return raw

        candidates: list[str] = []
        if self._last_run_file:
            candidates.append(os.path.join(os.path.dirname(self._last_run_file), raw))
        tab = self._current_tab()
        if tab and tab.filepath:
            candidates.append(os.path.join(os.path.dirname(tab.filepath), raw))

        for candidate in candidates:
            if os.path.isfile(candidate):
                return os.path.abspath(candidate)

        return raw

    def _jump_to_error(self, filepath: str, lineno: int):
        resolved = self._resolve_traceback_file(filepath)
        if resolved:
            self._open_file_path(resolved)
        tab = self._current_tab()
        if tab:
            tab.editor.goto_line(lineno)
            tab.editor.mark_error_line(lineno)

    # ──────────────────────────────────────────────────────────────────────
    # Hilfsfunktionen
    # ──────────────────────────────────────────────────────────────────────
    def _get_python_executable(self) -> str:
        # In den Einstellungen gewählter Interpreter hat Vorrang – sofern er
        # existiert und nicht die App selbst ist (Fork-Bomb-Schutz im Frozen-Modus).
        chosen = (self._cfg.python_exec or "").strip()
        if chosen:
            # Wurde nur ein Name statt eines Pfads gewählt (z. B. "python3.14"),
            # über PATH auflösen – sonst würde fälschlich der System-Python
            # verwendet (z. B. ein Python ohne tkinter/pyserial).
            if not os.path.isfile(chosen):
                resolved = shutil.which(chosen)
                if resolved:
                    chosen = resolved
            if os.path.isfile(chosen):
                if getattr(sys, "frozen", False):
                    try:
                        if os.path.realpath(chosen) == os.path.realpath(sys.executable):
                            return python_executable()
                    except OSError:
                        pass
                return chosen
        # Sonst automatische Ermittlung (Frozen: System-Python; Dev: venv).
        return python_executable()

    def _refresh_ports(self):
        """Stößt einen Port-Scan im Hintergrund-Thread an (kein I/O im UI-Thread).

        Der Worker wird wiederverwendet (QThread ist nach ``finished`` erneut
        startbar) – so entsteht beim 3-Sekunden-Polling nicht alle paar
        Sekunden ein neues QThread-Objekt.
        """
        if self._port_scan_busy:
            return   # vorheriger Scan läuft noch – Ergebnis abwarten
        # Nicht scannen, solange ein Dialog offen ist oder der Port gerade für
        # einen Datei-Vorgang gebraucht wird. Unter Windows stürzte Koalino
        # sonst gelegentlich im Port-Scan ab (access violation im Absturzprotokoll,
        # z. B. während des „Speichern unter“-Dialogs beim CSV-Download).
        if self._device_cmd_busy or QApplication.activeModalWidget() is not None:
            return
        if sys.platform == "win32":
            ports = _scan_ports_qt()
            if ports is not None:
                # Qt liest die Port-Liste nativ (C++) und schnell genug für den
                # UI-Thread – kein ctypes-Zugriff auf die SetupAPI aus einem
                # Hintergrund-Thread wie bei pyserials comports().
                self._apply_port_scan(ports)
                return
        worker = getattr(self, "_port_scan_worker", None)
        if worker is None:
            worker = _PortScanWorker()
            worker.result.connect(self._apply_port_scan)
            worker.finished.connect(lambda: setattr(self, "_port_scan_busy", False))
            self._port_scan_worker = worker
        if worker.isRunning():
            return
        self._port_scan_busy = True
        worker.start()

    def _apply_port_scan(self, ports: list):
        """Übernimmt das Ergebnis eines Port-Scans in die Toolbar-Combo.

        Baut die Liste nur neu auf, wenn sich die erkannten Geräte tatsächlich
        geändert haben – das vermeidet unnötige UI-Arbeit beim Sekunden-Polling.
        """
        _note(f"Port-Scan ausgewertet: {[p[0] for p in ports]}")
        # Seriennummern merken: Wechselt sie an einem Port, steckt dort ein anderer
        # Controller, obwohl der Portname gleich geblieben ist.
        prev_ids = getattr(self, "_port_ids", {})
        self._port_ids = ids = {p[0]: (p[2] if len(p) > 2 else "") for p in ports}
        ports = [(p[0], p[1]) for p in ports] + [(p, self._ble_label(p)) for p in self._ble_ports]
        current = self._port_combo.currentData()
        existing = [self._port_combo.itemData(i) for i in range(self._port_combo.count())]
        new_devices = [d for d, _ in ports] if ports else [None]

        def _swapped(port) -> bool:
            return port in prev_ids and ids.get(port, "") != prev_ids[port]

        # Der zuletzt gewählte Controller war weg und ist wieder da (neu eingesteckt):
        # wieder auswählen, auch wenn die Auswahl inzwischen auf ein anderes Gerät fiel.
        lost = getattr(self, "_lost_port", None)
        if lost and lost in new_devices:
            self._lost_port = None
            current = lost
        if existing == new_devices:
            # Geräteliste unverändert – nur Trennungs-Status nachziehen.
            if current and current not in new_devices:
                self._status_mode.setText("MicroPython  –  ⚠ Gerät getrennt")
                self._file_panel.set_device_connected(False)
            elif current and (current == lost or _swapped(current)):
                self._select_port(current, fresh=True)
            return

        self._port_combo.blockSignals(True)
        self._port_combo.clear()
        if not ports:
            self._port_combo.addItem("— Kein Gerät —", None)
        else:
            for device, desc in ports:
                label = f"{device}  ({desc})" if desc and desc != device else device
                if ble_board.is_ble(device):
                    label = desc
                self._port_combo.addItem(label, device)
        self._port_combo.blockSignals(False)

        if current:
            idx = self._port_combo.findData(current)
            if idx >= 0:
                self._port_combo.blockSignals(True)
                self._port_combo.setCurrentIndex(idx)
                self._port_combo.blockSignals(False)
                self._file_panel.set_device_connected(True)
                if current not in existing or _swapped(current):
                    # Neu eingesteckt oder anderer Controller am selben Port:
                    # alte Dateiliste verwerfen und neu einlesen.
                    self._select_port(current, fresh=True)
            else:
                self._status_mode.setText("MicroPython  –  ⚠ Gerät getrennt")
                self._file_panel.set_device_connected(False)
                # Dateiliste des abgezogenen Controllers nicht stehen lassen.
                self._lost_port = current
                self._device_panel.refresh("")
        elif ports:
            # Erstmalige Befüllung: ersten Port auswählen und Firmware-Version lesen
            self._on_port_selected(0)
        else:
            self._file_panel.set_device_connected(False)

    def _on_port_selected(self, index: int):
        """Wird aufgerufen wenn der Nutzer ein Gerät auswählt – liest Firmware-Version."""
        port = self._port_combo.itemData(index)
        self._lost_port = None   # eigene Wahl geht vor: abgezogenes Gerät nicht zurückholen
        ble_board.release_others(port)
        if not port:
            self._status_mode.setText("MicroPython")
            self._file_panel.set_device_connected(False)
            return
        self._status_mode.setText(f"MicroPython  –  {port}")
        self._file_panel.set_device_connected(True)
        self._device_panel.refresh(port)

    def _select_port(self, port: str, fresh: bool = False):
        """Wählt ``port`` in der Toolbar und liest die Dateiliste neu ein.

        ``fresh``: Controller neu eingesteckt oder getauscht – die Liste des
        vorigen sofort verwerfen.
        """
        idx = self._port_combo.findData(port)
        if idx >= 0 and idx != self._port_combo.currentIndex():
            self._port_combo.blockSignals(True)
            self._port_combo.setCurrentIndex(idx)
            self._port_combo.blockSignals(False)
        ble_board.release_others(port)
        self._status_mode.setText(f"MicroPython  –  {port}")
        self._file_panel.set_device_connected(True)
        if self._mode == "micropython":
            self._device_panel.refresh(port, fresh=fresh)

    @staticmethod
    def _ble_label(port: str) -> str:
        return f"{port.removeprefix(ble_board.PREFIX)}  (Bluetooth)"

    def _connect_bluetooth(self):
        """Bluetooth-Board suchen, anmelden und als Gerät auswählen."""
        if self._device_program_running():
            QMessageBox.information(self, "Bluetooth", "Bitte zuerst das laufende Programm stoppen.")
            return
        from .ble_dialog import BleConnectDialog
        dlg = BleConnectDialog(self._ipad_firmware_dir(), self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        if dlg.port not in self._ble_ports:
            self._ble_ports.append(dlg.port)
        if self._port_combo.findData(dlg.port) < 0:
            if self._port_combo.currentData() is None:
                self._port_combo.clear()   # Platzhalter „Kein Gerät“
            self._port_combo.addItem(self._ble_label(dlg.port), dlg.port)
        index = self._port_combo.findData(dlg.port)
        self._port_combo.setCurrentIndex(index)
        self._on_port_selected(index)

    def _get_serial_port(self, silent: bool = False, usb_only: bool = False) -> str | None:
        """Gibt den aktuell in der Toolbar gewählten Port zurück.

        ``usb_only``: für Vorgänge, die über Bluetooth nicht gehen (Firmware aufspielen).
        """
        port = self._port_combo.currentData() if hasattr(self, "_port_combo") else None
        if usb_only and ble_board.is_ble(port):
            if not silent:
                QMessageBox.information(
                    self, "USB-Kabel nötig",
                    "Das geht nicht über Bluetooth. Bitte den Controller per USB anschließen "
                    "und in der Toolbar auswählen.")
            return None
        if not port and not silent:
            QMessageBox.warning(
                self, "Kein Gerät",
                "Kein serielles Gerät ausgewählt.\n"
                "Bitte Controller anschließen und in der Toolbar auswählen."
            )
        return port

    def _show_crash_log(self):
        from . import crash_log
        crash_log.show_dialog(self)

    def _report_bug(self):
        """Öffnet den Fehlerbericht-Dialog (Code + letzte Konsolenausgabe werden angehängt)."""
        from .bug_report import BugReportDialog
        code = ""
        tab = self._current_tab()
        if tab is not None:
            try:
                code = tab.editor.get_text()
            except Exception:
                code = ""
        console = ""
        try:
            console = self._console.output_console.toPlainText()
        except Exception:
            console = ""
        # Nur die letzten ~4000 Zeichen – der letzte Fehler steht meist am Ende.
        if len(console) > 4000:
            console = "… (gekürzt) …\n" + console[-4000:]
        # Die letzten Einträge des Absturzprotokolls gehören zum Bericht (sichtbar in der Vorschau,
        # nur mit gesetztem Haken „Code und Konsole anhängen“).
        from . import crash_log
        crash = crash_log.read_tail(3000).strip()
        if crash:
            console += "\n\n--- Absturzprotokoll (Ende) ---\n" + crash
        dlg = BugReportDialog(code=code, console=console, parent=self)
        dlg.exec()

    def _show_ais_prompt(self):
        """Zeigt die Vorlage, um den NiT_Coder als Dialogpartner auf ais.chat anzulegen."""
        from .ais_prompt_dialog import AisChatPromptDialog
        AisChatPromptDialog(parent=self, level=self._cfg.debug_level).exec()

    def _show_quickstart(self):
        """Kurzanleitung (mitgelieferte .md) in einem eigenen Fenster anzeigen."""
        dlg = getattr(self, "_help_dialog", None)
        if dlg is None:
            guide = guide_path()
            if guide is None:
                QMessageBox.warning(self, "Kurzanleitung", "Die Kurzanleitung wurde nicht gefunden.")
                return
            dlg = HelpDialog(guide, self)
            dlg.panel.insert_into_editor_requested.connect(self._on_worksheet_insert_code)
            self._help_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _show_kubix_reference(self):
        """kubix-Kurzreferenz (mitgelieferte .md): die wichtigsten Befehle auf einen Blick."""
        dlg = getattr(self, "_kubix_ref_dialog", None)
        if dlg is None:
            ref = kubix_ref_path()
            if ref is None:
                QMessageBox.warning(self, "kubix-Kurzreferenz", "Die kubix-Kurzreferenz wurde nicht gefunden.")
                return
            dlg = HelpDialog(ref, self, title="kubix-Kurzreferenz")
            dlg.panel.insert_into_editor_requested.connect(self._on_worksheet_insert_code)
            self._kubix_ref_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _show_about(self):
        box = QMessageBox(self)
        box.setIconPixmap(find_logo().pixmap(96, 96))
        box.setWindowTitle(f"Über {APP_NAME}")
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(
            f"<h2>{APP_NAME} {APP_VERSION}</h2>"
            f"<p>Ein Python- und MicroPython-Editor für den Schulunterricht.</p>"
            f"<p>Unterstützte Controller:<br>"
            + "<br>".join(b["label"] for b in SUPPORTED_BOARDS.values())
            + "</p>"
            '<p>Dieses Werkzeug wurde für '
            '<a href="https://mint-checker.de">mint-checker.de</a> entwickelt '
            'und steht unter der '
            '<a href="https://opensource.org/license/mit">MIT-Lizenz</a> '
            '(Lizenztext im <a href="https://github.com/juchemGDG">Repository</a>). '
            'Bei der Entwicklung wurden KI-Werkzeuge unterstützend eingesetzt; '
            'der Code wurde von uns geprüft und angepasst. '
            'Die auf diesen Seiten eingebundenen Unterrichtsmaterialien stehen, '
            'soweit nicht anders gekennzeichnet, unter '
            '<a href="https://creativecommons.org/licenses/by-nc-sa/4.0/deed.de">'
            'CC BY-NC-SA 4.0</a>. '
            '<a href="https://py.nitbw.de/lizenz">Lizenzhinweis &amp; Namensnennung</a>'
            "</p>"
            '<p>Datenschutz: Koalino sendet keine Nutzungsdaten. Welche Verbindungen '
            'eingebettete Web-Seiten aufbauen und was lokal gespeichert wird, steht in '
            '<a href="https://github.com/juchemGDG/Koalino/blob/main/docs/datenschutz.md">'
            'docs/datenschutz.md</a>.</p>')
        box.exec()

    # ── Hilfe → Auf die neueste Version aktualisieren ─────────────────────────
    def _check_for_update(self):
        if getattr(self, "_update_busy", False):
            return
        self._update_busy = True
        self.statusBar().showMessage("Suche nach einer neuen Version …")
        from .update_workers import UpdateCheckWorker
        worker = UpdateCheckWorker(self)
        worker.done.connect(self._on_update_checked)
        retain_thread(self._aux_workers, worker)
        worker.start()

    def _on_update_checked(self, info, error: str):
        from . import updater
        from PyQt6.QtGui import QDesktopServices
        from PyQt6.QtCore import QUrl
        self.statusBar().clearMessage()
        self._update_busy = False
        title = "Aktualisieren"
        if info is None:
            QMessageBox.warning(
                self, title,
                "Die neueste Version konnte nicht abgefragt werden.\n"
                "Bitte die Internetverbindung prüfen.\n\n"
                f"Details: {error}")
            return
        if not updater.is_newer(info.version):
            QMessageBox.information(
                self, title,
                f"{APP_NAME} {APP_VERSION} ist die neueste Version.")
            return

        kind = updater.install_kind()
        asset = updater.asset_for(kind)
        notes = info.notes.strip()
        if len(notes) > 1500:
            notes = notes[:1500].rstrip() + " …"
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(f"<b>{APP_NAME} {info.version}</b> ist verfügbar "
                    f"(installiert: {APP_VERSION}).")
        if notes:
            box.setDetailedText(notes)
        url = info.assets.get(asset) if asset else None
        if url is None:
            reason = {
                updater.SOURCE: "Koalino läuft aus dem Quellcode – dort per "
                                "„git pull“ aktualisieren oder das Paket laden.",
                updater.WIN_PORTABLE: "Diese Koalino-Version ist die portable "
                                      "ZIP-Fassung und kann sich nicht selbst ersetzen.",
                updater.LINUX_RO: "Der Programmordner ist nicht beschreibbar.",
            }.get(kind, "Für dieses System gibt es kein passendes Paket.")
            box.setInformativeText(reason + "\n\nDownload-Seite im Browser öffnen?")
            box.setStandardButtons(QMessageBox.StandardButton.Open
                                   | QMessageBox.StandardButton.Cancel)
            if box.exec() == QMessageBox.StandardButton.Open:
                QDesktopServices.openUrl(QUrl(info.page_url))
            return
        size_mb = info.sizes.get(asset, 0) / 1_000_000
        if kind == updater.MACOS_DMG:
            hint = ("Das Paket (ca. {:.0f} MB) wird geladen und geöffnet. Danach "
                    "Koalino beenden und die App in den Programme-Ordner ziehen.")
        else:
            hint = ("Das Paket (ca. {:.0f} MB) wird geladen. Danach wird Koalino "
                    "beendet, aktualisiert und neu gestartet. Eigene Programme und "
                    "Einstellungen bleiben erhalten.")
        box.setInformativeText(hint.format(size_mb) + "\n\nJetzt aktualisieren?")
        box.setStandardButtons(QMessageBox.StandardButton.Yes
                               | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.Yes)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        self._download_update(url, asset, kind, info)

    def _download_update(self, url: str, asset: str, kind: str, info):
        from PyQt6.QtWidgets import QProgressDialog
        self._update_busy = True
        dlg = QProgressDialog(f"Lade {APP_NAME} {info.version} …", "Abbrechen", 0, 100, self)
        dlg.setWindowTitle("Aktualisieren")
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setValue(0)
        from .update_workers import UpdateDownloadWorker
        worker = UpdateDownloadWorker(url, asset, kind, info.sizes.get(asset, 0), self)

        def on_progress(got: int, total: int):
            if total > 0:
                dlg.setMaximum(100)
                dlg.setValue(min(100, int(got * 100 / total)))
                dlg.setLabelText(f"Lade {APP_NAME} {info.version} … "
                                 f"{got / 1_000_000:.0f} von {total / 1_000_000:.0f} MB")
            else:
                dlg.setMaximum(0)

        def on_status(text: str):
            dlg.setMaximum(0)
            dlg.setLabelText(text)
            dlg.setCancelButton(None)

        worker.progress.connect(on_progress)
        worker.status.connect(on_status)
        dlg.canceled.connect(worker.cancel)
        worker.done.connect(lambda path, err: self._on_update_downloaded(dlg, kind, path, err))
        retain_thread(self._aux_workers, worker)
        worker.start()

    def _on_update_downloaded(self, dlg, kind: str, path: str, error: str):
        from . import updater
        dlg.close()
        self._update_busy = False
        if error == "abgebrochen":
            return
        if error:
            QMessageBox.warning(self, "Aktualisieren",
                                f"Das Update konnte nicht geladen werden.\n\nDetails: {error}")
            return
        if kind == updater.MACOS_DMG:
            updater.open_dmg(path)
            return
        # Erst beenden (fragt nach ungespeicherten Änderungen), dann austauschen.
        if not self.close():
            QMessageBox.information(
                self, "Aktualisieren",
                "Das Update wurde nicht installiert, weil Koalino weiterläuft. "
                "Einfach erneut über Hilfe → Aktualisieren starten.")
            return
        try:
            updater.launch_swap(kind, path)
        except Exception as exc:
            QMessageBox.warning(None, "Aktualisieren",
                                f"Das Update konnte nicht gestartet werden.\n\nDetails: {exc}")
        QApplication.instance().quit()

    def _open_settings(self):
        dlg = SettingsDialog(self, self._cfg)
        if dlg.exec() != SettingsDialog.DialogCode.Accepted:
            return
        old = self._cfg
        new = dlg.result_settings()
        new.sketchbook = normalize_sketchbook_dir(new.sketchbook)
        self._cfg = new
        if getattr(self, "_debug_map_dlg", None) is not None:
            self._debug_map_dlg.set_level(self._debug_level)
        ui_font_changed = new.ui_font_pt != old.ui_font_pt
        set_mono_font(new.editor_font)
        if new.statplot_offline != old.statplot_offline:
            # Das Fenster lädt die Seite beim Erzeugen – mit neuer Einstellung
            # beim nächsten Öffnen neu aufbauen.
            win = getattr(self, "_csv_window", None)
            if win is not None:
                win.close()
                win.deleteLater()
                self._csv_window = None
        try:
            self._apply_settings()
            self._apply_sketchbook_root()
            self._update_git_menu_visibility()
            self._save_persistent_settings()
        except Exception as exc:
            traceback.print_exc()
            QMessageBox.critical(
                self,
                "Einstellungen",
                f"Einstellungen konnten nicht angewendet werden:\n{exc}",
            )
        if ui_font_changed:
            QMessageBox.information(
                self,
                "Einstellungen",
                "Die neue Schriftgröße der Oberfläche wird nach einem Neustart "
                "von Koalino wirksam.",
            )

    def _load_persistent_settings(self):
        self._cfg = AppSettings.load(self._settings_store, base=self._cfg)
        set_mono_font(self._cfg.editor_font)
        # Theme sofort anwenden, damit alle nachfolgenden UI-Elemente korrekte Farben erhalten
        set_theme(self._cfg.theme)
        set_code_scheme(self._cfg.code_scheme)

    def _save_persistent_settings(self):
        self._cfg.save(self._settings_store)

    def _choose_sketchbook_dir(self):
        folder = QFileDialog.getExistingDirectory(
            self,
            "Sketchbook-Ordner wählen",
            self._cfg.sketchbook,
        )
        if folder:
            self._cfg.sketchbook = normalize_sketchbook_dir(folder)
            self._cfg.git_repo = ""
            self._apply_sketchbook_root()
            self._save_persistent_settings()
            self._update_git_status_label()

    def _update_git_status_label(self):
        if not hasattr(self, "_status_git"):
            return
        repo = self._cfg.git_repo
        if not repo or not os.path.isdir(repo):
            self._status_git.setText("Git: —")
            return

        try:
            rel = Path(repo).resolve().relative_to(Path(self._cfg.sketchbook).resolve())
            label = "." if str(rel) == "." else str(rel)
        except Exception:
            label = Path(repo).name or repo

        self._status_git.setText(f"Git: {label}")

    def _apply_sketchbook_root(self):
        if hasattr(self, "_file_panel"):
            self._file_panel.set_root(self._cfg.sketchbook)

    def _rebuild_sketchbook_menu(self):
        self._m_sketchbook.clear()
        self._add_action(self._m_sketchbook, "Sketchbook-Ordner wählen …", self._choose_sketchbook_dir)
        self._m_sketchbook.addSeparator()

        root = Path(self._cfg.sketchbook)
        if not root.exists() or not root.is_dir():
            info = self._m_sketchbook.addAction("(Sketchbook-Ordner nicht gefunden)")
            info.setEnabled(False)
            return

        has_entries = self._populate_sketchbook_menu(self._m_sketchbook, root)
        if not has_entries:
            info = self._m_sketchbook.addAction("(Keine .py-Dateien gefunden)")
            info.setEnabled(False)

    # Obergrenze an Einträgen pro Menüebene – schützt vor riesigen Ordnern.
    _MENU_MAX_ENTRIES = 60

    def _populate_sketchbook_menu(self, menu: QMenu, directory: Path, depth: int = 0) -> bool:
        """Baut das Sketchbook-Menü mit Tiefen- und Mengen-Begrenzung auf.

        Das Sketchbook ist per Default das Home-Verzeichnis – unbegrenzte
        Rekursion beim Menü-Öffnen würde die Oberfläche dort einfrieren.
        """
        has_entries = False
        try:
            children = sorted(directory.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
        except OSError:
            return False

        shown = 0
        for child in children:
            if shown >= self._MENU_MAX_ENTRIES:
                info = menu.addAction("… (weitere Einträge ausgeblendet)")
                info.setEnabled(False)
                break
            if child.is_dir():
                if _skip_sketchbook_dir(child.name) or depth + 1 >= _SKETCHBOOK_MAX_DEPTH:
                    continue
                sub_menu = menu.addMenu(child.name)
                if not self._populate_sketchbook_menu(sub_menu, child, depth + 1):
                    sub_menu.setEnabled(False)
                else:
                    has_entries = True
                    shown += 1
            elif child.is_file() and child.suffix.lower() == ".py":
                action = menu.addAction(child.name)
                action.triggered.connect(lambda _checked=False, p=str(child): self._open_file_path(p))
                has_entries = True
                shown += 1

        return has_entries

    def _update_widget_styles(self):
        """Inline-Stylesheets von Toolbar-Widgets und Statusleiste nach Theme-Wechsel neu setzen."""
        t = THEME
        if hasattr(self, "_mode_switch"):
            self._mode_switch.apply_theme()
        if hasattr(self, "_port_combo"):
            self._port_combo.apply_theme()
        if hasattr(self, "_status_mode"):
            self._status_mode.setStyleSheet(f"background:transparent; color:{t['accent']}; font-weight:bold; padding:0 8px;")
        if hasattr(self, "_status_git"):
            self._status_git.setStyleSheet(f"background:transparent; color:{t['text_dim']}; padding:0 8px;")
        if hasattr(self, "_status_board"):
            self._status_board.setStyleSheet(f"background:transparent; color:{t['text_dim']}; padding:0 8px;")

    def _apply_settings(self):
        """Einstellungen auf alle offenen Tabs + Konsole anwenden."""
        # Theme zuerst anwenden, damit alle Farben stimmen
        set_theme(self._cfg.theme)
        set_code_scheme(self._cfg.code_scheme)
        self.setStyleSheet(build_global_style())
        self._update_widget_styles()
        self._apply_toolbar_icons()
        self._refresh_activity_icons()

        for tab in self._tabs:
            tab.editor.set_font_size(self._cfg.font_size)
            tab.editor.set_line_numbers_visible(self._cfg.line_numbers)
            tab.editor.set_word_wrap(self._cfg.word_wrap)
            tab.editor.set_highlight_current_line(self._cfg.highlight_line)
            tab.editor.set_live_check(self._cfg.live_check)
            tab.editor.refresh_theme()
        self._show_syntax_issue()   # Farben/Einstellung der Statusleisten-Meldung
        self._file_panel.refresh_theme()
        self._device_panel.refresh_theme()
        self._console.refresh_theme()
        self._aischat_panel.refresh_theme()
        self._fobizz_panel.refresh_theme()
        if self._claude_terminal_panel is not None:
            self._claude_terminal_panel.refresh_theme()
        self._worksheet_panel.refresh_theme()
        self._debug_log_panel.refresh_theme()
        for attr in ("_parsons_window", "_csv_window", "_pap_window", "_ibd_window",
                     "_schaltlab_window"):
            win = getattr(self, attr, None)
            if win is not None:
                win.apply_theme()
        self._console.set_font_size(self._cfg.font_size)
        self._console.set_scrollback_limit(self._cfg.scrollback)
        self._console.set_plot_defaults({
            "y_mode": self._cfg.plot_y_mode,
            "y_min":  self._cfg.plot_y_min,
            "y_max":  self._cfg.plot_y_max,
            "x_mode": self._cfg.plot_x_mode,
            "x_min":  self._cfg.plot_x_min,
            "x_max":  self._cfg.plot_x_max,
            "style":  self._cfg.plot_style,
        })
        # Block-Editor ein-/ausblenden
        self._apply_blocks_enabled()
        # Auto-Save-Timer
        self._autosave_timer.stop()
        if self._cfg.autosave_secs > 0:
            self._autosave_timer.start(self._cfg.autosave_secs * 1000)
        # Chatbot (3 Modi: none / aischat / fobizz). Ein offenes Fehlerprotokoll bleibt offen.
        keep_log = self._debug_log_visible()
        keep_site = self._py_site_visible()
        self._show_chatbot_panel()
        if keep_log:
            self._open_debug_log()
        elif keep_site:
            self._open_py_site()
        self._sync_activity_bar()

    def _show_chatbot_panel(self):
        """Rechten Bereich gemäß Einstellung „Chatbot“ zeigen (bzw. bei „none“ ausblenden)."""
        from .ais_chat_panel import (
            PANEL_DEFAULT_WIDTH,
            PANEL_MAX_WIDTH,
            PANEL_MIN_WIDTH,
        )
        mode = self._cfg.tutor_mode
        if mode == "none":
            self._main_splitter.setCollapsible(2, True)
            self._ai_stack.setMinimumWidth(0)
            self._ai_stack.setMaximumWidth(16777215)
            self._ai_stack.setVisible(False)
            sizes = self._main_splitter.sizes()
            self._main_splitter.setSizes([sizes[0], sizes[1] + sizes[2], 0])
        elif mode in ("aischat", "fobizz"):
            self._main_splitter.setCollapsible(2, False)
            self._ai_stack.setMinimumWidth(PANEL_MIN_WIDTH)
            self._ai_stack.setMaximumWidth(PANEL_MAX_WIDTH)
            self._ai_stack.setCurrentWidget(
                self._fobizz_panel if mode == "fobizz" else self._aischat_panel)
            self._ai_stack.setVisible(True)
            sizes = self._main_splitter.sizes()
            total = sum(sizes)
            desired = sizes[2] if sizes[2] > 0 else PANEL_DEFAULT_WIDTH
            desired = max(PANEL_MIN_WIDTH, min(PANEL_MAX_WIDTH, desired))
            self._main_splitter.setSizes([
                sizes[0],
                max(0, total - sizes[0] - desired),
                desired,
            ])
        self._sync_activity_bar()

    def _autosave_all(self):
        """Alle geänderten, bereits gespeicherten Tabs automatisch speichern."""
        for tab in self._tabs:
            if tab.filepath and tab.editor.is_modified():
                try:
                    self._do_save(tab, tab.filepath, silent=True)
                except Exception as exc:
                    _note(f"Auto-Speichern fehlgeschlagen ({tab.filepath}): {exc}")

    def closeEvent(self, event):
        for tab in self._tabs:
            if tab.editor.is_modified() or tab.device_dirty:
                reply = QMessageBox.question(
                    self, "Ungespeicherte Änderungen",
                    "Es gibt ungespeicherte Änderungen.\nTrotzdem beenden?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if reply != QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return
                break
        # Zuerst: Bluetooth-Threads warten sonst auf den hier blockierten GUI-Thread
        ble_board.shutdown()
        # Laufende QThreads synchron beenden bevor Python-GC greift
        if self._process and self._process.isRunning():
            self._process.terminate_process()
            self._process.wait(2000)
        for t in list(self._retired_threads):
            if t.isRunning():
                t.wait(1000)
        for t in list(self._aux_workers):
            if t.isRunning():
                t.wait(1000)
        scan = getattr(self, "_port_scan_worker", None)
        if scan is not None and scan.isRunning():
            scan.wait(1000)
        if self._claude_terminal_panel is not None:
            self._claude_terminal_panel.stop()   # sonst bleibt `claude` als Waisenprozess hängen
        self._debug_log_panel.save()
        self._save_persistent_settings()
        event.accept()
