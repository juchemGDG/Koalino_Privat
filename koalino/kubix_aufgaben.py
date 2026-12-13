"""Anbindung der Lernbibliothek „kubix“: Aufgabenliste, Vorlage + Arbeitsblatt ins Projekt.

kubix ist ein eigenständiges Python-Paket (von GitHub, siehe PIP_QUELLE) und gehört nicht
zu Koalino. Koalino spricht es nur über die Kommandozeile an
(``python -m kubix liste`` / ``python -m kubix export <nr> <ordner>``) – so
bleibt die Kopplung lose und die Bibliothek unabhängig weiterentwickelbar.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile

from .config import python_env

FEHLT = "fehlt"                 # kubix ist im gewählten Python nicht installiert
ZU_ALT = "zu_alt"               # kubix kennt den Befehl noch nicht (vor den Aufgabendateien)
# kubix steht nicht auf PyPI: immer direkt von GitHub installieren. Nie den bloßen
# Namen „kubix“ an pip geben – sonst käme ein fremdes Paket gleichen Namens.
PIP_QUELLE = "https://github.com/juchemGDG/kubix/archive/refs/heads/main.zip"
ORDNERNAME = "kubix_aufgaben"   # NICHT „kubix“: ein Ordner dieses Namens würde das Paket verdecken


def _auswerten(returncode: int, stdout: str, stderr: str):
    """(ok, Daten oder Fehlertext). Bei fehlendem Paket ist der Text ``FEHLT``."""
    if returncode != 0:
        if "No module named kubix" in (stderr or "") or "No module named 'kubix'" in (stderr or ""):
            return False, FEHLT
        # Neuere kubix-Versionen melden Fehler in Aufgabendateien als {"fehler": "…"}
        for zeile in reversed((stdout or "").strip().splitlines()):
            try:
                daten = json.loads(zeile)
            except ValueError:
                continue
            if isinstance(daten, dict) and "fehler" in daten:
                return False, str(daten["fehler"])
            break
        # Ältere kubix-Versionen kennen den Befehl nicht und zeigen nur die Hilfe
        if returncode == 2 and "python -m kubix" in (stderr or ""):
            return False, ZU_ALT
        letzte = [z for z in (stderr or "").strip().splitlines() if z.strip()]
        return False, letzte[-1] if letzte else f"kubix meldete einen Fehler (Code {returncode})."
    zeilen = [z for z in (stdout or "").strip().splitlines() if z.strip()]
    try:
        return True, json.loads(zeilen[-1])
    except (IndexError, ValueError):
        return False, "Unerwartete Antwort von kubix."


def _starte(python: str, *args: str):
    try:
        # Neutrales Arbeitsverzeichnis: ein „kubix“-Ordner im Projekt darf das Paket nicht verdecken.
        r = subprocess.run(
            [python, "-m", "kubix", *args], capture_output=True, text=True, timeout=60,
            env=python_env(python), cwd=tempfile.gettempdir(),
        )
    except subprocess.TimeoutExpired:
        return False, "Zeitüberschreitung beim Aufruf von kubix."
    except OSError as e:
        return False, f"Python konnte nicht gestartet werden: {e}"
    return _auswerten(r.returncode, r.stdout, r.stderr)


def lade_liste(python: str):
    """(True, [ {nr, titel, konzept}, … ]) oder (False, Fehlertext / FEHLT)."""
    return _starte(python, "liste")


def exportiere(python: str, nr: int, ordner: str):
    """Schreibt Vorlage und Arbeitsblatt in ``ordner``: (True, {py, md}) oder (False, Text)."""
    return _starte(python, "export", str(nr), ordner)


def exportiere_datei(python: str, pfad: str, ordner: str, mit_loesung: bool = False):
    """Aufgabendatei → Vorlage + Arbeitsblatt (+ Kopie der Datei) in ``ordner``:
    (True, {py, md, json}) oder (False, Text / ZU_ALT / FEHLT)."""
    args = ["export", pfad, ordner] + (["--loesung"] if mit_loesung else [])
    return _starte(python, *args)


def teste_datei(python: str, pfad: str):
    """Probiert die Musterlösung ohne Fenster aus: (True, {ok, probleme}) oder (False, Text)."""
    return _starte(python, "teste", pfad)


def bild_datei(python: str, pfad: str, png: str):
    """Bild der Startwelt: (True, {png}) oder (False, Text)."""
    return _starte(python, "bild", pfad, png)


def im_hintergrund(funktion, *args):
    """Führt ``funktion`` in einem Thread aus und hält dabei die Oberfläche bedienbar
    (Ereignisschleife läuft weiter, kein „Beachball“). Rückgabe: Ergebnis der Funktion."""
    import threading
    from PyQt6.QtCore import QEventLoop, QTimer
    ergebnis: list = []

    def lauf():
        try:
            ergebnis.append(funktion(*args))
        except Exception as e:      # nie den Thread mit Exception enden lassen
            ergebnis.append((False, f"{type(e).__name__}: {e}"))

    t = threading.Thread(target=lauf, daemon=True)
    t.start()
    schleife = QEventLoop()
    timer = QTimer()
    timer.setInterval(50)
    timer.timeout.connect(lambda: None if t.is_alive() else schleife.quit())
    timer.start()
    if t.is_alive():
        schleife.exec()
    timer.stop()
    return ergebnis[0]


try:
    from PyQt6.QtWidgets import (
        QDialog, QFileDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout,
    )
    from PyQt6.QtCore import QSize, Qt
except ImportError:      # reine Logik bleibt ohne Qt testbar
    QDialog = None


# Farbe des Konzept-Chips nach Stichwort (erstes passendes gewinnt)
_KONZEPT_FARBEN = (
    ("funktion", "#db2777"),
    ("variable", "#7c3aed"),
    ("bedingung", "#ea580c"),
    ("schleife", "#059669"),
    ("reihenfolge", "#2563eb"),
)


def konzept_farbe(konzept: str) -> str:
    k = (konzept or "").lower()
    for wort, farbe in _KONZEPT_FARBEN:
        if wort in k:
            return farbe
    return "#64748b"


if QDialog is not None:
    from .dialog_ui import ButtonBar, DialogHeader, row_widget

    class _AufgabenKarte:
        """Inhalt einer Listenzeile: Nummer, Titel, Konzept-Chip."""

        @staticmethod
        def baue(a: dict):
            w, lay = row_widget()
            lay.setContentsMargins(6, 6, 10, 6)
            lay.setSpacing(14)
            farbe = konzept_farbe(a.get("konzept", ""))
            nr = QLabel(str(a["nr"]))
            nr.setAlignment(Qt.AlignmentFlag.AlignCenter)
            nr.setFixedSize(36, 36)
            nr.setStyleSheet(
                f"background:{farbe}; color:#ffffff; border-radius:18px;"
                "font-weight:700; font-size:15px;")
            lay.addWidget(nr)
            titel = QLabel(a["titel"])
            titel.setStyleSheet("font-size:14px; font-weight:600;")
            lay.addWidget(titel, 1)
            chip = QLabel(a.get("konzept", ""))
            r, g, b = (int(farbe[i:i + 2], 16) for i in (1, 3, 5))
            chip.setStyleSheet(
                f"color:{farbe}; background:rgba({r},{g},{b},28); border-radius:8px;"
                "padding:4px 10px; font-size:11px; font-weight:600;")
            chip.setVisible(bool(a.get("konzept")))
            lay.addWidget(chip, 0, Qt.AlignmentFlag.AlignVCenter)
            return w

    class KubixAufgabenDialog(QDialog):
        """Auswahl einer kubix-Aufgabe – aus der Sammlung oder als eigene Aufgabendatei
        (``*.kubix.json``, z. B. aus dem Aufgaben-Builder)."""

        def __init__(self, aufgaben: list[dict], parent=None, ordner: str = ""):
            super().__init__(parent)
            self._ordner = ordner          # Startordner für „Aufgabe öffnen …“
            self._datei = None             # gewählte Aufgabendatei (statt einer Nummer)
            self.setWindowTitle("kubix – Aufgaben")
            self.setMinimumSize(560, 520)
            lay = QVBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(0)

            kopf = DialogHeader(
                "🧊", "Wähle eine Aufgabe",
                "Koalino legt dir eine Programm-Vorlage an und öffnet das Arbeitsblatt.")
            lay.addWidget(kopf)

            inhalt = QVBoxLayout()
            inhalt.setContentsMargins(20, 16, 20, 12)
            inhalt.setSpacing(10)
            self._suche = QLineEdit()
            self._suche.setPlaceholderText("Suchen – Titel oder Konzept …")
            self._suche.setClearButtonEnabled(True)
            self._suche.textChanged.connect(self._filtern)
            inhalt.addWidget(self._suche)

            self._liste = QListWidget()
            self._liste.setObjectName("kartenListe")
            self._liste.setSpacing(3)
            self._liste.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
            for a in aufgaben:
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, a["nr"])
                item.setData(Qt.ItemDataRole.UserRole + 1,
                             f"{a['nr']} {a['titel']} {a.get('konzept', '')}".lower())
                item.setSizeHint(QSize(0, 54))
                item.setToolTip(f"{a['titel']} – {a.get('konzept', '')}")
                self._liste.addItem(item)
                self._liste.setItemWidget(item, _AufgabenKarte.baue(a))
            if self._liste.count():
                self._liste.setCurrentRow(0)
            self._liste.itemDoubleClicked.connect(lambda _i: self.accept())
            inhalt.addWidget(self._liste, 1)
            self._leer = QLabel("Keine Aufgabe passt zur Suche.")
            self._leer.setObjectName("hint")
            self._leer.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._leer.setVisible(False)
            inhalt.addWidget(self._leer)
            lay.addLayout(inhalt, 1)

            leiste = ButtonBar()
            oeffnen = leiste.add_button("📂  Aufgabe öffnen …", self._datei_oeffnen, left=True)
            oeffnen.setToolTip("Eine selbst erstellte Aufgabendatei (*.kubix.json) laden")
            anzahl = QLabel(f"{len(aufgaben)} Aufgaben")
            anzahl.setObjectName("hint")
            leiste.left.addWidget(anzahl)
            leiste.add_button("Abbrechen", self.reject)
            self._start = leiste.add_button("Aufgabe starten", self.accept, is_primary=True)
            lay.addWidget(leiste)
            self._liste.currentItemChanged.connect(
                lambda cur, _alt: self._start.setEnabled(cur is not None and not cur.isHidden()))
            self.resize(600, 600)

        def _filtern(self, text: str):
            text = text.strip().lower()
            erster = None
            for i in range(self._liste.count()):
                item = self._liste.item(i)
                passt = not text or text in item.data(Qt.ItemDataRole.UserRole + 1)
                item.setHidden(not passt)
                if passt and erster is None:
                    erster = item
            self._leer.setVisible(erster is None)
            cur = self._liste.currentItem()
            if cur is None or cur.isHidden():
                self._liste.setCurrentItem(erster)
            self._start.setEnabled(erster is not None)

        def _datei_oeffnen(self):
            start = self._ordner if self._ordner and os.path.isdir(self._ordner) else os.path.expanduser("~")
            pfad, _ = QFileDialog.getOpenFileName(
                self, "kubix-Aufgabe öffnen", start, "kubix-Aufgaben (*.kubix.json)")
            if pfad:
                self._datei = pfad
                self.accept()

        def gewaehlte_datei(self):
            """Pfad der geöffneten Aufgabendatei oder None (dann gilt ``gewaehlt()``)."""
            return self._datei

        def gewaehlt(self):
            item = self._liste.currentItem()
            return item.data(Qt.ItemDataRole.UserRole) if item and not item.isHidden() else None
