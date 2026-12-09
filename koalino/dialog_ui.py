"""Bausteine für ein einheitliches, modernes Dialog-Design.

Das Aussehen der Steuerelemente (Knöpfe, Eingabefelder, Haken, Listen …) kommt aus
``styles.dialog_style()`` und gilt app-weit in jedem ``QDialog``. Hier liegen die
wiederverwendbaren Bausteine für den Aufbau:

* ``DialogHeader`` – Kopfzeile mit Symbol, Titel und Untertitel
* ``Card`` – helle/abgesetzte Karte mit optionaler Überschrift
* ``SettingRow`` – Zeile „Titel + Erklärung links, Steuerelement rechts“
* ``Switch`` – Schiebeschalter (eine ``QCheckBox`` mit gleicher Schnittstelle)
* ``ButtonBar`` – feste Knopfleiste unten (Primärknopf rechts)
* ``hint_label`` / ``primary`` / ``danger`` – kleine Helfer
"""
from __future__ import annotations

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, pyqtProperty
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from .config import THEME


def _set_prop(widget: QWidget, name: str, value) -> QWidget:
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    return widget


def primary(button: QPushButton) -> QPushButton:
    """Hebt einen Knopf als Hauptaktion hervor (Akzentfarbe)."""
    return _set_prop(button, "primary", True)


def danger(button: QPushButton) -> QPushButton:
    """Knopf für eine zerstörende Aktion (rot beim Darüberfahren)."""
    return _set_prop(button, "danger", True)


def icon_button(text: str, tooltip: str = "", width: int = 36) -> QPushButton:
    """Kleiner quadratischer Knopf mit einem Zeichen (z. B. „…“ oder „↻“)."""
    btn = QPushButton(text)
    btn.setFixedWidth(width)
    btn.setAutoDefault(False)
    if tooltip:
        btn.setToolTip(tooltip)
    return _set_prop(btn, "iconButton", True)


def row_widget(layout_cls=QHBoxLayout) -> tuple[QWidget, "QHBoxLayout"]:
    """Durchsichtiger Container (ohne eigenen Hintergrund) samt Layout."""
    w = QWidget()
    w.setObjectName("row")
    lay = layout_cls(w)
    lay.setContentsMargins(0, 0, 0, 0)
    return w, lay


def hint_label(text: str, wrap: bool = True) -> QLabel:
    """Kleiner, gedimmter Erklärtext."""
    lbl = QLabel(text)
    lbl.setObjectName("hint")
    lbl.setWordWrap(wrap)
    return lbl


