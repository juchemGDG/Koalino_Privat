"""Stylesheets von Koalino: globales Design (Theme-abhängig) inklusive Dialog-Design."""
from .config import THEME


# ──────────────────────────────────────────────────────────────────────────────
# Globales Stylesheet (als Funktion, damit Theme-Wechsel möglich ist)
# ──────────────────────────────────────────────────────────────────────────────
def build_global_style() -> str:
    t = THEME
    scroll = t.get("scroll", t["border"])
    from .qt_utils import tab_close_icons
    _close_n, _close_h = tab_close_icons(t["text"], "#ffffff")
    return f"""
QMainWindow, QWidget {{
    background: {t['bg_dark']};
    color: {t['text']};
    font-family: Helvetica, Arial, 'Segoe UI', 'Ubuntu', sans-serif;
    font-size: 13px;
}}
QToolTip {{
    background: {t['text']};
    color: {t['bg_dark']};
    border: none;
    border-radius: 6px;
    padding: 4px 8px;
}}
QMenuBar {{
    background: {t['bg_panel']};
    color: {t['text']};
    border-bottom: 1px solid {t['border']};
    padding: 3px 8px;
}}
QMenuBar::item {{
    padding: 5px 12px;
    margin: 0 1px;
    border-radius: 6px;
    background: transparent;
}}
QMenuBar::item:selected {{
    background: {t['selection']};
    color: {t['accent']};
}}
/* Rechtsbündiger Knopf am rechten Ende der Toolbar */
QPushButton#papToolButton {{
    background: transparent;
    color: {t['text']};
    border: 1px solid {t['border']};
    border-radius: 8px;
    padding: 5px 14px;
    margin: 2px 4px 2px 0;
    font-weight: bold;
}}
QPushButton#papToolButton:hover {{
    background: {t['accent']};
    border-color: {t['accent']};
    color: white;
}}
QMenu {{
    background: {t['bg_panel']};
    color: {t['text']};
    border: 1px solid {t['border']};
    border-radius: 10px;
    padding: 6px;
}}
QMenu::item {{
    padding: 6px 22px 6px 14px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background: {t['selection']};
    color: {t['accent']};
}}
QMenu::item:disabled {{
    color: {t['text_dim']};
}}
QMenu::separator {{
    height: 1px;
    background: {t['border']};
    margin: 4px 8px;
}}
QTabWidget::pane {{
    border: none;
    background: {t['bg_editor']};
}}
QTabBar {{
    background: {t['bg_dark']};
}}
QTabBar::tab {{
    background: transparent;
    color: {t['text_dim']};
    padding: 8px 16px;
    margin: 4px 2px 0 2px;
    border: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    min-width: 80px;
}}
QTabBar::tab:selected {{
    background: {t['bg_editor']};
    color: {t['text']};
    font-weight: bold;
    border-bottom: 2px solid {t['accent']};
}}
QTabBar::tab:hover:!selected {{
    background: {t['selection']};
    color: {t['text']};
}}
QTabBar::close-button {{
    subcontrol-position: right;
    image: url({_close_n});
    width: 20px;
    height: 20px;
    margin-left: 6px;
}}
QTabBar::close-button:hover {{
    image: url({_close_h});
}}
QToolButton#tabCloseButton {{
    image: url({_close_n});
    background: transparent;
    border: none;
    border-radius: 11px;
    padding: 1px;
    margin-left: 4px;
}}
QToolButton#tabCloseButton:hover {{
    image: url({_close_h});
    background: transparent;
}}
QSplitter::handle {{
    background: {t['border']};
}}
QSplitter::handle:hover {{
    background: {t['accent']};
}}
QToolBar {{
    background: {t['bg_panel']};
    border: none;
    border-bottom: 1px solid {t['border']};
    spacing: 6px;
    padding: 6px 10px;
}}
QToolBar::separator {{
    background: {t['border']};
    width: 1px;
    margin: 4px 6px;
}}
QToolButton {{
    background: transparent;
    color: {t['text']};
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 6px 12px;
    font-size: 13px;
}}
QToolButton:hover {{
    background: {t['selection']};
    color: {t['accent']};
}}
QToolButton:pressed, QToolButton:checked {{
    background: {t['selection']};
    border-color: {t['accent']};
    color: {t['accent']};
}}
/* Primäraktion „Starten“ – wie der Anmelden-Knopf der MINT-Checker-Seiten */
QToolButton#runButton {{
    background: {t['accent']};
    color: white;
    font-weight: bold;
    padding: 6px 16px;
}}
QToolButton#runButton:hover {{
    background: {t['accent_hover']};
    color: white;
}}
QToolButton#stopButton {{
    border: 1px solid {t['border']};
}}
QToolButton#stopButton:hover {{
    background: {t['error']};
    border-color: {t['error']};
    color: white;
}}
/* Seitenleiste: wie die dunkle Sidebar der MINT-Checker-Seiten */
QWidget#activityBar {{
    background: {t.get('sidebar', '#0f172a')};
    border-right: 1px solid {t['border']};
}}
QToolButton#activityButton {{
    background: transparent;
    border: none;
    border-radius: 10px;
    padding: 0;
}}
QToolButton#activityButton:hover {{
    background: #1e293b;
}}
QToolButton#activityButton:checked {{
    background: {t['accent']};
}}
QComboBox {{
    background: {t['bg_dark']};
    color: {t['text']};
    border: 1px solid {t['border']};
    border-radius: 8px;
    padding: 5px 10px;
}}
QComboBox:hover {{
    border-color: {t['accent']};
}}
QComboBox QAbstractItemView {{
    background: {t['bg_panel']};
    color: {t['text']};
    border: 1px solid {t['border']};
    selection-background-color: {t['selection']};
    selection-color: {t['accent']};
    outline: none;
}}
QStatusBar {{
    background: {t['bg_panel']};
    color: {t['text_dim']};
    border-top: 1px solid {t['border']};
    font-size: 11px;
    padding: 2px 8px;
}}
QStatusBar::item {{
    border: none;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {scroll};
    border-radius: 3px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: {t['text_dim']};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    height: 0;
    background: transparent;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {scroll};
    border-radius: 3px;
    min-width: 28px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {t['text_dim']};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    width: 0;
    background: transparent;
}}
""" + dialog_style()


