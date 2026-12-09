"""Einstellungs-Dialog für Koalino."""
import os
import shutil
from dataclasses import replace
from pathlib import Path

from PyQt6.QtCore import QSize, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout,
    QLabel, QSpinBox, QDoubleSpinBox, QCheckBox, QPushButton, QFrame,
    QComboBox, QLineEdit, QFileDialog, QButtonGroup, QRadioButton, QWidget, QScrollArea,
    QGridLayout, QMessageBox, QListWidget, QListWidgetItem, QStackedWidget,
)

from . import local_data
from .app_settings import ACTIVITY_ITEMS, AppSettings
from .qt_utils import UI_FONT_PT_DEFAULT, UI_FONT_PT_RANGE
from .qt_utils import ThemedComboBox
from .dialog_ui import (
    ButtonBar, Card, SettingRow, Switch, danger, hint_label, icon_button, row_widget,
)
from .config import (
    CODE_SCHEME_LABELS, MONO_FONTS,
    detect_python_interpreters, python_version_label, python_has_tkinter,
)

# Auto-Save-Intervalle: Anzeigetext → Sekunden
_AUTOSAVE_OPTIONS = [
    ("Aus", 0),
    ("30 Sek.", 30),
    ("60 Sek.", 60),
    ("5 Min.", 300),
]


def detect_git_executables() -> list[str]:
    """Sucht mögliche Git-Executables auf dem System (dedupliziert)."""
    found: list[str] = []

    def add(path: str | None):
        if not path:
            return
        try:
            p = Path(path)
            if not p.exists():
                return
            real = str(p.resolve())
        except OSError:
            return
        if real not in found:
            found.append(real)

    add(shutil.which("git"))

    for candidate in (
        "/usr/bin/git",
        "/usr/local/bin/git",
        "/opt/homebrew/bin/git",
        "/opt/local/bin/git",
    ):
        add(candidate)

    return found


# ── Hintergrund-Thread: Python-Interpreter suchen ───────────────────────────
class _LocalSizeScanner(QThread):
    """Ermittelt die Größe der lokalen Datenablagen, ohne die UI zu blockieren."""
    sizes = pyqtSignal(dict)   # {key: bytes}

    def run(self):
        self.sizes.emit({s.key: local_data.size_of(s.path()) for s in local_data.STORES})


class _PythonScanner(QThread):
    """Sucht installierte Python-Interpreter samt Version, ohne die UI zu blockieren."""
    found = pyqtSignal(list)   # list[tuple[str, str, bool]]  (pfad, version, hat_tkinter)

    def run(self):
        results: list[tuple[str, str, bool]] = []
        for path in detect_python_interpreters():
            results.append((path, python_version_label(path), python_has_tkinter(path)))
        self.found.emit(results)


# ── Einstellungs-Dialog ──────────────────────────────────────────────────────

