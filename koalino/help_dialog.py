"""Kurzanleitung: zeigt die mitgelieferte Markdown-Anleitung und bietet sie zum Speichern an."""
import shutil
from pathlib import Path

from PyQt6.QtWidgets import (
    QDialog, QHBoxLayout, QPushButton, QVBoxLayout, QFileDialog, QMessageBox,
)

from .config import asset_path
from .worksheet_panel import WorksheetPanel

GUIDE_NAME = "Kurzanleitung.md"
KUBIX_REF_NAME = "kubix_Kurzreferenz.md"


def guide_path() -> Path | None:
    return asset_path(f"hilfe/{GUIDE_NAME}")


def kubix_ref_path() -> Path | None:
    return asset_path(f"hilfe/{KUBIX_REF_NAME}")


class HelpDialog(QDialog):
    """Nicht-modales Fenster mit einer mitgelieferten Anleitung (Kurzanleitung,
    kubix-Kurzreferenz …); Rendering wie die Arbeitsblatt-Vorschau."""

    def __init__(self, guide: Path, parent=None, title: str = "Kurzanleitung"):
        super().__init__(parent)
        self._guide = guide
        self._title = title
        self.setWindowTitle(title)
        self.resize(900, 760)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 8)
        self.panel = WorksheetPanel()
        self.panel.close_requested.connect(self.close)
        layout.addWidget(self.panel, stretch=1)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(10, 0, 10, 0)
        save_btn = QPushButton("Als Datei speichern …")
        save_btn.setToolTip("Markdown-Datei samt Bildern in einen Ordner kopieren")
        save_btn.clicked.connect(self._save_copy)
        buttons.addStretch(1)
        buttons.addWidget(save_btn)
        layout.addLayout(buttons)

        self.panel.load_file(str(guide))

    def _save_copy(self):
        target = QFileDialog.getExistingDirectory(self, f"Zielordner für: {self._title}")
        if not target:
            return
        try:
            dest = Path(target)
            shutil.copy2(self._guide, dest / self._guide.name)
            img = self._guide.parent / "img"
            mit_bildern = img.is_dir() and "](img/" in self._guide.read_text(encoding="utf-8")
            if mit_bildern:
                shutil.copytree(img, dest / "img", dirs_exist_ok=True)
        except OSError as e:
            QMessageBox.warning(self, "Speichern fehlgeschlagen", str(e))
            return
        QMessageBox.information(
            self, "Gespeichert",
            (f"{self._guide.name} und der Ordner „img“ liegen jetzt in:\n{target}" if mit_bildern
             else f"{self._guide.name} liegt jetzt in:\n{target}"),
        )