# ──────────────────────────────────────────────────────────────────────────────
# Dialoge: einheitliche, moderne Steuerelemente (gilt in jedem QDialog)
# ──────────────────────────────────────────────────────────────────────────────
_icon_dir: str | None = None


def _dialog_icons(t: dict) -> dict[str, str]:
    """Zeichnet Haken und Pfeile für die Stylesheets und liefert die PNG-Pfade."""
    global _icon_dir
    import tempfile
    from PyQt6.QtCore import QPointF, Qt
    from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
    if _icon_dir is None:
        _icon_dir = tempfile.mkdtemp(prefix="koalino_dlg_icons_")

    def zeichne(name: str, farbe: str, punkte: list[tuple[float, float]]) -> str:
        pm = QPixmap(48, 48)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(farbe), 6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        pfad = QPainterPath(QPointF(*punkte[0]))
        for pt in punkte[1:]:
            pfad.lineTo(QPointF(*pt))
        p.drawPath(pfad)
        p.end()
        pfad_datei = f"{_icon_dir}/{name}_{farbe.lstrip('#')}.png"
        pm.save(pfad_datei)
        return pfad_datei

    dim = t["text_dim"]
    return {
        "check": zeichne("check", "#ffffff", [(12, 25), (21, 34), (37, 15)]),
        "up": zeichne("up", dim, [(14, 30), (24, 19), (34, 30)]),
        "down": zeichne("down", dim, [(14, 19), (24, 30), (34, 19)]),
    }


# Panels (keine Dialoge), die das Dialog-Design übernehmen wollen, setzen
# ``widget.setProperty("modernUi", True)``.
PANEL_SCOPE = 'QWidget[modernUi="true"]'


