"""Dateibaum-Panel (linke Sidebar)."""
import os
import shutil
import tempfile
import subprocess
from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal, QDir, QThread, QSortFilterProxyModel, QModelIndex, QTimer
from PyQt6.QtGui import QFileSystemModel
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTreeView,
    QPushButton, QLabel, QFileDialog, QMenu, QInputDialog,
    QMessageBox, QListWidget, QListWidgetItem, QProgressBar,
)

from . import ble_board
from .config import THEME, tool_command
from .qt_utils import retain_thread

# Sitzungs-eigener, privater Ordner für Geräte-Downloads. mkdtemp (0700) statt
# fester Namen direkt im geteilten /tmp – verhindert Namenskollisionen und
# Symlink-Tricks anderer Nutzer auf Mehrbenutzer-Systemen.
_DOWNLOAD_DIR: str | None = None


def _download_dir() -> str:
    global _DOWNLOAD_DIR
    if _DOWNLOAD_DIR is None or not os.path.isdir(_DOWNLOAD_DIR):
        _DOWNLOAD_DIR = tempfile.mkdtemp(prefix="koalino_controller_")
    return _DOWNLOAD_DIR


class _DirsFirstProxy(QSortFilterProxyModel):
    """Sortiert Verzeichnisse vor Dateien und danach alphabetisch."""

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        model = self.sourceModel()
        if model is None:
            return super().lessThan(left, right)

        left_is_dir = model.fileInfo(left).isDir()
        right_is_dir = model.fileInfo(right).isDir()
        if left_is_dir != right_is_dir:
            return left_is_dir and not right_is_dir

        left_name = str(model.data(left, Qt.ItemDataRole.DisplayRole) or "")
        right_name = str(model.data(right, Qt.ItemDataRole.DisplayRole) or "")
        return left_name.casefold() < right_name.casefold()


