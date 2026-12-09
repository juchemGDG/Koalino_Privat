"""Anbindung der Lernbibliothek „kubix“: Aufgabenliste, Vorlage + Arbeitsblatt ins Projekt.

kubix ist ein eigenständiges Python-Paket (von GitHub, siehe PIP_QUELLE) und gehört nicht
zu Koalino. Koalino spricht es nur über die Kommandozeile an
(``python -m kubix liste`` / ``python -m kubix export <nr> <ordner>``) – so
bleibt die Kopplung lose und die Bibliothek unabhängig weiterentwickelbar.
"""
from __future__ import annotations

import json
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
        QDialog, QDialogButtonBox, QLabel, QListWidget, QListWidgetItem, QVBoxLayout,
    )
    from PyQt6.QtCore import Qt
except ImportError:      # reine Logik bleibt ohne Qt testbar
    QDialog = None


if QDialog is not None:
    class KubixAufgabenDialog(QDialog):
        """Auswahl einer kubix-Aufgabe."""

        def __init__(self, aufgaben: list[dict], parent=None):
            super().__init__(parent)
            self.setWindowTitle("kubix – Aufgaben")
            self.setMinimumSize(460, 360)
            lay = QVBoxLayout(self)
            lay.addWidget(QLabel(
                "🧊  <b>Wähle eine Aufgabe.</b><br>"
                "Koalino legt dir eine Programm-Vorlage an und öffnet das Arbeitsblatt."))
            self._liste = QListWidget()
            for a in aufgaben:
                item = QListWidgetItem(f"{a['nr']}.  {a['titel']}   –   {a['konzept']}")
                item.setData(Qt.ItemDataRole.UserRole, a["nr"])
                self._liste.addItem(item)
            if self._liste.count():
                self._liste.setCurrentRow(0)
            self._liste.itemDoubleClicked.connect(lambda _i: self.accept())
            lay.addWidget(self._liste)
            tasten = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            tasten.button(QDialogButtonBox.StandardButton.Ok).setText("Aufgabe starten")
            tasten.button(QDialogButtonBox.StandardButton.Cancel).setText("Abbrechen")
            tasten.accepted.connect(self.accept)
            tasten.rejected.connect(self.reject)
            lay.addWidget(tasten)

        def gewaehlt(self):
            item = self._liste.currentItem()
            return item.data(Qt.ItemDataRole.UserRole) if item else None