def _auch_fuer_panels(qss: str) -> str:
    """Jede Regel „QDialog X …“ gilt zusätzlich für „PANEL_SCOPE X …“."""
    import re

    def regel(m: re.Match) -> str:
        teile = m.group(1).split(",")
        extra = []
        for t in teile:
            sel = t.strip().splitlines()[-1].strip() if t.strip() else ""
            for wurzel in ("QDialog ", "QDialogButtonBox "):
                if sel.startswith(wurzel):
                    rest = sel[len("QDialog"):] if wurzel == "QDialog " else " " + sel
                    extra.append(PANEL_SCOPE + rest)
        if not extra:
            return m.group(0)
        return m.group(1).rstrip() + ",\n" + ",\n".join(extra) + " {"

    return re.sub(r"(?m)^([^{}]+?)\s*\{", regel, qss)


def dialog_style() -> str:
    """QSS für Dialoge (und angemeldete Panels) – Teil des globalen Stylesheets."""
    return _auch_fuer_panels(_dialog_qss())


def _dialog_qss() -> str:
    t = THEME
    ic = _dialog_icons(t)
    scroll = t.get("scroll", t["border"])
    card = t["bg_panel"]
    field = t["bg_editor"] if t["bg_editor"] != card else t["bg_dark"]
    return f"""
QDialog {{
    background: {t['bg_dark']};
}}
QDialog QLabel, QDialog QCheckBox, QDialog QRadioButton, QDialog QWidget#row {{
    background: transparent;
}}
QDialog QLabel#hint {{
    color: {t['text_dim']};
    font-size: 11px;
}}
/* ── Kopfzeile, Karten, Knopfleiste (dialog_ui.py) ─────────────────────── */
QFrame#dialogHeader {{
    background: {card};
    border-bottom: 1px solid {t['border']};
}}
QLabel#headerIcon {{
    background: {t['selection']};
    border-radius: 12px;
    font-size: 22px;
}}
QLabel#headerTitle {{
    font-size: 17px;
    font-weight: 700;
}}
QLabel#headerSubtitle {{
    color: {t['text_dim']};
}}
QFrame#card {{
    background: {card};
    border: 1px solid {t['border']};
    border-radius: 12px;
}}
QLabel#cardTitle {{
    font-size: 14px;
    font-weight: 700;
}}
QFrame#cardSeparator {{
    background: {t['border']};
    border: none;
}}
QLabel#rowTitle {{
    font-weight: 500;
}}
QLabel#pageTitle {{
    font-size: 20px;
    font-weight: 700;
}}
QFrame#buttonBar {{
    background: {card};
    border-top: 1px solid {t['border']};
}}
QDialog QScrollArea, QDialog QScrollArea > QWidget > QWidget#page {{
    background: transparent;
    border: none;
}}
/* ── Knöpfe ─────────────────────────────────────────────────────────────── */
QDialog QPushButton {{
    background: {card};
    color: {t['text']};
    border: 1px solid {t['border']};
    border-radius: 8px;
    padding: 6px 16px;
    min-height: 18px;
}}
QDialog QPushButton:hover {{
    border-color: {t['accent']};
    color: {t['accent']};
}}
QDialog QPushButton:pressed {{
    background: {t['selection']};
}}
QDialog QPushButton:disabled {{
    color: {t['text_dim']};
    background: {t['bg_mid']};
    border-color: {t['border']};
}}
/* Hauptknopf: ausdrücklich markiert (primary) oder Standardknopf einer
   Knopfleiste (OK/Ja …). Nicht jeder fokussierte „autoDefault“-Knopf. */
QDialog QPushButton[primary="true"] {{
    font-weight: 600;
}}
QDialog QPushButton[primary="true"], QDialogButtonBox QPushButton:default {{
    background: {t['accent']};
    border-color: {t['accent']};
    color: #ffffff;
}}
QDialog QPushButton[primary="true"]:hover, QDialogButtonBox QPushButton:default:hover {{
    background: {t['accent_hover']};
    border-color: {t['accent_hover']};
    color: #ffffff;
}}
QDialog QPushButton[primary="true"]:disabled {{
    background: {scroll};
    border-color: {scroll};
}}
QDialog QPushButton[iconButton="true"] {{
    padding: 4px 0;
    font-size: 15px;
}}
QDialog QPushButton[danger="true"]:hover {{
    background: {t['error']};
    border-color: {t['error']};
    color: #ffffff;
}}
/* ── Eingabefelder ──────────────────────────────────────────────────────── */
QDialog QLineEdit, QDialog QSpinBox, QDialog QDoubleSpinBox,
QDialog QPlainTextEdit, QDialog QTextEdit {{
    background: {field};
    color: {t['text']};
    border: 1px solid {t['border']};
    border-radius: 8px;
    padding: 5px 8px;
    selection-background-color: {t['accent']};
    selection-color: #ffffff;
}}
QDialog QLineEdit:focus, QDialog QSpinBox:focus, QDialog QDoubleSpinBox:focus,
QDialog QPlainTextEdit:focus, QDialog QTextEdit:focus, QDialog QComboBox:focus {{
    border: 1px solid {t['accent']};
}}
QDialog QLineEdit:disabled, QDialog QSpinBox:disabled, QDialog QDoubleSpinBox:disabled {{
    color: {t['text_dim']};
    background: {t['bg_mid']};
}}
QDialog QSpinBox, QDialog QDoubleSpinBox {{
    padding-right: 22px;
}}
QDialog QSpinBox::up-button, QDialog QDoubleSpinBox::up-button,
QDialog QSpinBox::down-button, QDialog QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    width: 20px;
    border: none;
    background: transparent;
}}
QDialog QSpinBox::up-button, QDialog QDoubleSpinBox::up-button {{
    subcontrol-position: top right;
    border-top-right-radius: 8px;
}}
QDialog QSpinBox::down-button, QDialog QDoubleSpinBox::down-button {{
    subcontrol-position: bottom right;
    border-bottom-right-radius: 8px;
}}
QDialog QSpinBox::up-button:hover, QDialog QDoubleSpinBox::up-button:hover,
QDialog QSpinBox::down-button:hover, QDialog QDoubleSpinBox::down-button:hover {{
    background: {t['selection']};
}}
QDialog QSpinBox::up-arrow, QDialog QDoubleSpinBox::up-arrow {{
    image: url({ic['up']});
    width: 10px;
    height: 10px;
}}
QDialog QSpinBox::down-arrow, QDialog QDoubleSpinBox::down-arrow {{
    image: url({ic['down']});
    width: 10px;
    height: 10px;
}}
QDialog QComboBox {{
    background: {field};
    padding: 5px 26px 5px 10px;
    min-height: 18px;
}}
QDialog QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 22px;
    border: none;
    background: transparent;
}}
QDialog QComboBox::down-arrow {{
    image: url({ic['down']});
    width: 10px;
    height: 10px;
}}
QDialog ThemedComboBox::down-arrow {{
    image: none;                 /* zeichnet ihren Pfeil selbst (qt_utils) */
}}
/* ── Haken und Optionsfelder ────────────────────────────────────────────── */
QDialog QCheckBox, QDialog QRadioButton {{
    spacing: 8px;
}}
QDialog QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border: 1.5px solid {scroll};
    border-radius: 5px;
    background: {field};
}}
QDialog QCheckBox::indicator:hover {{
    border-color: {t['accent']};
}}
QDialog QCheckBox::indicator:checked {{
    background: {t['accent']};
    border-color: {t['accent']};
    image: url({ic['check']});
}}
QDialog QCheckBox::indicator:disabled {{
    background: {t['bg_mid']};
}}
QDialog QRadioButton::indicator {{
    width: 14px;
    height: 14px;
    border-radius: 9px;
    border: 2px solid {scroll};
    background: {field};
}}
QDialog QRadioButton::indicator:hover {{
    border-color: {t['accent']};
}}
QDialog QRadioButton::indicator:checked {{
    border: 2px solid {t['accent']};
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
        stop:0 {t['accent']}, stop:0.45 {t['accent']},
        stop:0.55 {field}, stop:1 {field});
}}
/* ── Gruppen, Listen, Reiter ────────────────────────────────────────────── */
QDialog QGroupBox {{
    background: {card};
    border: 1px solid {t['border']};
    border-radius: 12px;
    margin-top: 26px;
    padding: 12px 10px 10px 10px;
}}
QDialog QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 6px;
    top: 4px;
    padding: 0 2px;
    color: {t['text']};
    font-weight: 700;
}}
QDialog QListWidget, QDialog QListView, QDialog QTreeWidget, QDialog QTreeView,
QDialog QTableWidget, QDialog QTableView {{
    background: {card};
    alternate-background-color: {t['bg_mid']};
    color: {t['text']};
    border: 1px solid {t['border']};
    border-radius: 10px;
    padding: 4px;
    outline: none;
}}
QDialog QListWidget::item, QDialog QListView::item {{
    padding: 7px 10px;
    border-radius: 6px;
}}
QDialog QListWidget::item:hover, QDialog QListView::item:hover,
QDialog QTreeView::item:hover, QDialog QTableView::item:hover {{
    background: {t['bg_mid']};
}}
QDialog QListWidget::item:selected, QDialog QListView::item:selected,
QDialog QTreeView::item:selected, QDialog QTableView::item:selected {{
    background: {t['selection']};
    color: {t['text']};
}}
QDialog QHeaderView::section {{
    background: {card};
    color: {t['text_dim']};
    border: none;
    border-bottom: 1px solid {t['border']};
    padding: 6px 8px;
    font-weight: 600;
}}
QDialog QTabWidget::pane {{
    border: none;
    background: transparent;
    top: -1px;
}}
QDialog QTabBar {{
    background: transparent;
}}
QDialog QTabBar::tab {{
    background: transparent;
    color: {t['text_dim']};
    border: none;
    border-radius: 8px;
    padding: 7px 16px;
    margin: 6px 3px 8px 0;
    min-width: 60px;
}}
QDialog QTabBar::tab:selected {{
    background: {t['accent']};
    color: #ffffff;
    font-weight: 600;
    border: none;
}}
QDialog QTabBar::tab:hover:!selected {{
    background: {t['selection']};
    color: {t['text']};
}}
QDialog QProgressBar {{
    background: {t['bg_mid']};
    border: none;
    border-radius: 6px;
    text-align: center;
    color: {t['text']};
    min-height: 12px;
}}
QDialog QProgressBar::chunk {{
    background: {t['accent']};
    border-radius: 6px;
}}
QDialog QSplitter::handle {{
    background: transparent;
}}
QDialog QSplitter::handle:hover {{
    background: {t['selection']};
}}
/* Kartenliste (z. B. kubix-Aufgaben): Zeilen als Karten */
QListWidget#kartenListe {{
    background: transparent;
    border: none;
    padding: 0;
}}
QListWidget#kartenListe::item {{
    background: {card};
    border: 1px solid {t['border']};
    border-radius: 10px;
    padding: 0;
}}
QListWidget#kartenListe::item:hover {{
    border-color: {t['accent']};
}}
QListWidget#kartenListe::item:selected {{
    background: {t['selection']};
    border: 2px solid {t['accent']};
}}
/* ── Seitenleiste (Einstellungen) ───────────────────────────────────────── */
QListWidget#navList {{
    background: {card};
    border: none;
    border-right: 1px solid {t['border']};
    border-radius: 0;
    padding: 12px 8px;
}}
QListWidget#navList::item {{
    padding: 8px 10px;
    margin: 1px 0;
    border-radius: 8px;
    color: {t['text']};
}}
QListWidget#navList::item:selected {{
    background: {t['accent']};
    color: #ffffff;
    font-weight: 600;
}}
QListWidget#navList::item:hover:!selected {{
    background: {t['selection']};
}}
"""