class SettingsDialog(QDialog):
    """Einstellungs-Popup mit Editor- und KI-Optionen."""

    def __init__(self, parent=None, settings: AppSettings | None = None):
        super().__init__(parent)
        s = settings if settings is not None else AppSettings()
        self._initial = s.copy()
        self._editor_font_init = s.editor_font
        self._code_scheme_init = s.code_scheme
        self._hidden_activity_init = set(s.hidden_activity)
        self._initial_ui_font_pt = s.ui_font_pt
        self._debug_init = (s.debug_level, s.debug_stepped, s.debug_change_hint)
        self.setWindowTitle("Einstellungen")
        self.setModal(True)
        self._build_ui(s.font_size, s.line_numbers, s.word_wrap, s.highlight_line,
                       s.autosave_secs, s.python_exec, s.scrollback,
                       s.tutor_mode, s.sketchbook, s.git_executable, s.theme,
                       s.blocks_enabled,
                       s.plot_y_mode, s.plot_y_min, s.plot_y_max,
                       s.plot_x_mode, s.plot_x_min, s.plot_x_max, s.plot_style, s.ui_font_pt,
                       s.statplot_offline)

    # Zuletzt geöffnete Seite (nur für die Laufzeit der App)
    _last_page = 0

    # ── Hilfsmethoden für den Aufbau ────────────────────────────────────
    def _add_page(self, icon: str, title: str, subtitle: str = "") -> QVBoxLayout:
        """Neue Seite (mit Scrollbereich) + Eintrag in der Seitenleiste."""
        page = QWidget()
        page.setObjectName("page")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)
        head = QLabel(title)
        head.setObjectName("pageTitle")
        lay.addWidget(head)
        if subtitle:
            sub = hint_label(subtitle)
            sub.setStyleSheet("font-size: 12px;")
            lay.addWidget(sub)
            lay.addSpacing(2)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        self._pages.addWidget(scroll)
        item = QListWidgetItem(f"{icon}   {title}")
        item.setSizeHint(QSize(0, 36))
        self._nav.addItem(item)
        self._page_layouts.append(lay)
        return lay

    @staticmethod
    def _wide_row(title: str, row, hint: QLabel | str | None = None) -> QWidget:
        """Einstellung mit breitem Steuerelement: Titel oben, Feld darunter."""
        w, lay = row_widget(QVBoxLayout)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(6)
        t = QLabel(title)
        t.setObjectName("rowTitle")
        lay.addWidget(t)
        if isinstance(row, QWidget):
            lay.addWidget(row)
        else:
            lay.addLayout(row)
        if isinstance(hint, str):
            hint = hint_label(hint)
        if hint is not None:
            lay.addWidget(hint)
        return w

    @staticmethod
    def _switch(checked: bool, tooltip: str = "") -> Switch:
        sw = Switch(checked)
        if tooltip:
            sw.setToolTip(tooltip)
        return sw

    def _build_ui(
        self,
        font_size: int,
        line_numbers: bool,
        word_wrap: bool,
        highlight_line: bool,
        autosave_secs: int,
        python_exec: str,
        scrollback: int,
        tutor_mode: str = "none",
        sketchbook_dir: str = "",
        git_exec: str = "",
        theme: str = "modern_dark",
        blocks_enabled: bool = True,
        plot_y_mode: str = "auto",
        plot_y_min: float = 0.0,
        plot_y_max: float = 100.0,
        plot_x_mode: str = "sliding",
        plot_x_min: int = 0,
        plot_x_max: int = 500,
        plot_style: str = "line",
        ui_font_pt: int = UI_FONT_PT_DEFAULT,
        statplot_offline: bool = False,
    ):
        # Aufbau: Seitenleiste | Seiten (je mit Scrollbereich), darunter feste Knopfleiste.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        outer.addLayout(body, 1)

        self._nav = QListWidget()
        self._nav.setObjectName("navList")
        self._nav.setFixedWidth(210)
        self._nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body.addWidget(self._nav)

        self._pages = QStackedWidget()
        body.addWidget(self._pages, 1)
        self._page_layouts: list[QVBoxLayout] = []
        self._nav.currentRowChanged.connect(self._pages.setCurrentIndex)

        # ── Seite: Editor ────────────────────────────────────────────────
        page = self._add_page("✏️", "Editor", "Wie der Code im Editor aussieht und sich verhält.")

        card = Card("Anzeige")
        self._chk_lineno = self._switch(line_numbers)
        card.add(SettingRow("Zeilennummern anzeigen", self._chk_lineno))
        card.add_separator()
        self._chk_wrap = self._switch(word_wrap)
        card.add(SettingRow("Zeilenumbruch", self._chk_wrap,
                            "Lange Zeilen werden umgebrochen statt seitlich zu scrollen."))
        card.add_separator()
        self._chk_hl = self._switch(highlight_line)
        card.add(SettingRow("Aktuelle Zeile hervorheben", self._chk_hl))
        card.add_separator()
        self._chk_live = self._switch(
            self._initial.live_check,
            "Unterstreicht z. B. fehlende Doppelpunkte, offene Klammern oder falsche\n"
            "Einrückung rot, bevor das Programm gestartet wird. Die Erklärung steht\n"
            "unten in der Statusleiste und erscheint, wenn man mit der Maus auf die Zeile zeigt.")
        card.add(SettingRow("Syntaxfehler schon beim Tippen markieren", self._chk_live,
                            "Fehlende Doppelpunkte, offene Klammern usw. werden sofort rot "
                            "unterstrichen."))
        page.addWidget(card)

        card = Card("Speichern")
        self._combo_as = ThemedComboBox()
        self._combo_as.setFixedWidth(130)
        self._combo_as.setMaxVisibleItems(6)
        for label, secs in _AUTOSAVE_OPTIONS:
            self._combo_as.addItem(label, secs)
        idx = next((i for i, (_, s) in enumerate(_AUTOSAVE_OPTIONS) if s == autosave_secs), 0)
        self._combo_as.setCurrentIndex(idx)
        card.add(SettingRow("Auto-Speichern", self._combo_as,
                            "Speichert geänderte Dateien automatisch im gewählten Abstand."))
        page.addWidget(card)
        page.addStretch(1)

        # ── Seite: Design ────────────────────────────────────────────────
        page = self._add_page("🎨", "Design", "Farben und Schriften der Oberfläche.")

        card = Card("Farben")
        self._combo_theme = ThemedComboBox()
        self._combo_theme.setMinimumWidth(230)
        self._combo_theme.setMaxVisibleItems(8)
        self._combo_theme.addItem("Modern Hell", "modern_light")
        self._combo_theme.addItem("Modern Dunkel", "modern_dark")
        self._combo_theme.addItem("Klassisch Hell", "classic_light")
        self._combo_theme.addItem("Schwarz-Weiß (hoher Kontrast)", "contrast")
        self._combo_theme.setCurrentIndex(max(0, self._combo_theme.findData(theme)))
        card.add(SettingRow("Design", self._combo_theme))
        card.add_separator()
        self._combo_scheme = ThemedComboBox()
        self._combo_scheme.setMinimumWidth(230)
        self._combo_scheme.setMaxVisibleItems(8)
        for key, label in CODE_SCHEME_LABELS.items():
            self._combo_scheme.addItem(label, key)
        self._combo_scheme.setCurrentIndex(
            max(0, self._combo_scheme.findData(self._code_scheme_init)))
        self._combo_scheme.setToolTip(
            "Farben des Code-Editors, unabhängig vom Design der Oberfläche.")
        card.add(SettingRow("Code-Farben", self._combo_scheme,
                            "Unabhängig vom Design der Oberfläche."))
        page.addWidget(card)

        card = Card("Schrift")
        self._combo_font = ThemedComboBox()
        self._combo_font.setMinimumWidth(230)
        for key, (label, _family) in MONO_FONTS.items():
            self._combo_font.addItem(label, key)
        self._combo_font.setCurrentIndex(max(0, self._combo_font.findData(self._editor_font_init)))
        self._combo_font.setToolTip("Schriftart für Editor und Konsole. Fehlt eine Schrift auf dem "
                                    "Rechner, nimmt Qt automatisch die nächste.")
        card.add(SettingRow("Schriftart (Editor und Konsole)", self._combo_font))
        card.add_separator()
        self._spin = QSpinBox()
        self._spin.setRange(8, 32)
        self._spin.setValue(font_size)
        self._spin.setSuffix(" pt")
        self._spin.setFixedWidth(96)
        card.add(SettingRow("Schriftgröße (Editor und Konsole)", self._spin))
        card.add_separator()
        self._spin_ui_font = QSpinBox()
        self._spin_ui_font.setRange(*UI_FONT_PT_RANGE)
        self._spin_ui_font.setValue(ui_font_pt)
        self._spin_ui_font.setSuffix(" pt")
        self._spin_ui_font.setFixedWidth(96)
        card.add(SettingRow("Schriftgröße (Oberfläche)", self._spin_ui_font,
                            "Menüs, Leisten und Panels. Wirkt nach einem Neustart."))
        page.addWidget(card)
        page.addStretch(1)

        # ── Seite: Funktionen ────────────────────────────────────────────
        page = self._add_page("🧩", "Funktionen", "Zusatzfunktionen ein- und ausblenden.")

        card = Card()
        self._chk_blocks = self._switch(
            blocks_enabled,
            "Blendet das Menü „Blöcke“ und „Als Blöcke öffnen“ ein. "
            "Blockbasiertes Programmieren mit Umwandlung in Python/MicroPython.")
        card.add(SettingRow("Block-Editor", self._chk_blocks,
                            "Menü „Blöcke“ und „Als Blöcke öffnen“: Programmieren mit Blöcken."))
        card.add_separator()
        self._chk_statplot_offline = self._switch(
            statplot_offline,
            "Die Datenauswertung (StatPlot) lädt dann nie statplot.mint-checker.de, "
            "sondern nur die in Koalino enthaltene Kopie. Kein Kontakt zum Server, "
            "dafür kommen Verbesserungen erst mit dem nächsten Koalino-Update.")
        card.add(SettingRow("Datenauswertung immer offline", self._chk_statplot_offline,
                            "Standard: online zuerst, ohne Netz automatisch die mitgelieferte "
                            "Kopie. Wirkt beim nächsten Öffnen der Datenauswertung."))
        page.addWidget(card)

        card = Card("Seitenleiste")
        card.add(hint_label("Welche Schnellstart-Knöpfe sollen links in der Seitenleiste "
                            "erscheinen? Hilfe und Einstellungen sind immer da."))
        grid_ab = QGridLayout()
        grid_ab.setHorizontalSpacing(16)
        grid_ab.setVerticalSpacing(10)
        self._chk_activity: dict[str, QCheckBox] = {}
        for i, (key, label) in enumerate(ACTIVITY_ITEMS):
            chk = QCheckBox(label)
            chk.setChecked(key not in self._hidden_activity_init)
            self._chk_activity[key] = chk
            grid_ab.addWidget(chk, i // 2, i % 2)
        card.add(grid_ab)
        page.addWidget(card)
        page.addStretch(1)

        # ── Seite: Fehlersuche ───────────────────────────────────────────
        page = self._add_page("🐞", "Fehlersuche", "Hilfen beim Debuggen und Code-Generator.")
        dbg_level, dbg_stepped, dbg_change = self._debug_init

        card = Card()
        self._combo_dbg_level = ThemedComboBox()
        self._combo_dbg_level.setMinimumWidth(240)
        self._combo_dbg_level.addItem("Klasse 8/9 (ohne main())", "kl89")
        self._combo_dbg_level.addItem("Klasse 10/KS (mit main(), IBD)", "kl10")
        self._combo_dbg_level.setCurrentIndex(max(0, self._combo_dbg_level.findData(dbg_level)))
        self._combo_dbg_level.setToolTip(
            "Wie der Code-Generator Programme aufbaut. Die Fehlersuche (Konsole, "
            "Fehlerprotokoll, Hilfe) folgt immer dem Cheatsheet Klasse 8/9.")
        card.add(SettingRow("Code-Generator (Stufe)", self._combo_dbg_level,
                            "Wie der Code-Generator Programme aufbaut."))
        card.add_separator()
        self._chk_dbg_stepped = self._switch(dbg_stepped)
        card.add(SettingRow("Fehlerhilfe in Stufen", self._chk_dbg_stepped,
                            "Fall → Wo suche ich? → Verdächtige"))
        card.add_separator()
        self._chk_dbg_change = self._switch(dbg_change)
        card.add(SettingRow("Änderungen seit dem letzten Lauf zeigen", self._chk_dbg_change,
                            "Beim Start erscheint, wie viele Stellen geändert wurden."))
        page.addWidget(card)
        page.addStretch(1)

        # ── Seite: Python ────────────────────────────────────────────────
        page = self._add_page("🐍", "Python", "Mit welchem Python Koalino deine Programme startet.")

        card = Card()
        py_row = QHBoxLayout()
        py_row.setSpacing(6)
        self._combo_py = ThemedComboBox()
        self._combo_py.setEditable(True)
        self._combo_py.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._combo_py.lineEdit().setPlaceholderText("(automatisch erkannt)")
        self._combo_py.setMinimumWidth(280)
        self._combo_py.setCurrentText(python_exec)
        self._combo_py.lineEdit().setCursorPosition(0)
        py_row.addWidget(self._combo_py, stretch=1)
        self._btn_scan_py = icon_button("↻", "Erneut nach Python-Interpretern suchen")
        self._btn_scan_py.clicked.connect(self._scan_python_interpreters)
        py_row.addWidget(self._btn_scan_py)
        btn_browse = icon_button("…", "Python-Programm auswählen")
        btn_browse.clicked.connect(self._browse_python)
        py_row.addWidget(btn_browse)
        # Versions-Anzeige des aktuell gewählten Interpreters
        self._lbl_py_version = hint_label("")
        card.add(self._wide_row("Python-Interpreter", py_row, self._lbl_py_version))
        self._py_versions: dict[str, str] = {}   # pfad → version-label
        self._py_has_tk: dict[str, bool] = {}    # pfad → tkinter verfügbar
        self._py_scanner: _PythonScanner | None = None
        self._combo_py.currentTextChanged.connect(self._update_py_version_label)
        page.addWidget(card)

        card = Card("Ausgabe")
        self._spin_sb = QSpinBox()
        self._spin_sb.setRange(500, 50000)
        self._spin_sb.setSingleStep(1000)
        self._spin_sb.setValue(scrollback)
        self._spin_sb.setSuffix(" Zeilen")
        self._spin_sb.setFixedWidth(140)
        card.add(SettingRow("Scrollback-Puffer", self._spin_sb,
                            "So viele Zeilen behält die Konsole."))
        page.addWidget(card)
        page.addStretch(1)

        # Beim Öffnen automatisch im Hintergrund nach Interpretern suchen
        self._scan_python_interpreters()

        # ── Seite: Serial Plotter ────────────────────────────────────────
        page = self._add_page("📈", "Serial Plotter",
                              "Standardwerte – im Plotter selbst jederzeit live umstellbar.")

        card = Card("Hochachse (Y)")
        self._combo_plot_y = ThemedComboBox()
        self._combo_plot_y.setMinimumWidth(210)
        self._combo_plot_y.addItem("Automatisch (gleitend)", "auto")
        self._combo_plot_y.addItem("Feste Grenzen (Min/Max)", "fixed")
        self._combo_plot_y.setCurrentIndex(max(0, self._combo_plot_y.findData(plot_y_mode)))
        card.add(SettingRow("Bereich", self._combo_plot_y))
        self._spin_plot_ymin = QDoubleSpinBox()
        self._spin_plot_ymin.setRange(-1_000_000_000, 1_000_000_000)
        self._spin_plot_ymin.setDecimals(2)
        self._spin_plot_ymin.setFixedWidth(120)
        self._spin_plot_ymin.setValue(plot_y_min)
        self._spin_plot_ymax = QDoubleSpinBox()
        self._spin_plot_ymax.setRange(-1_000_000_000, 1_000_000_000)
        self._spin_plot_ymax.setDecimals(2)
        self._spin_plot_ymax.setFixedWidth(120)
        self._spin_plot_ymax.setValue(plot_y_max)
        card.add(SettingRow("Min / Max", self._range_widget(self._spin_plot_ymin,
                                                            self._spin_plot_ymax)))
        page.addWidget(card)

        card = Card("Rechtsachse (X)")
        self._combo_plot_x = ThemedComboBox()
        self._combo_plot_x.setMinimumWidth(210)
        self._combo_plot_x.addItem("Gleitend (letzte Werte)", "sliding")
        self._combo_plot_x.addItem("Fester Bereich (Sweep)", "sweep")
        self._combo_plot_x.addItem("X-Y (Kennlinie)", "xy")
        self._combo_plot_x.setCurrentIndex(max(0, self._combo_plot_x.findData(plot_x_mode)))
        card.add(SettingRow("Bereich", self._combo_plot_x))
        self._spin_plot_xmin = QSpinBox()
        self._spin_plot_xmin.setRange(0, 100_000_000)
        self._spin_plot_xmin.setFixedWidth(120)
        self._spin_plot_xmin.setValue(plot_x_min)
        self._spin_plot_xmax = QSpinBox()
        self._spin_plot_xmax.setRange(0, 100_000_000)
        self._spin_plot_xmax.setFixedWidth(120)
        self._spin_plot_xmax.setValue(plot_x_max)
        card.add(SettingRow("Min / Max", self._range_widget(self._spin_plot_xmin,
                                                            self._spin_plot_xmax)))
        page.addWidget(card)

        card = Card()
        self._combo_plot_style = ThemedComboBox()
        self._combo_plot_style.setMinimumWidth(210)
        self._combo_plot_style.addItem("Linie (Punkte verbunden)", "line")
        self._combo_plot_style.addItem("Streuplot (nur Punkte)", "scatter")
        self._combo_plot_style.setCurrentIndex(max(0, self._combo_plot_style.findData(plot_style)))
        card.add(SettingRow("Darstellung", self._combo_plot_style))
        page.addWidget(card)
        page.addStretch(1)

        self._combo_plot_y.currentIndexChanged.connect(self._on_plot_axis_changed)
        self._combo_plot_x.currentIndexChanged.connect(self._on_plot_axis_changed)
        self._on_plot_axis_changed()

        # ── Seite: Dateien ───────────────────────────────────────────────
        page = self._add_page("📁", "Dateien & Git", "Wo deine Projekte liegen.")

        card = Card()
        sb_row = QHBoxLayout()
        sb_row.setSpacing(6)
        self._edit_sketchbook = QLineEdit()
        self._edit_sketchbook.setPlaceholderText("(optional)")
        self._edit_sketchbook.setText(sketchbook_dir)
        sb_row.addWidget(self._edit_sketchbook, 1)
        btn_sketchbook = icon_button("…", "Ordner auswählen")
        btn_sketchbook.clicked.connect(self._browse_sketchbook)
        sb_row.addWidget(btn_sketchbook)
        card.add(self._wide_row("Sketchbook-Ordner", sb_row))
        card.add_separator()

        git_row = QHBoxLayout()
        git_row.setSpacing(6)
        self._combo_git = ThemedComboBox()
        self._combo_git.setEditable(True)
        self._combo_git.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._combo_git.lineEdit().setPlaceholderText("(automatisch erkannt)")
        self._combo_git.setMinimumWidth(280)
        self._combo_git.setCurrentText(git_exec)
        self._combo_git.lineEdit().setCursorPosition(0)
        for path in detect_git_executables():
            self._combo_git.addItem(path)
        if git_exec and self._combo_git.findText(git_exec) < 0:
            self._combo_git.addItem(git_exec)
        git_row.addWidget(self._combo_git, 1)
        btn_git = icon_button("…", "Git-Programm auswählen")
        btn_git.clicked.connect(self._browse_git)
        git_row.addWidget(btn_git)
        card.add(self._wide_row("Git-Programm", git_row,
                                "Leer lassen = automatisch „git“ aus PATH verwenden."))
        page.addWidget(card)
        page.addStretch(1)

        # ── Seite: Chatbot ───────────────────────────────────────────────
        page = self._add_page("💬", "Chatbot", "Welcher Chatbot neben dem Editor erscheint.")

        card = Card()
        # Radiobuttons: genau ein Chatbot (oder keiner). Ein gespeicherter Wert aus
        # der Zeit des Ollama-Tutors (bis 1.14) fällt auf „kein Chatbot“ zurück.
        self._tutor_group = QButtonGroup(self)
        self._tutor_radios: dict[str, QRadioButton] = {}
        options = (("none", "Kein Chatbot", ""),
                   ("aischat", "ais.chat", "Der Chatbot der Schule"),
                   ("fobizz", "fobizz.com", "KI-Werkzeuge von fobizz"))
        for i, (key, label, hint) in enumerate(options):
            if i:
                card.add_separator()
            rb = QRadioButton(label)
            self._tutor_group.addButton(rb)
            self._tutor_radios[key] = rb
            row = QVBoxLayout()
            row.setSpacing(1)
            row.addWidget(rb)
            if hint:
                h = hint_label(hint)
                h.setContentsMargins(26, 0, 0, 0)
                row.addWidget(h)
            card.add(row)
        self._tutor_radios.get(tutor_mode, self._tutor_radios["none"]).setChecked(True)
        page.addWidget(card)
        page.addStretch(1)

        # ── Seite: Lokale Daten ──────────────────────────────────────────
        # Was Koalino im Benutzerprofil ablegt, mit Größe und Löschknopf
        # (docs/datenschutz.md). Größen im Hintergrund, der Dialog wartet nicht.
        page = self._add_page("🔒", "Lokale Daten",
                              "Koalino speichert diese Daten nur auf diesem Rechner im "
                              "Benutzerprofil. Sie werden nie gesendet.")
        card = Card()
        self._local_size_labels: dict[str, QLabel] = {}
        for row, store in enumerate(local_data.STORES):
            if row:
                card.add_separator()
            size = QLabel("…")
            size.setObjectName("hint")
            size.setMinimumWidth(70)
            size.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            btn = danger(QPushButton("Löschen …"))
            btn.setAutoDefault(False)
            btn.setToolTip(store.hint)
            btn.clicked.connect(lambda _=False, s=store: self._clear_local_store(s))
            ctl, ctl_lay = row_widget()
            ctl_lay.setSpacing(12)
            ctl_lay.addWidget(size)
            ctl_lay.addWidget(btn)
            r = SettingRow(store.label, ctl, store.hint)
            card.add(r)
            self._local_size_labels[store.key] = size
        page.addWidget(card)
        page.addStretch(1)
        self._size_scanner = _LocalSizeScanner()
        self._size_scanner.sizes.connect(self._on_local_sizes)
        self._size_scanner.start()

        # ── Knöpfe (fest unten, immer sichtbar) ──────────────────────────
        bar = ButtonBar()
        bar.add_button("Abbrechen", self.reject)
        bar.add_button("Übernehmen", self.accept, is_primary=True)
        outer.addWidget(bar)

        self._nav.setCurrentRow(min(SettingsDialog._last_page, self._nav.count() - 1))

        # Größe an den Bildschirm koppeln, damit nie etwas abgeschnitten wird.
        self.setMinimumSize(760, 480)
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail_h = screen.availableGeometry().height()
            self.setMaximumHeight(int(avail_h * 0.92))
            self.resize(880, min(640, int(avail_h * 0.85)))

    @staticmethod
    def _range_widget(lo: QWidget, hi: QWidget) -> QWidget:
        w, lay = row_widget()
        lay.setSpacing(8)
        lay.addWidget(lo)
        bis = QLabel("bis")
        bis.setObjectName("hint")
        lay.addWidget(bis)
        lay.addWidget(hi)
        return w

    def done(self, result: int):
        if self._py_scanner and self._py_scanner.isRunning():
            self._py_scanner.wait(1500)
        if self._size_scanner.isRunning():
            self._size_scanner.wait(1500)
        SettingsDialog._last_page = max(0, self._nav.currentRow())
        super().done(result)

    # ── Lokale Daten ─────────────────────────────────────────────────────────
    def _on_local_sizes(self, sizes: dict):
        for key, n in sizes.items():
            lbl = self._local_size_labels.get(key)
            if lbl is not None:
                lbl.setText(local_data.format_size(n))

    def _clear_local_store(self, store):
        answer = QMessageBox.question(
            self, f"{store.label} löschen",
            f"{store.hint}\n\n{store.label} jetzt löschen? Das lässt sich nicht rückgängig machen.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        store.clear()
        lbl = self._local_size_labels.get(store.key)
        if lbl is not None:
            lbl.setText(local_data.format_size(local_data.size_of(store.path())))

    # ── Hilfsmethoden ───────────────────────────────────────────────────────

    def _browse_python(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Python-Interpreter wählen",
            "/usr/bin",
            "Ausführbare Dateien (*python* *python3*);; Alle Dateien (*)",
        )
        if path:
            self._combo_py.setCurrentText(path)
            self._combo_py.lineEdit().setCursorPosition(0)

    # ── Python-Interpreter automatisch suchen ────────────────────────────────
    def _scan_python_interpreters(self):
        if self._py_scanner and self._py_scanner.isRunning():
            return
        self._btn_scan_py.setEnabled(False)
        self._btn_scan_py.setText("…")
        self._py_scanner = _PythonScanner()
        self._py_scanner.found.connect(self._on_python_found)
        self._py_scanner.start()

    def _on_python_found(self, results: list):
        self._btn_scan_py.setEnabled(True)
        self._btn_scan_py.setText("↻")
        current = self._combo_py.currentText().strip()
        self._py_versions = {}
        self._py_has_tk = {}
        for path, ver, tk in results:
            self._py_versions[path] = ver
            self._py_has_tk[path] = tk
            try:
                real = os.path.realpath(path)
            except OSError:
                real = ""
            if real:
                self._py_versions.setdefault(real, ver)
                self._py_has_tk.setdefault(real, tk)
        self._combo_py.blockSignals(True)
        self._combo_py.clear()
        for path, ver, has_tk in results:
            self._combo_py.addItem(path)
            idx = self._combo_py.count() - 1
            tip = ver
            if ver and not has_tk:
                tip = f"{ver} – ohne tkinter"
            if tip:
                self._combo_py.setItemData(idx, tip, Qt.ItemDataRole.ToolTipRole)
        # Vorherige Auswahl beibehalten; bei leerer Auswahl den bevorzugten
        # ersten Treffer setzen (durch detect_python_interpreters priorisiert).
        selected = ""
        valid_current = False
        if current:
            for path, _ver, _tk in results:
                if current == path:
                    valid_current = True
                    break
                if os.path.exists(current) and os.path.exists(path):
                    try:
                        if os.path.realpath(current) == os.path.realpath(path):
                            valid_current = True
                            break
                    except OSError:
                        pass

        if valid_current:
            selected = current
            self._combo_py.setCurrentText(current)
        elif results:
            selected = results[0][0]
            self._combo_py.setCurrentText(selected)
        self._combo_py.lineEdit().setCursorPosition(0)
        self._combo_py.blockSignals(False)
        self._update_py_version_label(selected)

    def _update_py_version_label(self, text: str):
        path = (text or "").strip()
        if not path:
            n = len(self._py_versions)
            self._lbl_py_version.setText(
                f"Automatisch erkannt – {n} Interpreter gefunden"
                if n else "Automatisch (kein Interpreter gefunden)"
            )
            return
        key = path
        if path not in self._py_versions and os.path.exists(path):
            key = os.path.realpath(path)
        ver = self._py_versions.get(key, "")
        if ver and key in self._py_has_tk and not self._py_has_tk[key]:
            self._lbl_py_version.setText(
                f"{ver}  ·  ⚠ tkinter fehlt (z. B. 'brew install python-tk')"
            )
        else:
            self._lbl_py_version.setText(ver or "")

    def _browse_sketchbook(self):
        folder = QFileDialog.getExistingDirectory(
            self,
            "Sketchbook-Ordner wählen",
            self._edit_sketchbook.text().strip() or "/home",
        )
        if folder:
            self._edit_sketchbook.setText(folder)

    def _browse_git(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Git-Programm wählen",
            "/usr/bin",
            "Ausführbare Dateien (*git*);; Alle Dateien (*)",
        )
        if path:
            self._combo_git.setCurrentText(path)
            self._combo_git.lineEdit().setCursorPosition(0)

    def _on_plot_axis_changed(self, *_):
        y_fixed = self._combo_plot_y.currentData() == "fixed"
        self._spin_plot_ymin.setEnabled(y_fixed)
        self._spin_plot_ymax.setEnabled(y_fixed)
        x_sweep = self._combo_plot_x.currentData() == "sweep"
        self._spin_plot_xmin.setEnabled(x_sweep)
        self._spin_plot_xmax.setEnabled(x_sweep)

    def result_settings(self) -> AppSettings:
        """Kopie der übergebenen Einstellungen mit den im Dialog gewählten Werten.

        Nicht im Dialog bearbeitbare Felder (z. B. das Git-Repository) bleiben unverändert.
        """
        return replace(
            self._initial,
            font_size=self.font_size,
            line_numbers=self.line_numbers,
            word_wrap=self.word_wrap,
            highlight_line=self.highlight_line,
            live_check=self._chk_live.isChecked(),
            autosave_secs=self.autosave_secs,
            python_exec=self.python_exec,
            scrollback=self.scrollback_lines,
            editor_font=self.editor_font,
            blocks_enabled=self.blocks_enabled,
            statplot_offline=self.statplot_offline,
            hidden_activity=set(self.hidden_activity),
            tutor_mode=self.tutor_mode,
            sketchbook=self.sketchbook_dir,
            git_executable=self.git_exec,
            theme=self.theme,
            code_scheme=self.code_scheme,
            ui_font_pt=self.ui_font_pt,
            plot_y_mode=self.plot_y_mode,
            plot_y_min=self.plot_y_min,
            plot_y_max=self.plot_y_max,
            plot_x_mode=self.plot_x_mode,
            plot_x_min=self.plot_x_min,
            plot_x_max=self.plot_x_max,
            plot_style=self.plot_style,
            debug_level=self.debug_level,
            debug_stepped=self.debug_stepped,
            debug_change_hint=self.debug_change_hint,
        )

    # ── Properties ──────────────────────────────────────────────────────────

    @property
    def ui_font_pt(self) -> int:
        return self._spin_ui_font.value()

    @property
    def font_size(self) -> int:
        return self._spin.value()

    @property
    def line_numbers(self) -> bool:
        return self._chk_lineno.isChecked()

    @property
    def word_wrap(self) -> bool:
        return self._chk_wrap.isChecked()

    @property
    def highlight_line(self) -> bool:
        return self._chk_hl.isChecked()

    @property
    def hidden_activity(self) -> set:
        return {k for k, chk in self._chk_activity.items() if not chk.isChecked()}

    @property
    def statplot_offline(self) -> bool:
        return self._chk_statplot_offline.isChecked()

    @property
    def blocks_enabled(self) -> bool:
        return self._chk_blocks.isChecked()

    @property
    def editor_font(self) -> str:
        return self._combo_font.currentData()

    @property
    def debug_level(self) -> str:
        return self._combo_dbg_level.currentData()

    @property
    def debug_stepped(self) -> bool:
        return self._chk_dbg_stepped.isChecked()

    @property
    def debug_change_hint(self) -> bool:
        return self._chk_dbg_change.isChecked()

    @property
    def autosave_secs(self) -> int:
        return self._combo_as.currentData()

    @property
    def python_exec(self) -> str:
        return self._combo_py.currentText().strip()

    @property
    def scrollback_lines(self) -> int:
        return self._spin_sb.value()

    @property
    def theme(self) -> str:
        return self._combo_theme.currentData()

    @property
    def code_scheme(self) -> str:
        return self._combo_scheme.currentData()

    @property
    def tutor_mode(self) -> str:
        for key, rb in self._tutor_radios.items():
            if rb.isChecked():
                return key
        return "none"

    @property
    def sketchbook_dir(self) -> str:
        return self._edit_sketchbook.text().strip()

    @property
    def git_exec(self) -> str:
        return self._combo_git.currentText().strip()

    @property
    def plot_y_mode(self) -> str:
        return self._combo_plot_y.currentData()

    @property
    def plot_y_min(self) -> float:
        return self._spin_plot_ymin.value()

    @property
    def plot_y_max(self) -> float:
        return self._spin_plot_ymax.value()

    @property
    def plot_x_mode(self) -> str:
        return self._combo_plot_x.currentData()

    @property
    def plot_x_min(self) -> int:
        return self._spin_plot_xmin.value()

    @property
    def plot_x_max(self) -> int:
        return self._spin_plot_xmax.value()

    @property
    def plot_style(self) -> str:
        return self._combo_plot_style.currentData()