class DialogHeader(QFrame):
    """Kopfzeile: rundes Symbol, fetter Titel, gedimmter Untertitel."""

    def __init__(self, icon: str, title: str, subtitle: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("dialogHeader")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(14)
        self.icon = QLabel(icon)
        self.icon.setObjectName("headerIcon")
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon.setFixedSize(44, 44)
        lay.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        texte = QVBoxLayout()
        texte.setSpacing(2)
        self.title = QLabel(title)
        self.title.setObjectName("headerTitle")
        texte.addWidget(self.title)
        self.subtitle = QLabel(subtitle)
        self.subtitle.setObjectName("headerSubtitle")
        self.subtitle.setWordWrap(True)
        self.subtitle.setVisible(bool(subtitle))
        texte.addWidget(self.subtitle)
        lay.addLayout(texte, 1)
        self.trailing = QHBoxLayout()           # Platz für Knöpfe/Suchfeld rechts
        self.trailing.setSpacing(8)
        lay.addLayout(self.trailing)

    def set_subtitle(self, text: str):
        self.subtitle.setText(text)
        self.subtitle.setVisible(bool(text))


class Card(QFrame):
    """Abgesetzte Karte. ``body`` ist das Layout für den Inhalt."""

    def __init__(self, title: str = "", parent=None, spacing: int = 10):
        super().__init__(parent)
        self.setObjectName("card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(spacing)
        if title:
            t = QLabel(title)
            t.setObjectName("cardTitle")
            outer.addWidget(t)
        self.body = outer

    def add(self, widget_or_layout, stretch: int = 0):
        if isinstance(widget_or_layout, QWidget):
            self.body.addWidget(widget_or_layout, stretch)
        else:
            self.body.addLayout(widget_or_layout, stretch)
        return widget_or_layout

    def add_separator(self):
        sep = QFrame()
        sep.setObjectName("cardSeparator")
        sep.setFixedHeight(1)
        self.body.addWidget(sep)


class SettingRow(QWidget):
    """Eine Einstellung: Titel (+ Erklärung) links, Steuerelement rechts."""

    def __init__(self, title: str, control: QWidget | None = None, hint: str = "",
                 parent=None):
        super().__init__(parent)
        self.setObjectName("row")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(16)
        texte = QVBoxLayout()
        texte.setSpacing(1)
        self.title = QLabel(title)
        self.title.setObjectName("rowTitle")
        self.title.setWordWrap(True)
        texte.addWidget(self.title)
        self.hint = None
        if hint:
            self.hint = hint_label(hint)
            texte.addWidget(self.hint)
        lay.addLayout(texte, 1)
        if control is not None:
            lay.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
            if control.toolTip() and not self.toolTip():
                self.setToolTip(control.toolTip())
        self.control = control


class Switch(QCheckBox):
    """Schiebeschalter. Verhält sich wie eine QCheckBox (isChecked, toggled …)."""

    _W, _H = 40, 22

    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._pos = 1.0 if checked else 0.0
        self.setChecked(checked)
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animiere)

    def sizeHint(self) -> QSize:
        return QSize(self._W + 4, self._H + 4)

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def _get_knob(self) -> float:
        return self._pos

    def _set_knob(self, v: float):
        self._pos = v
        self.update()

    knob = pyqtProperty(float, _get_knob, _set_knob)

    def setChecked(self, on: bool):          # ohne Animation (z. B. beim Aufbau)
        super().setChecked(on)
        self._pos = 1.0 if on else 0.0
        self.update()

    def _animiere(self, on: bool):
        if not self.isVisible():
            self._pos = 1.0 if on else 0.0
            return
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def paintEvent(self, _e):
        t = THEME
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(2, (self.height() - self._H) / 2, self._W, self._H)
        aus, an = QColor(t.get("scroll", t["border"])), QColor(t["accent"])
        farbe = QColor(
            int(aus.red() + (an.red() - aus.red()) * self._pos),
            int(aus.green() + (an.green() - aus.green()) * self._pos),
            int(aus.blue() + (an.blue() - aus.blue()) * self._pos),
        )
        if not self.isEnabled():
            farbe.setAlpha(110)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(farbe)
        p.drawRoundedRect(r, self._H / 2, self._H / 2)
        d = self._H - 6
        x = r.left() + 3 + (self._W - d - 6) * self._pos
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawEllipse(QRectF(x, r.top() + 4, d, d))
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QRectF(x, r.top() + 3, d, d))
        if self.hasFocus():
            p.setPen(QColor(t["accent"]))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(-1.5, -1.5, 1.5, 1.5), self._H / 2 + 1.5, self._H / 2 + 1.5)
        p.end()


class ButtonBar(QFrame):
    """Feste Knopfleiste unten. ``left`` nimmt zusätzliche Elemente links auf."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("buttonBar")
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(20, 12, 20, 14)
        self.row.setSpacing(8)
        self.left = QHBoxLayout()
        self.left.setSpacing(8)
        self.row.addLayout(self.left)
        self.row.addStretch(1)
        self.right = QHBoxLayout()
        self.right.setSpacing(8)
        self.row.addLayout(self.right)

    def add_button(self, text: str, slot=None, *, is_primary: bool = False,
                   left: bool = False) -> QPushButton:
        btn = QPushButton(text)
        btn.setAutoDefault(False)
        if is_primary:
            primary(btn)
            btn.setDefault(True)
        if slot is not None:
            btn.clicked.connect(slot)
        (self.left if left else self.right).addWidget(btn)
        return btn
