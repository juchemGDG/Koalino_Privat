"""Hintergrund-Threads für Hilfe → Aktualisieren (Logik: :mod:`koalino.updater`)."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal

from .config import APP_VERSION
from . import updater


class UpdateCheckWorker(QThread):
    done = pyqtSignal(object, str)   # (ReleaseInfo | None, Fehlertext)

    def run(self):
        try:
            self.done.emit(updater.fetch_latest_release(), "")
        except Exception as exc:     # Netz, Proxy, Rate-Limit …
            self.done.emit(None, str(exc))


class _Cancelled(Exception):
    pass


class UpdateDownloadWorker(QThread):
    """Lädt das Paket in einen Arbeitsordner und entpackt es bei Bedarf."""
    progress = pyqtSignal(int, int)          # (geladen, gesamt) in Bytes
    status = pyqtSignal(str)
    done = pyqtSignal(str, str)              # (vorbereiteter Pfad, Fehlertext)

    def __init__(self, url: str, name: str, kind: str, size: int = 0, parent=None):
        super().__init__(parent)
        self._url, self._name, self._kind, self._size = url, name, kind, size
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        work = Path(tempfile.mkdtemp(prefix="koalino-update-"))
        try:
            self.done.emit(self._run(work), "")
        except _Cancelled:
            shutil.rmtree(work, ignore_errors=True)
            self.done.emit("", "abgebrochen")
        except Exception as exc:
            shutil.rmtree(work, ignore_errors=True)
            self.done.emit("", str(exc))

    def _run(self, work: Path) -> str:
        import requests
        target = work / self._name
        with requests.get(self._url, stream=True, timeout=30,
                          headers={"User-Agent": f"Koalino/{APP_VERSION}"}) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("Content-Length") or self._size or 0)
            got = 0
            with open(target, "wb") as fh:
                for chunk in resp.iter_content(chunk_size=256 * 1024):
                    if self._cancel:
                        raise _Cancelled()
                    fh.write(chunk)
                    got += len(chunk)
                    self.progress.emit(got, total)
        if total and got < total:
            raise OSError("Download unvollständig – bitte erneut versuchen.")

        if self._kind == updater.MACOS_APP:
            self.status.emit("Entpacke …")
            app = updater.unpack_macos(target)
            target.unlink(missing_ok=True)
            return str(app)
        if self._kind == updater.LINUX_DIR:
            self.status.emit("Entpacke …")
            new_dir = updater.unpack_linux(target)
            shutil.rmtree(work, ignore_errors=True)
            return str(new_dir)
        return str(target)
