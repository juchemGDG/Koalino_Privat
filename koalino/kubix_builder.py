"""Aufgaben-Builder für kubix: Welt per Drag & Drop bauen, Ziel und Arbeitsblatt-Texte
festlegen, als Aufgabendatei (``*.kubix.json``) speichern.

Die Datei lädt das Schülerprogramm mit ``aufgabe("name.kubix.json")``. Gerechnet
(Musterlösung testen, Vorschaubild, Vorlage + Arbeitsblatt) wird nicht hier,
sondern in kubix selbst – über die Kommandozeile (siehe ``kubix_aufgaben``).

Oben: reines Datenmodell (``Entwurf``), ohne Qt testbar. Unten: der Dialog.
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import tempfile
import threading

FORMAT = "kubix-aufgabe"
VERSION = 1
ENDUNG = ".kubix.json"

# Farben der Oberseiten wie in kubix/render.py
MATERIALIEN = {
    "gras": (106, 176, 76), "erde": (139, 99, 66), "stein": (128, 132, 140),
    "sand": (224, 208, 152), "holz": (176, 132, 78), "ziegel": (184, 86, 68),
    "schnee": (242, 246, 252), "gold": (244, 204, 64), "wasser": (74, 134, 214),
}
RICHTUNGEN = ["norden", "osten", "sueden", "westen"]     # rechts drehen = +1
SCHRITT = {"norden": (0, -1), "osten": (1, 0), "sueden": (0, 1), "westen": (-1, 0)}
BAUSTEINE = [("schleife", "eine Schleife (for / while)"),
             ("bedingung", "eine Bedingung (if / while)"),
             ("funktion", "eine eigene Funktion (def)")]
ZIELARTEN = {
    "steht_auf": "Kubi steht auf einem Feld",
    "material": "Oberster Block eines Feldes ist aus …",
    "bloecke": "Auf einem Feld liegen n Blöcke",
    "sagt": "Kubi sagt am Ende …",
    "blickrichtung": "Kubi schaut am Ende nach …",
}
FELDZIELE = ("steht_auf", "material", "bloecke")
GROESSE_MAX = 20            # mehr passt im Builder nicht sinnvoll auf den Bildschirm


def schluessel_aus(titel: str) -> str:
    """Wie in kubix: „Über den Fluss“ → „ueber_den_fluss“."""
    t = (titel or "").lower()
    for alt, neu in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        t = t.replace(alt, neu)
    t = re.sub(r"[^a-z0-9]+", "_", t).strip("_")[:40].strip("_")
    return t or "eigene_aufgabe"


def ziel_text(z: dict) -> str:
    """Kurzbeschreibung eines Ziels für Listen."""
    art = z.get("art")
    if art == "steht_auf":
        t = f"Kubi steht auf Feld ({z['x']}|{z['y']})"
    elif art == "material":
        t = f"Oberster Block auf ({z['x']}|{z['y']}) ist „{z['material']}“"
    elif art == "bloecke":
        t = f"Auf ({z['x']}|{z['y']}) liegen {z['anzahl']} Blöcke"
    elif art == "sagt":
        t = f"Kubi sagt am Ende „{z['text']}“"
    elif art == "blickrichtung":
        t = f"Kubi schaut am Ende nach {z['richtung']}"
    else:
        t = f"? {art}"
    if z.get("meldung"):
        t += "   💬"
    return t


class Entwurf:
    """Eine Aufgabe im Bau. ``spalten[x][y]`` ist der Turm auf Feld (x|y), unten der Boden."""

    def __init__(self, breite: int = 8, tiefe: int = 5, max_hoehe: int = 6):
        self.breite, self.tiefe, self.max_hoehe = breite, tiefe, max_hoehe
        self.spalten = [[["gras"] for _ in range(tiefe)] for _ in range(breite)]
        self.figur = {"x": 0, "y": 0, "richtung": "osten"}
        self.ziele: list[dict] = []
        self.titel = self.konzept = self.text = self.loesung = ""
        self.tipps: list[str] = []
        self.verlangt: list[str] = []

    # ---- Welt ------------------------------------------------------------
    def im_raster(self, x: int, y: int) -> bool:
        return 0 <= x < self.breite and 0 <= y < self.tiefe

    def bloecke(self, x: int, y: int) -> int:
        return len(self.spalten[x][y]) - 1

    def lege(self, x: int, y: int, material: str) -> bool:
        """Block oben drauf. False, wenn der Turm schon die Höchsthöhe hat."""
        if len(self.spalten[x][y]) >= self.max_hoehe:
            return False
        self.spalten[x][y].append(material)
        return True

    def setze_boden(self, x: int, y: int, material: str) -> bool:
        if self.spalten[x][y][0] == material:
            return False
        self.spalten[x][y][0] = material
        return True

    def nimm(self, x: int, y: int) -> bool:
        """Obersten Block weg; liegt nur noch Boden da, wird er wieder Gras."""
        stapel = self.spalten[x][y]
        if len(stapel) > 1:
            stapel.pop()
            return True
        if stapel[0] != "gras":
            stapel[0] = "gras"
            return True
        return False

    def setze_figur(self, x: int, y: int) -> bool:
        if (self.figur["x"], self.figur["y"]) == (x, y):
            return False
        self.figur["x"], self.figur["y"] = x, y
        return True

    def drehe_figur(self):
        i = RICHTUNGEN.index(self.figur["richtung"])
        self.figur["richtung"] = RICHTUNGEN[(i + 1) % 4]

    def groesse(self, breite: int, tiefe: int, max_hoehe: int):
        """Größe ändern; was außerhalb liegt, fällt weg (auch Ziele dort)."""
        neu = [[["gras"] for _ in range(tiefe)] for _ in range(breite)]
        for x in range(min(breite, self.breite)):
            for y in range(min(tiefe, self.tiefe)):
                neu[x][y] = list(self.spalten[x][y][:max_hoehe])
        self.breite, self.tiefe, self.max_hoehe, self.spalten = breite, tiefe, max_hoehe, neu
        self.figur["x"] = min(self.figur["x"], breite - 1)
        self.figur["y"] = min(self.figur["y"], tiefe - 1)
        self.ziele = [z for z in self.ziele
                      if z["art"] not in FELDZIELE or self.im_raster(z["x"], z["y"])]
        for z in self.ziele:
            if z["art"] == "bloecke":
                z["anzahl"] = min(z["anzahl"], max_hoehe - 1)

    # ---- Ziele -----------------------------------------------------------
    def ziele_auf(self, x: int, y: int) -> list[dict]:
        return [z for z in self.ziele if z["art"] in FELDZIELE and (z["x"], z["y"]) == (x, y)]

    def setze_ziel(self, ziel: dict):
        """Ziel hinzufügen; ein gleichartiges Ziel auf demselben Feld (bzw. das einzige
        „sagt“/„blickrichtung“) wird ersetzt statt verdoppelt. „steht_auf“ gibt es nur einmal."""
        def gleich(z):
            if z["art"] != ziel["art"]:
                return False
            if ziel["art"] in ("material", "bloecke"):
                return (z["x"], z["y"]) == (ziel["x"], ziel["y"])
            return True
        for i, z in enumerate(self.ziele):
            if gleich(z):
                self.ziele[i] = ziel
                return
        self.ziele.append(ziel)

    def entferne_ziele_auf(self, x: int, y: int):
        self.ziele = [z for z in self.ziele if z not in self.ziele_auf(x, y)]

    # ---- Speichern -------------------------------------------------------
    def maengel(self) -> list[str]:
        """Was vor dem Speichern noch fehlt (kubix prüft beim Laden genauer)."""
        m = []
        if not self.titel.strip():
            m.append("Die Aufgabe braucht einen Titel (Reiter „Aufgabe“).")
        if not self.ziele:
            m.append("Die Aufgabe braucht mindestens ein Ziel.")
        return m

    def als_daten(self) -> dict:
        return {
            "format": FORMAT, "version": VERSION,
            "titel": self.titel.strip(), "schluessel": schluessel_aus(self.titel),
            "konzept": self.konzept.strip(), "text": self.text.strip(),
            "loesung": self.loesung.rstrip() + "\n" if self.loesung.strip() else "",
            "tipps": [t.strip() for t in self.tipps if t.strip()],
            "verlangt": [b for b, _ in BAUSTEINE if b in self.verlangt],
            "welt": {"breite": self.breite, "tiefe": self.tiefe, "max_hoehe": self.max_hoehe,
                     "spalten": copy.deepcopy(self.spalten)},
            "figur": dict(self.figur),
            "ziele": copy.deepcopy(self.ziele),
        }

    def vorschau_daten(self) -> dict:
        """Wie ``als_daten``, aber immer ladbar (für das Vorschaubild)."""
        d = self.als_daten()
        d["titel"] = d["titel"] or "Vorschau"
        d["ziele"] = [{"art": "blickrichtung", "richtung": "osten"}]
        return d

    @classmethod
    def aus_daten(cls, d: dict) -> "Entwurf":
        if not isinstance(d, dict) or d.get("format") != FORMAT:
            raise ValueError("Das ist keine kubix-Aufgabendatei.")
        if d.get("version") != VERSION:
            raise ValueError(f"Unbekannte Version {d.get('version')!r} der Aufgabendatei.")
        w = d["welt"]
        e = cls(int(w["breite"]), int(w["tiefe"]), int(w.get("max_hoehe", 6)))
        spalten = w["spalten"]
        if len(spalten) != e.breite or any(len(s) != e.tiefe for s in spalten):
            raise ValueError("Die Welt in der Datei hat nicht die angegebene Größe.")
        e.spalten = [[[m if m in MATERIALIEN else "stein" for m in (stapel or ["gras"])]
                      for stapel in spalte] for spalte in spalten]
        f = d.get("figur", {})
        e.figur = {"x": int(f.get("x", 0)), "y": int(f.get("y", 0)),
                   "richtung": f.get("richtung", "osten")}
        if e.figur["richtung"] not in RICHTUNGEN:
            e.figur["richtung"] = "osten"
        e.ziele = [dict(z) for z in d.get("ziele", []) if z.get("art") in ZIELARTEN]
        e.titel, e.konzept = d.get("titel", ""), d.get("konzept", "")
        e.text, e.loesung = d.get("text", ""), d.get("loesung", "")
        e.tipps, e.verlangt = list(d.get("tipps", [])), list(d.get("verlangt", []))
        return e

    def speichere(self, pfad: str):
        tmp = pfad + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.als_daten(), f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, pfad)

    @classmethod
    def lade(cls, pfad: str) -> "Entwurf":
        with open(pfad, encoding="utf-8") as f:
            return cls.aus_daten(json.load(f))


def dateiname_fuer(titel: str) -> str:
    return schluessel_aus(titel) + ENDUNG


# ===========================================================================
# Oberfläche

try:
    from PyQt6.QtCore import QMimeData, QObject, QPoint, QPointF, QRectF, Qt, QTimer, pyqtSignal
    from PyQt6.QtGui import (
        QColor, QDrag, QFont, QIcon, QKeySequence, QPainter, QPen, QPixmap,
        QPolygonF, QShortcut,
    )
    from PyQt6.QtWidgets import (
        QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
        QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
        QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
        QSizePolicy, QSpinBox, QSplitter, QTabWidget, QToolButton, QVBoxLayout, QWidget,
    )
    from .dialog_ui import ButtonBar, Card, danger, hint_label, icon_button, primary
except ImportError:      # Datenmodell bleibt ohne Qt testbar
    QDialog = None

MIME = "application/x-kubix-werkzeug"
ABBAUEN, KUBI, ZIEL = "abbauen", "kubi", "ziel"


if QDialog is not None:

    def _farbe(material: str) -> QColor:
        return QColor(*MATERIALIEN.get(material, (200, 0, 200)))

    def _symbol(werkzeug: str, groesse: int = 28) -> QIcon:
        pm = QPixmap(groesse, groesse)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(3, 3, groesse - 6, groesse - 6)
        if werkzeug in MATERIALIEN:
            p.setPen(QPen(QColor(60, 60, 60), 1))
            p.setBrush(_farbe(werkzeug))
            p.drawRoundedRect(r, 4, 4)
        else:
            schrift = QFont()
            schrift.setPointSize(int(groesse * 0.55))
            p.setFont(schrift)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter,
                       {ABBAUEN: "⛏", KUBI: "🤖", ZIEL: "🎯"}[werkzeug])
        p.end()
        return QIcon(pm)

    class _WerkzeugKnopf(QToolButton):
        """Werkzeug der Palette: anklicken = auswählen, ziehen = auf ein Feld fallen lassen."""

        def __init__(self, werkzeug: str, text: str, parent=None):
            super().__init__(parent)
            self.werkzeug = werkzeug
            self.setText(text)
            self.setIcon(_symbol(werkzeug))
            self.setCheckable(True)
            self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self._start = None

        def mousePressEvent(self, e):
            if e.button() == Qt.MouseButton.LeftButton:
                self._start = e.position().toPoint()
            super().mousePressEvent(e)

        def mouseMoveEvent(self, e):
            if self._start is not None and (e.position().toPoint() - self._start).manhattanLength() > 8:
                self._start = None
                self.setDown(False)
                self.click()                         # gezogenes Werkzeug ist danach ausgewählt
                drag = QDrag(self)
                mime = QMimeData()
                mime.setData(MIME, self.werkzeug.encode())
                drag.setMimeData(mime)
                drag.setPixmap(self.icon().pixmap(28, 28))
                drag.exec(Qt.DropAction.CopyAction)
                return
            super().mouseMoveEvent(e)

    class RasterWidget(QWidget):
        """Die Welt von oben. Links: Werkzeug anwenden (auch mit gedrückter Maus über
        mehrere Felder), rechts: obersten Block wegnehmen. Werkzeuge lassen sich aus
        der Palette auf ein Feld ziehen."""

        geaendert = pyqtSignal()
        vor_aenderung = pyqtSignal()               # für „Rückgängig“
        feld_info = pyqtSignal(str)
        ziel_menue = pyqtSignal(int, int, QPoint)

        RAND = 26

        def __init__(self, entwurf: Entwurf, parent=None):
            super().__init__(parent)
            self.entwurf = entwurf
            self.werkzeug = "stein"
            self.als_boden = False
            self._gezogen: set = set()
            self._kubi_klick = False
            self.setMouseTracking(True)
            self.setAcceptDrops(True)
            self.setMinimumSize(320, 240)

        # ---- Geometrie ----
        def _zelle(self) -> float:
            e = self.entwurf
            return max(14.0, min(64.0, (self.width() - self.RAND - 8) / e.breite,
                                 (self.height() - self.RAND - 8) / e.tiefe))

        def _feld(self, pos) -> tuple[int, int] | None:
            z = self._zelle()
            x = int((pos.x() - self.RAND) // z)
            y = int((pos.y() - self.RAND) // z)
            return (x, y) if pos.x() >= self.RAND and pos.y() >= self.RAND and \
                self.entwurf.im_raster(x, y) else None

        # ---- Zeichnen ----
        def paintEvent(self, _e):
            e, z, r0 = self.entwurf, self._zelle(), self.RAND
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.fillRect(self.rect(), self.palette().window())
            schrift = p.font()
            schrift.setPointSizeF(max(7.0, z * 0.28))
            p.setFont(schrift)
            text_farbe = self.palette().windowText().color()
            for x in range(e.breite):
                p.setPen(text_farbe)
                p.drawText(QRectF(r0 + x * z, 0, z, r0 - 4),
                           Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignBottom, str(x))
            for y in range(e.tiefe):
                p.setPen(text_farbe)
                p.drawText(QRectF(0, r0 + y * z, r0 - 6, z),
                           Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(y))
            for x in range(e.breite):
                for y in range(e.tiefe):
                    stapel = e.spalten[x][y]
                    rect = QRectF(r0 + x * z, r0 + y * z, z, z)
                    p.setPen(QPen(QColor(0, 0, 0, 70), 1))
                    p.setBrush(_farbe(stapel[0]))
                    p.drawRect(rect)
                    if len(stapel) > 1:                  # Blöcke: kleineres Quadrat, je höher desto dunkler
                        inner = rect.adjusted(z * 0.14, z * 0.14, -z * 0.14, -z * 0.14)
                        farbe = _farbe(stapel[-1]).darker(100 + 8 * (len(stapel) - 2))
                        p.setPen(QPen(QColor(0, 0, 0, 120), 1.2))
                        p.setBrush(farbe)
                        p.drawRoundedRect(inner, 3, 3)
                        p.setPen(QColor(0, 0, 0) if farbe.lightness() > 120 else QColor(255, 255, 255))
                        p.drawText(inner, Qt.AlignmentFlag.AlignCenter, str(len(stapel) - 1))
                    if e.ziele_auf(x, y):
                        p.setPen(QPen(QColor(220, 30, 60), max(2.0, z * 0.07), Qt.PenStyle.DashLine))
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.drawRect(rect.adjusted(2, 2, -2, -2))
            self._zeichne_kubi(p, z, r0)
            p.end()

        def _zeichne_kubi(self, p, z, r0):
            f = self.entwurf.figur
            cx, cy = r0 + (f["x"] + 0.5) * z, r0 + (f["y"] + 0.5) * z
            rad = z * 0.3
            dx, dy = SCHRITT[f["richtung"]]
            p.setPen(QPen(QColor(30, 30, 40), 1.5))
            p.setBrush(QColor(70, 90, 200))
            p.drawEllipse(QRectF(cx - rad, cy - rad, 2 * rad, 2 * rad))
            spitze = (cx + dx * rad * 1.55, cy + dy * rad * 1.55)
            quer = (-dy * rad * 0.6, dx * rad * 0.6)
            basis = (cx + dx * rad * 0.7, cy + dy * rad * 0.7)
            p.setBrush(QColor(255, 255, 255))
            p.drawPolygon(QPolygonF([
                QPointF(*spitze),
                QPointF(basis[0] + quer[0], basis[1] + quer[1]),
                QPointF(basis[0] - quer[0], basis[1] - quer[1]),
            ]))

        # ---- Bearbeiten ----
        def anwenden(self, werkzeug: str, x: int, y: int, rechts: bool = False,
                     ziehen: bool = False, pos: QPoint | None = None):
            e = self.entwurf
            if werkzeug == ZIEL and not rechts:
                self.ziel_menue.emit(x, y, pos or self.mapToGlobal(QPoint(0, 0)))
                return
            if not ziehen:                        # ein Rückgängig-Schritt pro Mausstrich
                self.vor_aenderung.emit()
            if rechts or werkzeug == ABBAUEN:
                ok = e.nimm(x, y)
            elif werkzeug == KUBI:
                ok = e.setze_figur(x, y)
            elif self.als_boden:
                ok = e.setze_boden(x, y, werkzeug)
            else:
                ok = e.lege(x, y, werkzeug)
                if not ok and not ziehen:
                    self.feld_info.emit(f"Feld ({x}|{y}) ist schon so hoch wie erlaubt "
                                        f"(max. Höhe {e.max_hoehe} – oben einstellbar).")
            if ok:
                self.geaendert.emit()
                self.update()

        def mousePressEvent(self, ev):
            feld = self._feld(ev.position())
            if feld is None:
                return
            rechts = ev.button() == Qt.MouseButton.RightButton
            f = self.entwurf.figur
            if not rechts and self.werkzeug == KUBI and feld == (f["x"], f["y"]):
                self._kubi_klick = True          # Klick auf Kubi = drehen (beim Loslassen)
                return
            self._gezogen = {feld}
            self.anwenden(self.werkzeug, *feld, rechts=rechts,
                          pos=self.mapToGlobal(ev.position().toPoint()))

        def mouseMoveEvent(self, ev):
            feld = self._feld(ev.position())
            self._info(feld)
            knoepfe = ev.buttons()
            if feld is None or not (knoepfe & (Qt.MouseButton.LeftButton | Qt.MouseButton.RightButton)):
                return
            rechts = bool(knoepfe & Qt.MouseButton.RightButton)
            if self.werkzeug == ZIEL and not rechts:
                return
            if self._kubi_klick:
                self._kubi_klick = False         # doch gezogen: Kubi verschieben
                self.vor_aenderung.emit()
                f = self.entwurf.figur
                self._gezogen = {(f["x"], f["y"])}
            if feld not in self._gezogen:
                self._gezogen.add(feld)
                self.anwenden(self.werkzeug, *feld, rechts=rechts, ziehen=True)

        def mouseReleaseEvent(self, ev):
            if self._kubi_klick:
                self._kubi_klick = False
                self.vor_aenderung.emit()
                self.entwurf.drehe_figur()
                self.geaendert.emit()
                self.update()
            self._gezogen = set()

        def _info(self, feld):
            if feld is None:
                self.feld_info.emit("")
                return
            x, y = feld
            e = self.entwurf
            stapel = e.spalten[x][y]
            t = f"Feld ({x}|{y}): Boden {stapel[0]}"
            if len(stapel) > 1:
                t += f", {len(stapel) - 1} Block/Blöcke: {', '.join(stapel[1:])}"
            if (e.figur["x"], e.figur["y"]) == feld:
                t += f"  ·  Kubi schaut nach {e.figur['richtung']}"
            ziele = e.ziele_auf(x, y)
            if ziele:
                t += "  ·  🎯 " + "; ".join(ziel_text(z) for z in ziele)
            self.feld_info.emit(t)

        def leaveEvent(self, _e):
            self.feld_info.emit("")

        def dragEnterEvent(self, ev):
            if ev.mimeData().hasFormat(MIME):
                ev.acceptProposedAction()

        def dragMoveEvent(self, ev):
            if ev.mimeData().hasFormat(MIME) and self._feld(ev.position()) is not None:
                ev.acceptProposedAction()
            else:
                ev.ignore()

        def dropEvent(self, ev):
            feld = self._feld(ev.position())
            if feld is None or not ev.mimeData().hasFormat(MIME):
                return
            werkzeug = bytes(ev.mimeData().data(MIME)).decode()
            ev.acceptProposedAction()
            self.anwenden(werkzeug, *feld, pos=self.mapToGlobal(ev.position().toPoint()))

    class ZielDialog(QDialog):
        """Ein Ziel anlegen oder ändern."""

        def __init__(self, entwurf: Entwurf, ziel: dict | None = None, parent=None):
            super().__init__(parent)
            self.setWindowTitle("Ziel")
            self._e = entwurf
            z = dict(ziel or {"art": "sagt", "text": ""})
            self.setMinimumWidth(440)
            lay = QFormLayout(self)
            lay.setContentsMargins(22, 20, 22, 16)
            lay.setSpacing(10)
            lay.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            self._art = QComboBox()
            for art, text in ZIELARTEN.items():
                self._art.addItem(text, art)
            self._art.setCurrentIndex(list(ZIELARTEN).index(z["art"]))
            lay.addRow("Art:", self._art)
            self._x = QSpinBox()
            self._x.setRange(0, entwurf.breite - 1)
            self._y = QSpinBox()
            self._y.setRange(0, entwurf.tiefe - 1)
            self._x.setValue(z.get("x", entwurf.figur["x"]))
            self._y.setValue(z.get("y", entwurf.figur["y"]))
            feld = QHBoxLayout()
            feld.addWidget(QLabel("x"))
            feld.addWidget(self._x)
            feld.addWidget(QLabel("y"))
            feld.addWidget(self._y)
            self._feld = QWidget()
            self._feld.setLayout(feld)
            feld.setContentsMargins(0, 0, 0, 0)
            lay.addRow("Feld:", self._feld)
            self._material = QComboBox()
            self._material.addItems(list(MATERIALIEN))
            self._material.setCurrentText(z.get("material", "holz"))
            lay.addRow("Material:", self._material)
            self._anzahl = QSpinBox()
            self._anzahl.setRange(0, entwurf.max_hoehe - 1)
            self._anzahl.setValue(z.get("anzahl", 1))
            lay.addRow("Anzahl Blöcke:", self._anzahl)
            self._text = QLineEdit(z.get("text", ""))
            lay.addRow("Text:", self._text)
            self._richtung = QComboBox()
            self._richtung.addItems(RICHTUNGEN)
            self._richtung.setCurrentText(z.get("richtung", "osten"))
            lay.addRow("Richtung:", self._richtung)
            self._meldung = QLineEdit(z.get("meldung", ""))
            self._meldung.setPlaceholderText("leer = Standard-Hinweis von kubix")
            lay.addRow("Eigener Hinweis:", self._meldung)
            tasten = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                      QDialogButtonBox.StandardButton.Cancel)
            tasten.button(QDialogButtonBox.StandardButton.Ok).setText("Übernehmen")
            tasten.button(QDialogButtonBox.StandardButton.Cancel).setText("Abbrechen")
            tasten.accepted.connect(self.accept)
            tasten.rejected.connect(self.reject)
            lay.addRow(tasten)
            self._lay = lay
            self._art.currentIndexChanged.connect(self._sichtbar)
            self._sichtbar()

        def _sichtbar(self):
            art = self._art.currentData()
            for w, arten in ((self._feld, FELDZIELE), (self._material, ("material",)),
                             (self._anzahl, ("bloecke",)), (self._text, ("sagt",)),
                             (self._richtung, ("blickrichtung",))):
                self._lay.setRowVisible(w, art in arten)

        def ziel(self) -> dict:
            art = self._art.currentData()
            z = {"art": art}
            if art in FELDZIELE:
                z["x"], z["y"] = self._x.value(), self._y.value()
            if art == "material":
                z["material"] = self._material.currentText()
            elif art == "bloecke":
                z["anzahl"] = self._anzahl.value()
            elif art == "sagt":
                z["text"] = self._text.text()
            elif art == "blickrichtung":
                z["richtung"] = self._richtung.currentText()
            if self._meldung.text().strip():
                z["meldung"] = self._meldung.text().strip()
            return z

    class _Bote(QObject):
        bild = pyqtSignal(int, bool, object)
        test = pyqtSignal(bool, object)

    class KubixBuilderDialog(QDialog):
        """Fenster zum Bauen einer kubix-Aufgabe.

        ``python``: Interpreter, in dem kubix installiert ist. ``ordner``: Vorschlag
        zum Speichern. ``installiere(upgrade)``: öffnet die pip-Installation von kubix.
        ``exportiert(py, md)`` meldet Vorlage und Arbeitsblatt zum Öffnen im Editor.
        """

        exportiert = pyqtSignal(str, str)

        def __init__(self, python: str, ordner: str, installiere=None, parent=None):
            super().__init__(parent)
            self.setWindowTitle("kubix – Aufgabe erstellen")
            self.resize(1180, 760)
            self._python, self._ordner, self._installiere = python, ordner, installiere
            self._e = Entwurf()
            self._pfad: str | None = None
            self._geaendert = False
            self._rueck: list[dict] = []
            self._tmp = tempfile.mkdtemp(prefix="kubix_builder_")
            self._bild_nr = 0
            self._bote = _Bote(self)
            self._bote.bild.connect(self._bild_fertig)
            self._bote.test.connect(self._test_fertig)
            self._bild_timer = QTimer(self)
            self._bild_timer.setSingleShot(True)
            self._bild_timer.setInterval(500)
            self._bild_timer.timeout.connect(self._bild_anfordern)
            self._kubix_hinweis_gezeigt = False

            lay = QVBoxLayout(self)
            lay.setContentsMargins(0, 8, 0, 0)
            lay.setSpacing(0)
            self._tabs = QTabWidget()
            self._tabs.addTab(self._baue_welt_tab(), "1 · Welt bauen")
            self._tabs.addTab(self._baue_aufgabe_tab(), "2 · Aufgabe beschreiben")
            lay.addWidget(self._tabs, 1)
            lay.addWidget(self._baue_knopfleiste())
            QShortcut(QKeySequence.StandardKey.Undo, self, activated=self._rueckgaengig)
            QShortcut(QKeySequence.StandardKey.Save, self, activated=self._speichern)
            self._alles_anzeigen()

        # ------------------------------------------------------------------
        # Aufbau
        def _baue_welt_tab(self) -> QWidget:
            tab = QWidget()
            lay = QHBoxLayout(tab)
            lay.setContentsMargins(16, 8, 16, 12)
            lay.setSpacing(14)

            # Palette
            links = QVBoxLayout()
            links.setSpacing(10)
            gruppe = Card("Werkzeuge", spacing=2)
            gruppe.setFixedWidth(230)
            g = gruppe.body
            self._werkzeuge = QButtonGroup(self)
            self._werkzeuge.setExclusive(True)
            eintraege = [(m, m.capitalize()) for m in MATERIALIEN] + [
                (ABBAUEN, "Abbauen"), (KUBI, "Kubi (Klick: drehen)"), (ZIEL, "Ziel-Feld")]
            for i, (wz, text) in enumerate(eintraege):
                if wz == ABBAUEN:
                    g.addSpacing(6)
                knopf = _WerkzeugKnopf(wz, text)
                self._werkzeuge.addButton(knopf, i)
                g.addWidget(knopf)
                if wz == "stein":
                    knopf.setChecked(True)
            self._werkzeuge.buttonClicked.connect(self._werkzeug_gewaehlt)
            self._als_boden = QCheckBox("als Boden setzen\n(statt Block stapeln)")
            self._als_boden.setToolTip("Für Wasser, goldene Zielfelder, Sand- oder Schneeflächen.")
            self._als_boden.toggled.connect(lambda an: setattr(self._raster, "als_boden", an))
            g.addSpacing(6)
            g.addWidget(self._als_boden)
            links.addWidget(gruppe)
            hilfe = hint_label(
                "Links klicken oder ziehen: anwenden<br>"
                "Rechtsklick: obersten Block weg<br>"
                "Werkzeug aufs Feld ziehen: Drag &amp; Drop<br>"
                "⌘Z / Strg+Z: rückgängig")
            hilfe.setFixedWidth(230)
            links.addWidget(hilfe)
            links.addStretch(1)
            lay.addLayout(links)

            # Mitte: Größe + Raster
            mitte = QVBoxLayout()
            mitte.setContentsMargins(0, 0, 8, 0)
            zeile = QHBoxLayout()
            zeile.setSpacing(8)
            self._breite, self._tiefe, self._hoehe = QSpinBox(), QSpinBox(), QSpinBox()
            for spin, text, bis in ((self._breite, "Breite (x)", GROESSE_MAX),
                                    (self._tiefe, "Tiefe (y)", GROESSE_MAX),
                                    (self._hoehe, "max. Höhe", 12)):
                spin.setRange(2, bis)
                zeile.addWidget(QLabel(text))
                zeile.addWidget(spin)
                zeile.addSpacing(6)
                spin.valueChanged.connect(self._groesse_geaendert)
            self._hoehe.setToolTip("Höchste Turmhöhe inklusive Boden (kubix: max_hoehe).")
            zeile.addStretch(1)
            alles = danger(QPushButton("Alles leeren"))
            alles.setAutoDefault(False)
            alles.clicked.connect(self._leeren)
            zeile.addWidget(alles)
            mitte.addLayout(zeile)
            self._raster = RasterWidget(self._e)
            self._raster.vor_aenderung.connect(self._merke)
            self._raster.geaendert.connect(self._welt_geaendert)
            self._raster.feld_info.connect(lambda t: self._info.setText(t))
            self._raster.ziel_menue.connect(self._ziel_menue)
            mitte.addWidget(self._raster, 1)
            self._info = hint_label("")
            self._info.setMinimumHeight(20)
            mitte.addWidget(self._info)
            notiz = hint_label("Ansicht von oben: norden ↑, osten →, sueden ↓, westen ←. "
                               "Im kubix-Fenster ist die Welt gedreht (norden = rechts oben).")
            mitte.addWidget(notiz)

            # Rechts: Vorschau
            vorschau = Card("So sieht es in kubix aus")
            rechts = vorschau.body
            self._bild = QLabel("Vorschau wird erstellt …")
            self._bild.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._bild.setMinimumSize(320, 260)
            self._bild.setWordWrap(True)
            self._bild.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            rechts.addWidget(self._bild, 1)
            self._kubix_knopf = QPushButton("kubix installieren / aktualisieren …")
            self._kubix_knopf.setVisible(False)
            self._kubix_knopf.clicked.connect(lambda: self._installiere and self._installiere(True))
            rechts.addWidget(self._kubix_knopf)

            mitte_w, rechts_w = QWidget(), vorschau
            mitte_w.setLayout(mitte)
            split = QSplitter(Qt.Orientation.Horizontal)
            split.setHandleWidth(10)
            split.setObjectName("unsichtbar")
            split.addWidget(mitte_w)
            split.addWidget(rechts_w)
            split.setStretchFactor(0, 3)
            split.setStretchFactor(1, 2)
            lay.addWidget(split, 1)
            return tab

        def _baue_aufgabe_tab(self) -> QWidget:
            tab = QWidget()
            lay = QHBoxLayout(tab)
            lay.setContentsMargins(16, 8, 16, 12)
            lay.setSpacing(14)
            links_karte = Card("Arbeitsblatt")
            links = QFormLayout()
            links.setSpacing(10)
            links.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            links.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
            links_karte.add(links)
            self._titel = QLineEdit()
            self._titel.setPlaceholderText("z. B. Über den Fluss")
            self._titel.textChanged.connect(self._texte_geaendert)
            links.addRow("Titel:", self._titel)
            self._konzept = QLineEdit()
            self._konzept.setPlaceholderText("z. B. Schleife (for) – erscheint auf dem Arbeitsblatt")
            self._konzept.textChanged.connect(self._texte_geaendert)
            links.addRow("Baustein:", self._konzept)
            self._text = QPlainTextEdit()
            self._text.setPlaceholderText(
                "Auftrag für die Schülerinnen und Schüler (Markdown).\n\n"
                "Kubi steht am linken Rand. Bring Kubi auf das **goldene Feld**.\n\n"
                "Codebeispiele mit ```python … ```")
            self._text.textChanged.connect(self._texte_geaendert)
            links.addRow("Auftrag:", self._text)
            self._tipps = QPlainTextEdit()
            self._tipps.setPlaceholderText("Ein Tipp pro Zeile. pruefe() zeigt bei einem Fehlversuch den ersten.")
            self._tipps.setMaximumHeight(90)
            self._tipps.textChanged.connect(self._texte_geaendert)
            links.addRow("Tipps:", self._tipps)
            verlangt = QVBoxLayout()
            verlangt.setSpacing(6)
            self._verlangt = {}
            for b, text in BAUSTEINE:
                cb = QCheckBox(text)
                cb.toggled.connect(self._texte_geaendert)
                self._verlangt[b] = cb
                verlangt.addWidget(cb)
            links.addRow("Programm muss\nenthalten:", verlangt)

            rechts = QVBoxLayout()
            rechts.setSpacing(14)
            ziele = Card("🎯  Ziel – alles muss am Ende erfüllt sein")
            zl = ziele.body
            self._ziele = QListWidget()
            self._ziele.itemDoubleClicked.connect(lambda _i: self._ziel_bearbeiten())
            zl.addWidget(self._ziele)
            knoepfe = QHBoxLayout()
            for text, fn in (("＋ Ziel …", self._ziel_neu), ("Bearbeiten", self._ziel_bearbeiten),
                             ("Entfernen", self._ziel_entfernen), ("↑", lambda: self._ziel_schieben(-1)),
                             ("↓", lambda: self._ziel_schieben(1))):
                k = icon_button(text, width=36) if text in "↑↓" else QPushButton(text)
                k.setAutoDefault(False)
                if text.startswith("＋"):
                    primary(k)
                k.clicked.connect(fn)
                knoepfe.addWidget(k)
            knoepfe.addStretch(1)
            zl.addLayout(knoepfe)
            zl.addWidget(hint_label("Ziele auf Feldern gehen am schnellsten im Reiter "
                                    "„Welt bauen“ mit dem Werkzeug 🎯."))
            rechts.addWidget(ziele)
            loesung = Card("✅  Musterlösung")
            ll = loesung.body
            ll.addWidget(hint_label("Nur für dich – kommt nicht auf das Schüler-Blatt."))
            self._loesung = QPlainTextEdit()
            mono = QFont("Menlo")
            mono.setStyleHint(QFont.StyleHint.Monospace)
            self._loesung.setFont(mono)
            self._loesung.setPlaceholderText("figur.gehe(3)\nfigur.drehe_rechts()\n…")
            self._loesung.textChanged.connect(self._texte_geaendert)
            self._loesung.setMinimumHeight(90)
            ll.addWidget(self._loesung, 1)
            zeile = QHBoxLayout()
            self._test_knopf = QPushButton("▶  Musterlösung testen")
            self._test_knopf.setAutoDefault(False)
            self._test_knopf.clicked.connect(self._testen)
            zeile.addWidget(self._test_knopf)
            zeile.addStretch(1)
            ll.addLayout(zeile)
            # Ergebnis als farbiges Feld; bekommt seine volle Höhe (das Code-Feld gibt nach)
            self._test_ergebnis = QLabel("")
            self._test_ergebnis.setWordWrap(True)
            self._test_ergebnis.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self._test_ergebnis.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
            self._test_ergebnis.setVisible(False)
            ll.addWidget(self._test_ergebnis)
            rechts.addWidget(loesung, 1)

            lw, rw = links_karte, QWidget()
            rw.setLayout(rechts)
            rechts.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(lw, 1)
            lay.addWidget(rw, 1)
            return tab

        def _baue_knopfleiste(self):
            leiste = ButtonBar()
            for text, fn in (("Neu", self._neu), ("Öffnen …", self._oeffnen),
                             ("Speichern", self._speichern), ("Speichern unter …", self._speichern_unter)):
                leiste.add_button(text, fn, left=True)
            self._status = hint_label("", wrap=False)
            leiste.left.addSpacing(8)
            leiste.left.addWidget(self._status)
            self._mit_loesung = QCheckBox("Arbeitsblatt mit Lösung (Lehrkraft)")
            leiste.right.addWidget(self._mit_loesung)
            leiste.right.addSpacing(8)
            export = leiste.add_button("📄  Vorlage + Arbeitsblatt anlegen", self._exportieren,
                                       is_primary=True)
            export.setDefault(False)
            export.setToolTip("Legt neben der Aufgabendatei das Schülerprogramm (.py) und das "
                              "Arbeitsblatt (.md) an und öffnet beide.")
            leiste.add_button("Schließen", self.close)
            return leiste

        # ------------------------------------------------------------------
        # Zustand ↔ Oberfläche
        def _alles_anzeigen(self):
            e = self._e
            self._raster.entwurf = e
            for spin, wert in ((self._breite, e.breite), (self._tiefe, e.tiefe), (self._hoehe, e.max_hoehe)):
                spin.blockSignals(True)
                spin.setValue(wert)
                spin.blockSignals(False)
            for w, wert in ((self._titel, e.titel), (self._konzept, e.konzept)):
                w.blockSignals(True)
                w.setText(wert)
                w.blockSignals(False)
            for w, wert in ((self._text, e.text), (self._loesung, e.loesung),
                            (self._tipps, "\n".join(e.tipps))):
                w.blockSignals(True)
                w.setPlainText(wert)
                w.blockSignals(False)
            for b, cb in self._verlangt.items():
                cb.blockSignals(True)
                cb.setChecked(b in e.verlangt)
                cb.blockSignals(False)
            self._ziele_anzeigen()
            self._raster.update()
            self._titel_setzen()
            self._bild_timer.start(50)

        def _ziele_anzeigen(self):
            zeile = self._ziele.currentRow()
            self._ziele.clear()
            for z in self._e.ziele:
                QListWidgetItem(ziel_text(z), self._ziele)
            if not self._e.ziele:
                item = QListWidgetItem("(noch kein Ziel)")
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                self._ziele.addItem(item)
            elif 0 <= zeile < len(self._e.ziele):
                self._ziele.setCurrentRow(zeile)

        def _titel_setzen(self):
            name = os.path.basename(self._pfad) if self._pfad else "neue Aufgabe"
            self.setWindowTitle(f"kubix – Aufgabe erstellen – {name}{' •' if self._geaendert else ''}")

        def _als_geaendert(self):
            if not self._geaendert:
                self._geaendert = True
                self._titel_setzen()

        def _merke(self):
            self._rueck.append(self._e.als_daten() | {"titel": self._e.titel})
            del self._rueck[:-50]

        def _rueckgaengig(self):
            if not self._rueck:
                return
            alt = self._rueck.pop()
            neu = Entwurf.aus_daten(alt)
            # Texte gehören nicht zum Rückgängig der Welt: aktuelle behalten
            for feld in ("titel", "konzept", "text", "loesung", "tipps", "verlangt"):
                setattr(neu, feld, getattr(self._e, feld))
            self._e = neu
            self._als_geaendert()
            self._alles_anzeigen()

        def _welt_geaendert(self):
            self._als_geaendert()
            self._ziele_anzeigen()
            self._bild_timer.start()

        def _texte_geaendert(self, *_):
            e = self._e
            e.titel, e.konzept = self._titel.text(), self._konzept.text()
            e.text, e.loesung = self._text.toPlainText(), self._loesung.toPlainText()
            e.tipps = [t for t in self._tipps.toPlainText().splitlines() if t.strip()]
            e.verlangt = [b for b, cb in self._verlangt.items() if cb.isChecked()]
            self._als_geaendert()

        def _werkzeug_gewaehlt(self, knopf):
            self._raster.werkzeug = knopf.werkzeug

        def _groesse_geaendert(self, *_):
            b, t, h = self._breite.value(), self._tiefe.value(), self._hoehe.value()
            e = self._e
            if (b, t, h) == (e.breite, e.tiefe, e.max_hoehe):
                return
            self._merke()
            e.groesse(b, t, h)
            self._welt_geaendert()
            self._raster.update()

        def _leeren(self):
            self._merke()
            e = self._e
            e.spalten = [[["gras"] for _ in range(e.tiefe)] for _ in range(e.breite)]
            e.ziele = [z for z in e.ziele if z["art"] not in FELDZIELE]
            self._welt_geaendert()
            self._raster.update()

        # ------------------------------------------------------------------
        # Ziele
        def _ziel_menue(self, x: int, y: int, pos: QPoint):
            e = self._e
            menue = QMenu(self)
            hier = menue.addAction(f"🎯  Kubi soll am Ende auf ({x}|{y}) stehen")
            mat = menue.addMenu(f"Oberster Block auf ({x}|{y}) soll sein …")
            mat_aktionen = {mat.addAction(_symbol(m, 16), m): m for m in MATERIALIEN}
            anzahl = menue.addAction(f"Anzahl Blöcke auf ({x}|{y}) soll sein …")
            vorhanden = e.ziele_auf(x, y)
            weg = None
            if vorhanden:
                menue.addSeparator()
                weg = menue.addAction("Ziele auf diesem Feld entfernen")
            gewaehlt = menue.exec(pos)
            if gewaehlt is None:
                return
            self._merke()
            if gewaehlt is hier:
                e.setze_ziel({"art": "steht_auf", "x": x, "y": y})
                if e.spalten[x][y][0] != "gold" and len(e.spalten[x][y]) == 1 and QMessageBox.question(
                        self, "Goldenes Feld?",
                        f"Soll Feld ({x}|{y}) auch golden werden, damit man das Ziel sieht?") \
                        == QMessageBox.StandardButton.Yes:
                    e.setze_boden(x, y, "gold")
            elif gewaehlt in mat_aktionen:
                e.setze_ziel({"art": "material", "x": x, "y": y, "material": mat_aktionen[gewaehlt]})
            elif gewaehlt is anzahl:
                jetzt = e.bloecke(x, y)
                n, ok = QInputDialog.getInt(self, "Anzahl Blöcke",
                                            f"Wie viele Blöcke sollen am Ende auf ({x}|{y}) liegen?\n"
                                            f"(Jetzt: {jetzt})", jetzt, 0, e.max_hoehe - 1)
                if not ok:
                    self._rueck.pop()
                    return
                e.setze_ziel({"art": "bloecke", "x": x, "y": y, "anzahl": n})
            elif gewaehlt is weg:
                e.entferne_ziele_auf(x, y)
            self._welt_geaendert()
            self._raster.update()

        def _ziel_neu(self):
            dlg = ZielDialog(self._e, None, self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self._merke()
                self._e.ziele.append(dlg.ziel())
                self._welt_geaendert()
                self._raster.update()

        def _ziel_bearbeiten(self):
            i = self._ziele.currentRow()
            if not 0 <= i < len(self._e.ziele):
                return
            dlg = ZielDialog(self._e, self._e.ziele[i], self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self._merke()
                self._e.ziele[i] = dlg.ziel()
                self._welt_geaendert()
                self._raster.update()

        def _ziel_entfernen(self):
            i = self._ziele.currentRow()
            if 0 <= i < len(self._e.ziele):
                self._merke()
                del self._e.ziele[i]
                self._welt_geaendert()
                self._raster.update()

        def _ziel_schieben(self, d: int):
            i, z = self._ziele.currentRow(), self._e.ziele
            if 0 <= i < len(z) and 0 <= i + d < len(z):
                self._merke()
                z[i], z[i + d] = z[i + d], z[i]
                self._welt_geaendert()
                self._ziele.setCurrentRow(i + d)

        # ------------------------------------------------------------------
        # kubix im Hintergrund: Vorschaubild und Test
        def _schreibe_tmp(self, daten: dict, name: str) -> str:
            pfad = os.path.join(self._tmp, name)
            with open(pfad, "w", encoding="utf-8") as f:
                json.dump(daten, f, ensure_ascii=False)
            return pfad

        def _bild_anfordern(self):
            from . import kubix_aufgaben as ka
            self._bild_nr += 1
            nr = self._bild_nr
            js = self._schreibe_tmp(self._e.vorschau_daten(), f"vorschau_{nr}.kubix.json")
            png = os.path.join(self._tmp, f"vorschau_{nr}.png")

            def lauf():
                try:
                    ok, res = ka.bild_datei(self._python, js, png)
                except Exception as ex:        # nie den Thread mit Exception enden lassen
                    ok, res = False, str(ex)
                self._bote.bild.emit(nr, ok, res)

            threading.Thread(target=lauf, daemon=True).start()

        def _bild_fertig(self, nr: int, ok: bool, res):
            from . import kubix_aufgaben as ka
            for alt in (f"vorschau_{nr}.kubix.json",):
                try:
                    os.remove(os.path.join(self._tmp, alt))
                except OSError:
                    pass
            if nr != self._bild_nr:
                return                     # inzwischen gibt es eine neuere Vorschau
            if not ok:
                self._kubix_knopf.setVisible(res in (ka.FEHLT, ka.ZU_ALT))
                self._bild.setPixmap(QPixmap())
                self._bild.setText(self._kubix_meldung(res))
                return
            self._kubix_knopf.setVisible(False)
            bild = QPixmap(res["png"])
            self._vorschau = bild
            self._bild_skalieren()

        def _bild_skalieren(self):
            bild = getattr(self, "_vorschau", None)
            if bild is not None and not bild.isNull():
                self._bild.setPixmap(bild.scaled(
                    self._bild.size(), Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation))

        def resizeEvent(self, ev):
            super().resizeEvent(ev)
            self._bild_skalieren()

        @staticmethod
        def _kubix_meldung(res) -> str:
            from . import kubix_aufgaben as ka
            if res == ka.FEHLT:
                return "kubix ist in diesem Python nicht installiert."
            if res == ka.ZU_ALT:
                return ("Diese kubix-Version kennt noch keine Aufgabendateien. "
                        "Bitte kubix aktualisieren.")
            return str(res)

        def _testen(self):
            from . import kubix_aufgaben as ka
            maengel = self._e.maengel()
            if maengel:
                self._zeige_test("⚠️ " + " ".join(maengel), "warnung")
                return
            js = self._schreibe_tmp(self._e.als_daten(), dateiname_fuer(self._e.titel))
            self._test_knopf.setEnabled(False)
            self._zeige_test("kubix probiert die Musterlösung aus – das dauert ein paar Sekunden …",
                             "info")

            def lauf():
                try:
                    ok, res = ka.teste_datei(self._python, js)
                except Exception as ex:
                    ok, res = False, str(ex)
                self._bote.test.emit(ok, res)

            threading.Thread(target=lauf, daemon=True).start()

        def _test_fertig(self, ok: bool, res):
            self._test_knopf.setEnabled(True)
            if not ok:
                self._zeige_test("⚠️ " + self._kubix_meldung(res), "warnung")
                return
            if res.get("ok"):
                self._zeige_test("✅ Die Musterlösung löst die Aufgabe, "
                                 "und ein leeres Programm löst sie nicht.", "ok")
            else:
                self._zeige_test("\n".join("❌ " + p for p in res.get("probleme", []))
                                 or "❌ Die Musterlösung löst die Aufgabe nicht.", "fehler")

        _TEST_FARBEN = {"ok": "#16a34a", "fehler": "#dc2626", "warnung": "#d97706",
                        "info": "#2563eb"}

        def _zeige_test(self, text: str, art: str = "info"):
            """Ergebnis der Musterlösungs-Prüfung als farbiges Feld (leer = ausblenden)."""
            lbl = self._test_ergebnis
            lbl.setText(text)
            lbl.setVisible(bool(text))
            if text:
                f = self._TEST_FARBEN.get(art, self._TEST_FARBEN["info"])
                r, g, b = (int(f[i:i + 2], 16) for i in (1, 3, 5))
                lbl.setStyleSheet(
                    f"background: rgba({r},{g},{b},30); border: 1px solid rgba({r},{g},{b},120);"
                    "border-radius: 8px; padding: 8px 10px;")

        # ------------------------------------------------------------------
        # Dateien
        def _darf_verwerfen(self) -> bool:
            if not self._geaendert:
                return True
            antwort = QMessageBox.question(
                self, "Änderungen speichern?", "Die Aufgabe wurde geändert. Vorher speichern?",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
                QMessageBox.StandardButton.Cancel)
            if antwort == QMessageBox.StandardButton.Save:
                return self._speichern()
            return antwort == QMessageBox.StandardButton.Discard

        def _neu(self):
            if not self._darf_verwerfen():
                return
            self._e, self._pfad, self._geaendert, self._rueck = Entwurf(), None, False, []
            self._zeige_test("")
            self._alles_anzeigen()

        def oeffne(self, pfad: str) -> bool:
            try:
                self._e = Entwurf.lade(pfad)
            except (OSError, ValueError, KeyError, TypeError) as ex:
                QMessageBox.warning(self, "kubix", f"Die Datei lässt sich nicht öffnen:\n{ex}")
                return False
            self._pfad, self._geaendert, self._rueck = pfad, False, []
            self._zeige_test("")
            self._alles_anzeigen()
            return True

        def _oeffnen(self):
            if not self._darf_verwerfen():
                return
            pfad, _ = QFileDialog.getOpenFileName(
                self, "kubix-Aufgabe öffnen", self._start_ordner(), "kubix-Aufgaben (*.kubix.json)")
            if pfad:
                self.oeffne(pfad)

        def _start_ordner(self) -> str:
            if self._pfad:
                return os.path.dirname(self._pfad)
            os.makedirs(self._ordner, exist_ok=True)
            return self._ordner

        def _speichern(self) -> bool:
            if not self._pfad:
                return self._speichern_unter()
            return self._schreiben(self._pfad)

        def _speichern_unter(self) -> bool:
            maengel = self._e.maengel()
            if maengel:
                QMessageBox.information(self, "Noch nicht fertig", "\n".join(maengel))
                return False
            vorschlag = os.path.join(self._start_ordner(), dateiname_fuer(self._e.titel))
            pfad, _ = QFileDialog.getSaveFileName(
                self, "kubix-Aufgabe speichern", vorschlag, "kubix-Aufgaben (*.kubix.json)")
            if not pfad:
                return False
            if not pfad.endswith(ENDUNG):
                pfad = re.sub(r"(\.kubix)?(\.json)?$", "", pfad) + ENDUNG
            return self._schreiben(pfad)

        def _schreiben(self, pfad: str) -> bool:
            maengel = self._e.maengel()
            if maengel:
                QMessageBox.information(self, "Noch nicht fertig", "\n".join(maengel))
                return False
            try:
                self._e.speichere(pfad)
            except OSError as ex:
                QMessageBox.warning(self, "kubix", f"Speichern fehlgeschlagen:\n{ex}")
                return False
            self._pfad, self._geaendert = pfad, False
            self._titel_setzen()
            self._status.setText(f"Gespeichert: {os.path.basename(pfad)}")
            return True

        def _exportieren(self):
            from . import kubix_aufgaben as ka
            if (self._geaendert or not self._pfad) and not self._speichern():
                return
            ok, res = ka.im_hintergrund(ka.teste_datei, self._python, self._pfad)
            if not ok:
                self._kubix_fehler(res)
                return
            if not res.get("ok"):
                text = "\n".join("• " + p for p in res.get("probleme", []))
                if QMessageBox.question(
                        self, "Aufgabe noch nicht stimmig",
                        f"kubix hat beim Ausprobieren Folgendes gefunden:\n\n{text}\n\n"
                        "Trotzdem Vorlage und Arbeitsblatt anlegen?") != QMessageBox.StandardButton.Yes:
                    return
            ordner = os.path.dirname(self._pfad)
            ok, res = ka.im_hintergrund(ka.exportiere_datei, self._python, self._pfad, ordner,
                                        self._mit_loesung.isChecked())
            if not ok:
                self._kubix_fehler(res)
                return
            self._status.setText(f"Angelegt: {os.path.basename(res['py'])}")
            self.exportiert.emit(res["py"], res["md"])

        def _kubix_fehler(self, res):
            from . import kubix_aufgaben as ka
            if res in (ka.FEHLT, ka.ZU_ALT) and self._installiere:
                if QMessageBox.question(self, "kubix", self._kubix_meldung(res) +
                                        "\n\nJetzt von GitHub installieren?") == QMessageBox.StandardButton.Yes:
                    self._installiere(True)
                return
            QMessageBox.warning(self, "kubix", self._kubix_meldung(res))

        def _schliessen_erlaubt(self) -> bool:
            if getattr(self, "_zu", False):
                return True
            if not self._darf_verwerfen():
                return False
            self._zu = True
            self._bild_timer.stop()
            shutil.rmtree(self._tmp, ignore_errors=True)
            return True

        def reject(self):                   # Esc / Schließen: nie ungefragt Arbeit verwerfen
            if self._schliessen_erlaubt():
                super().reject()

        def closeEvent(self, ev):
            if self._schliessen_erlaubt():
                super().closeEvent(ev)
            else:
                ev.ignore()