class FilePanel(QWidget):
    """Dateibaum-Sidebar mit Kontextmenü."""

    file_open_requested = pyqtSignal(str)   # Pfad zur Datei
    save_to_device_requested = pyqtSignal(str)   # Lokale Datei auf Controller speichern
    worksheet_preview_requested = pyqtSignal(str)   # .md-Datei -> Arbeitsblatt-Vorschau

    def __init__(self, parent=None):
        super().__init__(parent)
        self._root = str(Path.home())
        self._device_connected = False
        self._setup_ui()
        self.set_root(self._root)

    def _setup_ui(self):
        self.setMinimumWidth(180)
        self.setMaximumWidth(350)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Header
        self._header = QWidget()
        h_layout = QHBoxLayout(self._header)
        h_layout.setContentsMargins(8, 6, 4, 6)

        self._title_lbl = QLabel("DATEIEN")
        h_layout.addWidget(self._title_lbl)
        h_layout.addStretch()

        self._btn_open = QPushButton("⊕")
        self._btn_open.setToolTip("Ordner öffnen")
        self._btn_open.setFixedSize(22, 22)
        self._btn_open.clicked.connect(self._open_folder)
        h_layout.addWidget(self._btn_open)
        layout.addWidget(self._header)

        # Aktueller Pfad
        self._path_label = QLabel()
        self._path_label.setWordWrap(True)
        layout.addWidget(self._path_label)

        # Trennlinie
        self._sep_widget = QWidget()
        self._sep_widget.setFixedHeight(1)
        layout.addWidget(self._sep_widget)

        # Dateimodell
        self._model = QFileSystemModel()
        self._model.setFilter(
            QDir.Filter.AllDirs | QDir.Filter.Files | QDir.Filter.NoDotAndDotDot
        )
        self._model.setNameFilters(["*.py", "*.txt", "*.json", "*.md", "*.csv",
                                    "*.html", "*.css", "*.js", "*.bin", "*.mpy"])
        # Ordner immer sichtbar lassen; nur nicht passende Dateien ausgrauen.
        self._model.setNameFilterDisables(True)

        self._proxy = _DirsFirstProxy(self)
        self._proxy.setSourceModel(self._model)

        self._tree = QTreeView()
        self._tree.setModel(self._proxy)
        self._tree.setHeaderHidden(True)
        # Nur Name-Spalte anzeigen
        for col in range(1, 4):
            self._tree.hideColumn(col)
        self._tree.setAnimated(True)
        self._tree.setIndentation(16)
        self._tree.setSortingEnabled(True)
        self._tree.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self._tree.doubleClicked.connect(self._on_double_click)
        self._tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._show_context_menu)
        layout.addWidget(self._tree)
        self.refresh_theme()

    def refresh_theme(self):
        self._header.setStyleSheet(f"background:{THEME['bg_panel']};")
        self._title_lbl.setStyleSheet(
            f"color:{THEME['text_dim']}; font-size:11px; font-weight:bold; letter-spacing:1px; background:transparent;"
        )
        self._btn_open.setStyleSheet(
            f"QPushButton {{ background:transparent; color:{THEME['accent']};"
            f" border:none; font-size:16px; }}"
            f"QPushButton:hover {{ color:{THEME['accent_hover']}; }}"
        )
        self._path_label.setStyleSheet(
            f"background:{THEME['bg_panel']}; color:{THEME['text_dim']};"
            f" font-size:10px; padding:2px 8px 4px 8px;"
        )
        self._sep_widget.setStyleSheet(f"background:{THEME['border']};")
        self._tree.setStyleSheet(
            f"""
            QTreeView {{
                background: {THEME['bg_dark']};
                color: {THEME['text']};
                border: none;
                outline: none;
                font-size: 12px;
            }}
            QTreeView::item {{
                padding: 4px 2px;
                margin: 0 6px;
                border-radius: 6px;
            }}
            QTreeView::item:hover {{
                background: {THEME['selection']};
            }}
            QTreeView::item:selected {{
                background: {THEME['selection']};
                color: {THEME['accent']};
                font-weight: bold;
            }}
            QTreeView::branch {{
                background: {THEME['bg_dark']};
            }}
            """
        )

    def set_root(self, path: str):
        self._root = path
        self._model.setRootPath(path)
        source_root = self._model.index(path)
        self._tree.setRootIndex(self._proxy.mapFromSource(source_root))
        short = path if len(path) < 30 else "…" + path[-27:]
        self._path_label.setText(short)

    def _index_to_path(self, index) -> str:
        if not index.isValid():
            return self._root
        source_index = self._proxy.mapToSource(index)
        return self._model.filePath(source_index)

    def _open_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Ordner öffnen", self._root)
        if folder:
            self.set_root(folder)

    def _on_double_click(self, index):
        path = self._index_to_path(index)
        if os.path.isfile(path):
            self.file_open_requested.emit(path)

    def set_device_connected(self, connected: bool):
        self._device_connected = bool(connected)

    def _show_context_menu(self, pos):
        index = self._tree.indexAt(pos)
        path = self._index_to_path(index)
        menu = QMenu(self)
        menu.setStyleSheet(
            f"""
            QMenu {{
                background: {THEME['bg_panel']};
                color: {THEME['text']};
                border: 1px solid {THEME['border']};
                border-radius: 6px;
                padding: 4px;
            }}
            QMenu::item:selected {{
                background: {THEME['accent']};
                color: white;
                border-radius: 3px;
            }}
            """
        )
        if os.path.isfile(path):
            menu.addAction("Öffnen", lambda: self.file_open_requested.emit(path))
            menu.addAction("Öffnen mit …", lambda: self._open_with(path))
            if path.lower().endswith(".md"):
                menu.addAction(
                    "Als Arbeitsblatt-Vorschau öffnen",
                    lambda: self.worksheet_preview_requested.emit(path),
                )
            if self._device_connected:
                menu.addAction(
                    "Auf dem Device speichern …",
                    lambda: self.save_to_device_requested.emit(path),
                )
            menu.addSeparator()
        menu.addAction("Neue Datei", lambda: self._new_file(
            os.path.dirname(path) if os.path.isfile(path) else path
        ))
        menu.addAction("Neuer Ordner", lambda: self._new_folder(
            os.path.dirname(path) if os.path.isfile(path) else path
        ))
        if os.path.exists(path) and path != self._root:
            menu.addSeparator()
            menu.addAction("Löschen", lambda: self._delete(path))
        menu.exec(self._tree.viewport().mapToGlobal(pos))

    def _open_with(self, path: str):
        app, _ = QFileDialog.getOpenFileName(
            self,
            "Programm für 'Öffnen mit …' wählen",
            "/usr/bin",
            "Alle Dateien (*)",
        )
        if not app:
            return
        try:
            subprocess.Popen([app, path])
        except Exception as e:
            QMessageBox.critical(self, "Fehler", str(e))

    def _new_file(self, folder: str):
        name, ok = QInputDialog.getText(self, "Neue Datei", "Dateiname:")
        if ok and name:
            fp = os.path.join(folder, name)
            try:
                open(fp, "a").close()
                self.file_open_requested.emit(fp)
            except Exception as e:
                QMessageBox.critical(self, "Fehler", str(e))

    def _new_folder(self, parent: str):
        name, ok = QInputDialog.getText(self, "Neuer Ordner", "Ordnername:")
        if ok and name:
            try:
                os.makedirs(os.path.join(parent, name), exist_ok=True)
            except Exception as e:
                QMessageBox.critical(self, "Fehler", str(e))

    def _delete(self, path: str):
        reply = QMessageBox.question(
            self, "Löschen?",
            f'"{os.path.basename(path)}" wirklich löschen?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                if os.path.isfile(path):
                    os.remove(path)
                else:
                    import shutil
                    shutil.rmtree(path)
            except Exception as e:
                QMessageBox.critical(self, "Fehler", str(e))


# ──────────────────────────────────────────────────────────────────────────────
# Controller-Dateiliste
# ──────────────────────────────────────────────────────────────────────────────

class DeviceListWorker(QThread):
    result       = pyqtSignal(list)   # [(name, size_str, is_dir), ...]
    firmware_info = pyqtSignal(str)   # Firmware-Version-String
    storage_info = pyqtSignal(object, object)   # (frei, gesamt) in Bytes; object: kein 32-Bit-Überlauf
    error        = pyqtSignal(str)

    def __init__(self, port: str, subdir: str = ""):
        super().__init__()
        self._port = port
        self._subdir = subdir   # "" = Wurzelverzeichnis, sonst z. B. "lib"

    @staticmethod
    def _friendly_error(raw: str) -> str:
        """Macht aus einem mpremote-Traceback eine kurze, verständliche Meldung."""
        low = raw.lower()
        if "could not enter raw repl" in low or "raw repl" in low:
            return ("Controller antwortet nicht – läuft noch ein Programm? Dann stoppen "
                    "und ↻ drücken. Ist noch kein MicroPython drauf: "
                    "MicroPython → Firmware flashen …")
        if "access is denied" in low or "zugriff verweigert" in low or "permissionerror" in low:
            return ("Der Port ist gerade belegt (läuft noch ein Programm oder ein anderer "
                    "Vorgang?). Bitte kurz warten und erneut versuchen.")
        if "no device" in low or "failed to access" in low or "could not open" in low:
            return "Kein Controller gefunden. Ist das Gerät angeschlossen?"
        # Nur die letzte, aussagekräftige Zeile zeigen statt des ganzen Tracebacks
        last = next((ln.strip() for ln in reversed(raw.splitlines()) if ln.strip()), raw)
        return last[:200]

    def _run_ble(self):
        try:
            board = ble_board.client(self._port)
            listing = board.list_dir(self._subdir)
        except ble_board.BoardError as e:
            self.error.emit(str(e))
            return
        self.firmware_info.emit(f"{board.info.get('micropython', '?')} auf "
                                f"{board.info.get('platform', '?')} (Bluetooth)")
        self.result.emit([(e["name"], str(e["size"]), e["dir"]) for e in listing["entries"]])

    def run(self):
        if ble_board.is_ble(self._port):
            self._run_ble()
            return
        # Verzeichnis, das gelistet werden soll (als Python-Literal eingebettet).
        code = (
            "import os, sys\n"
            "v = sys.implementation\n"
            "print('FIRMWARE:' + sys.version + ' auf ' + sys.platform)\n"
            # Speicherbelegung des Dateisystems (fehlt z. B. auf dem micro:bit v1)
            "try:\n"
            "    s = os.statvfs('/')\n"
            "    print('SPEICHER:%d|%d' % (s[0] * s[3], s[0] * s[2]))\n"
            "except Exception:\n"
            "    pass\n"
            f"p = {self._subdir!r}\n"
            "entries = os.listdir(p) if p else os.listdir()\n"
            "for f in sorted(entries):\n"
            "    full = (p + '/' + f) if p else f\n"
            "    try:\n"
            "        st = os.stat(full)\n"
            "        d = '1' if (st[0] & 0x4000) else '0'\n"
            "        print(d + '|' + str(st[6]) + '|' + f)\n"
            "    except:\n"
            "        print('0|?|' + f)\n"
        )
        # Der serielle Port kann kurzzeitig belegt sein (REPL-Shell, laufendes
        # Programm). Das äußert sich in "could not enter raw repl" – in dem Fall
        # ein paar Mal mit kurzer Pause erneut versuchen, statt sofort zu scheitern.
        import time
        from . import crash_log
        crash_log.note("Dateiliste: mpremote-Aufruf")
        r = None
        last_err = ""
        for attempt in range(4):
            try:
                r = subprocess.run(
                    [*tool_command("mpremote"), "connect", self._port, "exec", code],
                    capture_output=True, text=True, timeout=12,
                )
            except Exception as e:
                last_err = str(e)
                r = None
            else:
                if r.returncode == 0:
                    break
                last_err = r.stderr.strip() or "Verbindung fehlgeschlagen"
            # Echte Ursache ins Protokoll (Hilfe → Absturzprotokoll), nicht nur die
            # freundliche Kurzmeldung – sonst ist ein Fehler beim Kunden nicht zu klären.
            crash_log.note(f"Dateiliste: Versuch {attempt + 1} gescheitert: "
                           f"{last_err.strip().splitlines()[-1][:200] if last_err.strip() else '?'}")
            if "raw repl" in last_err.lower() or "could not enter" in last_err.lower() \
                    or (r is None):
                time.sleep(0.8)
                continue
            break

        crash_log.note(f"Dateiliste: mpremote fertig (rc={getattr(r, 'returncode', None)})")
        if r is None or r.returncode != 0:
            self.error.emit(self._friendly_error(last_err))
            return
        files = []
        for line in r.stdout.splitlines():
            line = line.strip()
            if line.startswith("FIRMWARE:"):
                self.firmware_info.emit(line[len("FIRMWARE:"):])
            elif line.startswith("SPEICHER:"):
                try:
                    free, total = (int(x) for x in line[len("SPEICHER:"):].split("|"))
                    if total > 0:
                        self.storage_info.emit(free, total)
                except ValueError:
                    pass
            elif line.count("|") >= 2:
                dir_flag, size_str, name = line.split("|", 2)
                files.append((name.strip(), size_str.strip(), dir_flag.strip() == "1"))
        self.result.emit(files)


class _DeviceCmdWorker(QThread):
    """Führt einen einzelnen mpremote-/Geräte-Befehl im Hintergrund aus.

    Hält den UI-Thread frei – die Befehle (Download, Löschen, Verschieben)
    können bei belegtem Port bis zum Timeout dauern.
    """
    done = pyqtSignal(bool, str)   # (ok, fehlermeldung)

    def __init__(self, args: list[str], timeout: int = 15, copy_to: tuple | None = None):
        super().__init__()
        self._args = args
        self._timeout = timeout
        # (Quelle, Ziel): nach erfolgreichem Befehl hierhin kopieren – im Thread,
        # damit ein hängender Netzwerkpfad (Schulserver) die Oberfläche nicht blockiert.
        self._copy_to = copy_to

    # Fehlerbilder, bei denen der Port nur kurz belegt ist. Unter Windows ist ein
    # COM-Port exklusiv: Solange ein anderer Prozess (Dateiliste, gerade beendeter
    # Programmlauf) ihn offen hat oder Windows ihn nach dem Schließen noch nicht
    # freigegeben hat, scheitert das Öffnen mit „Zugriff verweigert“. Auf dem Mac
    # dürfen mehrere Prozesse denselben Port öffnen – dort tritt das nicht auf.
    _TRANSIENT = ("could not enter raw repl", "raw repl", "access is denied",
                  "zugriff verweigert", "permissionerror", "could not open port",
                  "failed to access", "in use", "semaphore", "writefile failed",
                  "readfile failed", "clearcommerror")
    _ATTEMPTS = 4

    def run(self):
        import time
        from . import crash_log
        crash_log.note(f"Geräte-Befehl: {' '.join(self._args[-3:])[:120]}")
        err = ""
        for attempt in range(self._ATTEMPTS):
            try:
                r = ble_board.run(
                    self._args, capture_output=True, text=True, timeout=self._timeout,
                )
            except subprocess.TimeoutExpired:
                # Kein erneuter Versuch: dauert es einmal zu lange, dauert es wieder so lange.
                crash_log.note(f"Geräte-Befehl: Zeitlimit {self._timeout}s überschritten")
                self.done.emit(False, (
                    f"Der Controller hat nicht innerhalb von {self._timeout} s geantwortet.\n\n"
                    "Läuft noch ein Programm auf dem Controller? Dann zuerst stoppen. "
                    "Sonst den Controller kurz aus- und wieder einstecken und erneut versuchen."))
                return
            except Exception as e:
                self.done.emit(False, str(e))
                return
            if r.returncode == 0:
                break
            err = (r.stderr or r.stdout or "").strip() or "Befehl fehlgeschlagen"
            low = err.lower()
            if attempt < self._ATTEMPTS - 1 and any(t in low for t in self._TRANSIENT):
                crash_log.note(f"Geräte-Befehl: Port belegt, neuer Versuch ({attempt + 1})")
                time.sleep(1.0 + 0.5 * attempt)
                continue
            crash_log.note("Geräte-Befehl: fehlgeschlagen")
            self.done.emit(False, DeviceListWorker._friendly_error(err))
            return

        crash_log.note("Geräte-Befehl: fertig")
        if self._copy_to:
            try:
                shutil.copyfile(*self._copy_to)
            except OSError as e:
                self.done.emit(False, f"Speichern auf {self._copy_to[1]} nicht möglich "
                                      f"(Server nicht erreichbar?): {e}")
                return
        self.done.emit(True, "")


class DeviceFilePanel(QWidget):
    """Zeigt Dateien auf dem angeschlossenen MicroPython-Controller."""

    file_open_requested = pyqtSignal(str)
    # (lokale Arbeitskopie, Port, Pfad auf dem Controller) – zum direkten Bearbeiten
    device_file_open_requested = pyqtSignal(str, str, str)
    refresh_started    = pyqtSignal()
    refresh_done        = pyqtSignal()
    firmware_info       = pyqtSignal(str)   # Firmware-Version an main_window weiterleiten
    # (lokale Dateien/Ordner, Zielordner auf dem Controller) – Mehrfach-Upload
    upload_requested    = pyqtSignal(list, str)
    # True, solange ein Datei-Vorgang (Download, Löschen …) den Port braucht –
    # das Hauptfenster pausiert dann Port-Scan und Programmstart.
    busy_changed        = pyqtSignal(bool)

    # Zusätzliche Datenrollen für Listeneinträge
    _ROLE_NAME   = Qt.ItemDataRole.UserRole
    _ROLE_IS_DIR = Qt.ItemDataRole.UserRole + 1
    _ROLE_IS_UP  = Qt.ItemDataRole.UserRole + 2
    _ROLE_SIZE   = Qt.ItemDataRole.UserRole + 3

    def __init__(self, parent=None):
        super().__init__(parent)
        self._port = ""
        self._cwd = ""   # aktuell angezeigtes Verzeichnis ("" = Wurzel)
        self._worker: DeviceListWorker | None = None
        self._retired_workers: list = []
        self._auto_retries = 0
        self._cmd_busy = False   # es läuft gerade eine Geräte-Operation
        # Vom Hauptfenster gesetzt: läuft gerade ein Programm auf dem Controller /
        # Programm stoppen / ist der Port anderweitig (Upload, Flashen …) belegt.
        self._program_running = lambda: False
        self._stop_program = lambda: None
        self._port_busy_elsewhere = lambda: False
        self._setup_ui()

    def set_port_guard(self, program_running, stop_program, port_busy_elsewhere):
        """Verbindet das Panel mit der Port-Verwaltung des Hauptfensters."""
        self._program_running = program_running
        self._stop_program = stop_program
        self._port_busy_elsewhere = port_busy_elsewhere

    def is_busy(self) -> bool:
        """Belegt das Panel gerade den Port (Dateiliste oder Datei-Vorgang)?"""
        return self._cmd_busy or (self._worker is not None and self._worker.isRunning())

    def _setup_ui(self):
        self.setMinimumWidth(180)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Header
        self._dev_header = QWidget()
        h = QHBoxLayout(self._dev_header)
        h.setContentsMargins(8, 6, 4, 6)
        self._dev_title_lbl = QLabel("CONTROLLER")
        h.addWidget(self._dev_title_lbl)
        h.addStretch()
        self._btn_refresh = QPushButton("↻")
        self._btn_refresh.setToolTip("Dateiliste aktualisieren")
        self._btn_refresh.setFixedSize(22, 22)
        self._btn_refresh.clicked.connect(lambda: self.refresh(self._port))
        h.addWidget(self._btn_refresh)
        self._btn_upload = QPushButton("⬆")
        self._btn_upload.setToolTip("Dateien oder Ordner auf den Controller hochladen "
                                    "(oder einfach hierher ziehen)")
        self._btn_upload.setFixedSize(22, 22)
        self._btn_upload.clicked.connect(self._show_upload_menu)
        h.addWidget(self._btn_upload)
        layout.addWidget(self._dev_header)
        self.setAcceptDrops(True)

        # Trennlinie
        self._dev_sep = QWidget()
        self._dev_sep.setFixedHeight(1)
        layout.addWidget(self._dev_sep)

        # Status
        self._status_lbl = QLabel("(kein Gerät verbunden)")
        self._status_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._status_lbl)

        # Dateiliste
        self._list = QListWidget()
        self._list.setVisible(False)
        self._list.doubleClicked.connect(self._on_double_click)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._show_context_menu)
        layout.addWidget(self._list)

        # Speicherbelegung des Controllers (aus der Dateiliste, siehe DeviceListWorker)
        self._storage_bar = QProgressBar()
        self._storage_bar.setRange(0, 1000)
        self._storage_bar.setTextVisible(False)
        self._storage_bar.setFixedHeight(5)
        self._storage_bar.setVisible(False)
        layout.addWidget(self._storage_bar)
        self._storage_lbl = QLabel("")
        self._storage_lbl.setVisible(False)
        layout.addWidget(self._storage_lbl)
        self._storage_low = False
        layout.addStretch()   # leerer Raum bleibt unten
        self.refresh_theme()

    @staticmethod
    def _fmt_bytes(n: int) -> str:
        if n >= 1024 * 1024:
            return f"{n / (1024 * 1024):.1f} MB".replace(".", ",")
        return f"{round(n / 1024)} KB"

    def _on_storage(self, free: int, total: int):
        used = max(0, total - free)
        self._storage_low = free < 0.1 * total or free < 32 * 1024
        self._storage_bar.setValue(round(1000 * used / total))
        self._storage_lbl.setText(
            f"{'⚠ ' if self._storage_low else ''}Speicher: {self._fmt_bytes(free)} "
            f"von {self._fmt_bytes(total)} frei")
        self._storage_lbl.setToolTip(
            "Fast voll – lösche nicht mehr benötigte Dateien (z. B. alte Messdaten),\n"
            "sonst scheitern Hochladen und Speichern auf dem Controller."
            if self._storage_low else
            "Freier Platz im Dateisystem des Controllers (Programme, Bibliotheken, Messdaten).")
        self._storage_bar.setVisible(True)
        self._storage_lbl.setVisible(True)
        self._style_storage()

    def _hide_storage(self):
        self._storage_bar.setVisible(False)
        self._storage_lbl.setVisible(False)

    def _style_storage(self):
        color = THEME["error"] if self._storage_low else THEME["accent"]
        self._storage_bar.setStyleSheet(
            f"QProgressBar {{ background:{THEME['border']}; border:none; margin:0 8px; }}"
            f"QProgressBar::chunk {{ background:{color}; }}")
        self._storage_lbl.setStyleSheet(
            f"color:{THEME['error'] if self._storage_low else THEME['text_dim']};"
            " font-size:11px; padding:3px 8px 6px 8px; background:transparent;")

    def refresh_theme(self):
        self._dev_header.setStyleSheet(f"background:{THEME['bg_panel']};")
        self._dev_title_lbl.setStyleSheet(
            f"color:{THEME['text_dim']}; font-size:11px; font-weight:bold; letter-spacing:1px; background:transparent;"
        )
        self._btn_refresh.setStyleSheet(
            f"QPushButton {{ background:transparent; color:{THEME['accent']};"
            f" border:none; font-size:14px; }}"
            f"QPushButton:hover {{ color:{THEME['accent_hover']}; }}"
        )
        self._dev_sep.setStyleSheet(f"background:{THEME['border']};")
        self._style_storage()
        self._status_lbl.setStyleSheet(
            f"color:{THEME['text_dim']}; font-size:11px; padding:6px;"
        )
        self._list.setStyleSheet(
            f"""
            QListWidget {{
                background: {THEME['bg_dark']};
                color: {THEME['text']};
                border: none;
                outline: none;
                font-size: 12px;
            }}
            QListWidget::item:hover {{
                background: {THEME['selection']};
            }}
            QListWidget::item:selected {{
                background: {THEME['accent']};
                color: white;
            }}
            """
        )

    def refresh(self, port: str, fresh: bool = False, _auto: bool = False):
        """Liest die Dateiliste neu.

        ``fresh``: Am Port hängt (vermutlich) ein frisch eingesteckter oder anderer
        Controller – die alte Liste sofort verwerfen, statt sie bis zum Ergebnis
        stehen zu lassen. Sonst sähe man bei einem Controller ohne MicroPython
        dauerhaft die Dateien des vorigen.
        """
        if not _auto:
            self._auto_retries = 0   # neuer Abruf, keine automatische Wiederholung
        # Bei einem anderen/getrennten Gerät zurück in die Wurzel springen –
        # der Pfad eines vorigen Controllers ist sonst evtl. ungültig.
        if port != self._port or fresh:
            self._cwd = ""
            self._hide_storage()
            self._list.clear()
            self._list.setVisible(False)
            self._update_title()
        self._port = port
        if not port:
            self._cwd = ""
            self._list.clear()
            self._list.setVisible(False)
            self._hide_storage()
            self._status_lbl.setText("(kein Gerät verbunden)")
            self._status_lbl.setVisible(True)
            return
        # Läuft gerade ein Download/Löschen o. Ä., die Liste erst danach abrufen –
        # zwei mpremote-Prozesse am selben Port scheitern unter Windows.
        if self._cmd_busy:
            QTimer.singleShot(
                700, lambda p=port: self.refresh(p, _auto=_auto) if p == self._port else None)
            return
        # Bereits angezeigte Dateien NICHT sofort löschen – erst beim Ergebnis
        # ersetzen. So bleibt die Liste bei einer kurzen Störung erhalten.

        # Keep a reference to the old worker until its thread has stopped so
        # QThread::~QThread() is never called while the thread is still running.
        old = self._worker
        if old is not None and old.isRunning():
            # Ergebnis-/Fehler-Signale trennen, damit ein verspätetes Resultat
            # des alten Workers (z. B. beim Wechsel in einen Unterordner) die
            # neue Ansicht nicht überschreibt.
            try:
                old.result.disconnect(self._on_result)
                old.error.disconnect(self._on_error)
                old.firmware_info.disconnect(self.firmware_info)
                old.storage_info.disconnect(self._on_storage)
            except TypeError:
                pass
            retain_thread(self._retired_workers, old)

        # Ladehinweis nur zeigen, wenn noch keine Dateien sichtbar sind –
        # sonst bleibt die bestehende Liste ruhig stehen.
        if self._list.count() == 0:
            self._status_lbl.setText(f"⏳ Lade {port} …")
            self._status_lbl.setVisible(True)
        self._btn_refresh.setEnabled(False)

        from . import crash_log
        crash_log.note(f"Dateiliste: Abruf startet ({port}, '{self._cwd}')")
        worker = DeviceListWorker(port, self._cwd)
        worker.result.connect(self._on_result)
        worker.firmware_info.connect(self.firmware_info)
        worker.storage_info.connect(self._on_storage)
        worker.error.connect(self._on_error)
        # Nur der jeweils neueste Worker meldet „fertig“. Ein abgelöster Worker
        # darf weder die Shell wieder starten (sie würde den Port belegen, während
        # die neue Abfrage läuft) noch den ↻-Knopf freigeben.
        def _finished(w=worker):
            if w is self._worker:
                self._btn_refresh.setEnabled(True)
                self.refresh_done.emit()
        worker.finished.connect(_finished)
        self._worker = worker
        worker.start()
        self.refresh_started.emit()

    def _on_result(self, files: list):
        self._auto_retries = 0
        self._list.clear()
        self._update_title()

        # Im Unterordner: Eintrag zum Zurückspringen anbieten.
        if self._cwd:
            up = QListWidgetItem("⬆  ..  (zurück)")
            up.setData(self._ROLE_IS_UP, True)
            self._list.addItem(up)

        # Ordner zuerst, dann Dateien – jeweils alphabetisch.
        def _key(entry):
            name, _size, is_dir = entry
            return (0 if is_dir else 1, name.lower())

        for name, size, is_dir in sorted(files, key=_key):
            if is_dir:
                label = f"📁  {name}"
            elif size != "?":
                label = f"📄  {name}  ({size} B)"
            else:
                label = f"📄  {name}"
            item = QListWidgetItem(label)
            item.setData(self._ROLE_NAME, name)
            item.setData(self._ROLE_IS_DIR, is_dir)
            item.setData(self._ROLE_SIZE, int(size) if size.isdigit() else -1)
            self._list.addItem(item)

        if not files and not self._cwd:
            self._status_lbl.setText("(keine Dateien auf Controller)")
            self._status_lbl.setVisible(True)
            self._list.setVisible(False)
            return
        if not files:
            self._status_lbl.setText("(Ordner ist leer)")
            self._status_lbl.setVisible(True)
        else:
            self._status_lbl.setVisible(False)
        self._list.setVisible(True)

    def _update_title(self):
        """Zeigt im Kopf das aktuelle Verzeichnis an."""
        if self._cwd:
            self._dev_title_lbl.setText(f"CONTROLLER / {self._cwd}")
        else:
            self._dev_title_lbl.setText("CONTROLLER")

    def _navigate_into(self, name: str):
        self._cwd = f"{self._cwd}/{name}" if self._cwd else name
        self._list.clear()   # alte Einträge nicht stehen lassen während des Ladens
        self.refresh(self._port)

    def _navigate_up(self):
        if "/" in self._cwd:
            self._cwd = self._cwd.rsplit("/", 1)[0]
        else:
            self._cwd = ""
        self._list.clear()
        self.refresh(self._port)

    def _remote_path(self, name: str) -> str:
        """Vollständiger Pfad auf dem Controller für einen Eintrag."""
        return f"{self._cwd}/{name}" if self._cwd else name

    def _on_error(self, msg: str):
        # Sind bereits Dateien sichtbar, NICHT die Liste leeren – die Anzeige
        # bleibt erhalten, der Fehler war vermutlich nur vorübergehend.
        # Ein paar Sekunden später automatisch noch einmal versuchen, damit die
        # Anzeige nicht dauerhaft veraltet bleibt.
        retry = bool(self._port) and self._auto_retries < 3
        if retry:
            self._auto_retries += 1
            port = self._port
            QTimer.singleShot(
                1500, lambda: self.refresh(port, _auto=True) if port == self._port else None)
            if self._list.count() > 0:
                self._status_lbl.setVisible(False)
                self._list.setVisible(True)
                return
            # Noch keine Liste: den Fehler schon jetzt zeigen, nicht weiter „Lade …“ –
            # sonst wirkt das Panel minutenlang hängend, ohne Hinweis auf die Ursache.
            self._status_lbl.setText(
                f"⚠ {msg}\n\n⏳ Neuer Versuch ({self._auto_retries}/3) …")
            self._status_lbl.setVisible(True)
            return
        # Alle Versuche gescheitert: Die alte Liste stammt womöglich von einem
        # anderen Controller (z. B. neu eingesteckt, noch ohne MicroPython) –
        # nicht länger anzeigen, sondern den Fehler.
        self._list.clear()
        self._hide_storage()
        self._status_lbl.setText(f"⚠ {msg}")
        self._status_lbl.setVisible(True)
        self._list.setVisible(False)

    def _on_double_click(self, index):
        item = self._list.currentItem()
        if not item:
            return
        if item.data(self._ROLE_IS_UP):
            self._navigate_up()
        elif item.data(self._ROLE_IS_DIR):
            self._navigate_into(item.data(self._ROLE_NAME))
        else:
            self._open_file(item.data(self._ROLE_NAME))

    def _show_context_menu(self, pos):
        item = self._list.itemAt(pos)
        menu = QMenu(self)
        menu.setStyleSheet(
            f"""
            QMenu {{
                background: {THEME['bg_panel']};
                color: {THEME['text']};
                border: 1px solid {THEME['border']};
                border-radius: 6px;
                padding: 4px;
            }}
            QMenu::item:selected {{
                background: {THEME['accent']};
                color: white;
                border-radius: 3px;
            }}
            """
        )
        if item and item.data(self._ROLE_IS_UP):
            pass   # "zurück"-Eintrag: nur Aktualisieren anbieten
        elif item and item.data(self._ROLE_IS_DIR):
            name = item.data(self._ROLE_NAME)
            menu.addAction("📂 Ordner öffnen", lambda: self._navigate_into(name))
            menu.addSeparator()
        elif item:
            name = item.data(self._ROLE_NAME)
            menu.addAction("📂 Öffnen (herunterladen)", lambda: self._open_file(name))
            menu.addAction("💾 Auf diesem Rechner speichern …", lambda: self._save_file_as(name))
            menu.addAction("📦 In Ordner verschieben …", lambda: self._move_file(name))
            menu.addSeparator()
            menu.addAction("🗑 Vom Controller löschen", lambda: self._delete_file(name))
        menu.addSeparator()
        menu.addAction("↻ Aktualisieren", lambda: self.refresh(self._port))
        menu.exec(self._list.viewport().mapToGlobal(pos))

    # ── Hochladen: Dateien/Ordner wählen oder hineinziehen ───────────────────
    def _show_upload_menu(self):
        if not self._port:
            QMessageBox.information(self, "Controller", "Kein Controller verbunden.")
            return
        menu = QMenu(self)
        menu.addAction("Dateien hochladen …", self._pick_files)
        menu.addAction("Ordner hochladen …", self._pick_folder)
        menu.exec(self._btn_upload.mapToGlobal(self._btn_upload.rect().bottomLeft()))

    def _pick_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Dateien für den Controller wählen", str(Path.home()),
            "Alle Dateien (*)",
        )
        if paths:
            self.upload_requested.emit(paths, self._cwd)

    def _pick_folder(self):
        path = QFileDialog.getExistingDirectory(
            self, "Ordner für den Controller wählen", str(Path.home()),
        )
        if path:
            self.upload_requested.emit([path], self._cwd)

    @staticmethod
    def _dropped_paths(event) -> list[str]:
        return [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]

    def dragEnterEvent(self, event):
        if self._port and self._dropped_paths(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        paths = self._dropped_paths(event)
        if self._port and paths:
            event.acceptProposedAction()
            self.upload_requested.emit(paths, self._cwd)

    def _transfer_timeout(self, name: str) -> int:
        """Zeitlimit für das Herunterladen einer Datei – abhängig von ihrer Größe.

        mpremote liest die Datei in kleinen Stücken, jedes mit eigenem Hin und
        Zurück über die serielle Leitung. Unter Windows (CP210x/CH340-Treiber)
        ist das deutlich langsamer als auf dem Mac – Messdaten-CSVs von einigen
        zehn KB brauchen dort leicht länger als die früheren festen 15 s.
        Gerechnet wird vorsichtig mit 1 KB/s.
        """
        size = -1
        for i in range(self._list.count()):
            it = self._list.item(i)
            if it.data(self._ROLE_NAME) == name and not it.data(self._ROLE_IS_DIR):
                size = it.data(self._ROLE_SIZE)
                break
        if size is None or size < 0:
            return 60
        return int(min(900, 20 + size / 1000))

    def _run_device_cmd(self, args: list[str], on_done, timeout: int = 15, copy_to: tuple | None = None):
        """Startet einen Geräte-Befehl im Hintergrund (UI bleibt bedienbar).

        ``on_done(ok, fehlermeldung)`` wird nach Abschluss im GUI-Thread
        aufgerufen. Parallel laufende Operationen werden abgewiesen, damit
        sich nicht zwei mpremote-Prozesse denselben Port streitig machen.

        Unter Windows kann ein COM-Port nur von EINEM Prozess geöffnet werden.
        Darum wird vor dem Start gewartet, bis die Dateiliste fertig ist, und ein
        noch laufendes Programm muss erst gestoppt werden.
        """
        if self._cmd_busy:
            QMessageBox.information(
                self, "Controller",
                "Es läuft noch ein Vorgang auf dem Controller – bitte kurz warten.",
            )
            return
        if self._program_running():
            reply = QMessageBox.question(
                self, "Programm läuft noch",
                "Auf dem Controller läuft noch ein Programm – solange ist die "
                "Verbindung belegt.\n\nProgramm jetzt stoppen und fortfahren?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            self._stop_program()
        self._cmd_busy = True
        self._btn_refresh.setEnabled(False)
        self.busy_changed.emit(True)

        def _finished(ok: bool, err: str):
            self._cmd_busy = False
            self._btn_refresh.setEnabled(True)
            self.busy_changed.emit(False)
            on_done(ok, err)

        def _start():
            worker = _DeviceCmdWorker(args, timeout, copy_to)
            worker.done.connect(_finished)
            retain_thread(self._retired_workers, worker)
            worker.start()

        # Warten, bis Dateiliste, Programmlauf und andere Vorgänge den Port
        # freigegeben haben (höchstens ~20 s, danach trotzdem versuchen – der
        # Worker wiederholt bei „Port belegt“ selbst noch ein paar Mal).
        waited = {"ms": 0}

        def _wait_then_start():
            list_running = self._worker is not None and self._worker.isRunning()
            blocked = list_running or self._program_running() or self._port_busy_elsewhere()
            if blocked and waited["ms"] < 20000:
                waited["ms"] += 200
                QTimer.singleShot(200, _wait_then_start)
                return
            # Windows gibt einen eben geschlossenen COM-Port nicht sofort frei.
            QTimer.singleShot(300 if waited["ms"] else 0, _start)

        _wait_then_start()

    def _open_file(self, name: str):
        if not self._port or not name:
            return
        remote = self._remote_path(name)
        port = self._port
        # Ordnerstruktur des Controllers nachbilden, damit gleichnamige Dateien
        # aus verschiedenen Ordnern (z. B. main.py und lib/main.py) sich nicht
        # gegenseitig überschreiben.
        tmp_path = os.path.join(_download_dir(), *remote.split("/"))
        os.makedirs(os.path.dirname(tmp_path), exist_ok=True)

        def _done(ok: bool, err: str):
            if ok:
                self.device_file_open_requested.emit(tmp_path, port, remote)
            else:
                QMessageBox.critical(self, "Fehler", err or "Download fehlgeschlagen")

        self._run_device_cmd(
            [*tool_command("mpremote"), "connect", self._port,
             "cp", f":{remote}", tmp_path],
            _done, timeout=self._transfer_timeout(name),
        )

    def _save_file_as(self, name: str):
        if not self._port or not name:
            return

        start_path = os.path.join(str(Path.home()), os.path.basename(name))
        # Während der (unter Windows nativen) Dateiauswahl keinen Port-Scan im
        # Hintergrund laufen lassen – beides zusammen führte auf Schulrechnern zu
        # Abstürzen (access violation, siehe Absturzprotokoll).
        self.busy_changed.emit(True)
        try:
            target_path, _ = QFileDialog.getSaveFileName(
                self,
                "Datei vom Controller speichern",
                start_path,
                "Alle Dateien (*)",
            )
        finally:
            self.busy_changed.emit(self._cmd_busy)
        if not target_path:
            return

        def _done(ok: bool, err: str):
            if ok:
                QMessageBox.information(
                    self, "Gespeichert",
                    f'Die Datei wurde gespeichert nach:\n{target_path}'
                )
            else:
                QMessageBox.critical(self, "Fehler", err or "Download fehlgeschlagen")

        # Erst in den lokalen Zwischenordner laden, dann auf das Ziel kopieren:
        # mpremote schreibt so nie direkt auf ein evtl. nicht erreichbares Laufwerk.
        tmp_path = os.path.join(_download_dir(), "saveas", os.path.basename(name))
        os.makedirs(os.path.dirname(tmp_path), exist_ok=True)
        self._run_device_cmd(
            [*tool_command("mpremote"), "connect", self._port,
             "cp", f":{self._remote_path(name)}", tmp_path],
            _done, timeout=self._transfer_timeout(name), copy_to=(tmp_path, target_path),
        )

    def _delete_file(self, name: str):
        reply = QMessageBox.question(
            self, "Löschen?",
            f'"{name}" vom Controller löschen?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        def _done(ok: bool, err: str):
            if ok:
                self.refresh(self._port)
            else:
                QMessageBox.critical(self, "Fehler", err or "Löschen fehlgeschlagen")

        self._run_device_cmd(
            [*tool_command("mpremote"), "connect", self._port,
             "rm", f":{self._remote_path(name)}"],
            _done, timeout=10,
        )

    def _visible_subdirs(self) -> list[str]:
        """Ordner im aktuell angezeigten Verzeichnis (aus der Liste gelesen)."""
        dirs = []
        for i in range(self._list.count()):
            it = self._list.item(i)
            if it.data(self._ROLE_IS_DIR):
                dirs.append(it.data(self._ROLE_NAME))
        return dirs

    def _move_file(self, name: str):
        """Verschiebt eine Datei in einen (auch neuen) Ordner – per os.rename."""
        if not self._port or not name:
            return
        ROOT = "⬆  Hauptebene (Wurzel)"
        NEW  = "➕  Neuer Ordner …"
        label_to_dir: dict[str, str] = {}
        options: list[str] = []
        if self._cwd:
            options.append(ROOT)
            label_to_dir[ROOT] = ""
        for d in self._visible_subdirs():
            lab = f"📁  {d}"
            options.append(lab)
            label_to_dir[lab] = self._remote_path(d)
        options.append(NEW)

        choice, ok = QInputDialog.getItem(
            self, "Verschieben", f'"{name}" verschieben nach:', options, 0, False
        )
        if not ok:
            return

        if choice == NEW:
            new, ok2 = QInputDialog.getText(self, "Neuer Ordner", "Name des Ordners:")
            new = new.strip().strip("/")
            if not ok2 or not new:
                return
            target_dir = f"{self._cwd}/{new}" if self._cwd else new
        else:
            target_dir = label_to_dir.get(choice, "")

        src = self._remote_path(name)
        dst = f"{target_dir}/{name}" if target_dir else name
        if src == dst:
            return

        # Zielordner ggf. anlegen, dann auf dem Controller umbenennen/verschieben.
        code = "import os\n"
        if target_dir:
            code += f"try:\n os.mkdir({target_dir!r})\nexcept OSError: pass\n"
        code += f"os.rename({src!r}, {dst!r})\n"

        def _done(ok: bool, err: str):
            if ok:
                self.refresh(self._port)
            else:
                QMessageBox.critical(
                    self, "Fehler", err or "Verschieben fehlgeschlagen"
                )

        self._run_device_cmd(
            [*tool_command("mpremote"), "connect", self._port, "exec", code],
            _done, timeout=15,
        )

    def show_folder(self, port: str, folder: str = ""):
        """Öffnet das Geräte-Panel direkt in einem bestimmten Ordner."""
        self._port = port
        self._cwd = folder or ""
        self.refresh(port)

