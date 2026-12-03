"""Lehrgang py.nitbw.de als Seitenleiste (dritte Ansicht neben KI-Assistent und Fehlerprotokoll).

Die Seite wird erst beim ersten Einblenden geladen, damit der Start nicht von
einer Netzabfrage abhängt. Ohne PyQt6-WebEngine zeigt das Panel einen Hinweis
und einen Knopf, der die Seite im Browser öffnet.

Neben jeden „Kopieren“-Knopf der Seite setzt Koalino einen Knopf „In Editor“
(_INSERT_JS). Er ruft koalino://insert?id=… auf; die Page fängt das ab und das
Panel holt den Code des Blocks per runJavaScript().
"""
from PyQt6.QtCore import Qt, QUrl, QUrlQuery, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .config import PY_SITE_URL, THEME
from .webview import (
    HAS_WEBENGINE,
    QWebEnginePage,
    QWebEngineScript,
    QWebEngineSettings,
    make_offtherecord_view,
)

# Läuft auf jeder Seite des Lehrgangs. Die Kopierknöpfe (.code-copy) legt dessen
# copy-code.js erst zur Laufzeit an, deshalb der MutationObserver.
_INSERT_JS = r"""
(function () {
  if (location.hostname !== '%HOST%') return;
  var blocks = [];
  window.koalinoCode = function (id) {
    var pre = blocks[id];
    if (!pre) return null;
    var text = (pre.querySelector('code') || pre).textContent || '';
    return text.replace(/^\s*\n/, '').replace(/\s+$/, '');
  };
  function enhance() {
    document.querySelectorAll('.code-copy').forEach(function (wrap) {
      var pre = wrap.querySelector('pre');
      if (!pre || wrap.querySelector('.koalino-insert')) return;
      var a = document.createElement('a');
      a.className = 'code-copy__btn koalino-insert';
      a.href = 'koalino://insert?id=' + (blocks.push(pre) - 1);
      a.textContent = 'In Editor';
      a.title = 'Code an der Cursorposition in den Koalino-Editor einfügen';
      a.style.right = '5.8rem';
      a.style.textDecoration = 'none';
      wrap.appendChild(a);
    });
  }
  enhance();
  new MutationObserver(enhance).observe(document.body, {childList: true, subtree: true});
})();
""".replace("%HOST%", QUrl(PY_SITE_URL).host())


class _PySitePage(QWebEnginePage if HAS_WEBENGINE else object):
    """Fängt Klicks auf koalino://insert?id=… ab, statt sie zu navigieren."""

    insert_requested = pyqtSignal(int)  # Nummer des Codeblocks

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        if url.scheme() == "koalino":
            block_id = QUrlQuery(url).queryItemValue("id")
            if (url.host() == "insert" and block_id.isdecimal() and len(block_id) < 7
                    and self.url().host() == QUrl(PY_SITE_URL).host()):
                self.insert_requested.emit(int(block_id))
            return False
        return super().acceptNavigationRequest(url, nav_type, is_main_frame)


class PySitePanel(QWidget):
    """Seitenleiste „🌐 py.nitbw.de“."""

    close_requested = pyqtSignal()
    insert_into_editor_requested = pyqtSignal(str)  # roher Code

    def __init__(self, parent=None):
        super().__init__(parent)
        self._view = None
        self._loaded = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        head = QWidget()
        head.setStyleSheet(f"background:{THEME['bg_dark']};")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(10, 6, 6, 6)
        title = QLabel("🌐  py.nitbw.de")
        title.setStyleSheet(f"color:{THEME['text']}; font-weight:bold;")
        hl.addWidget(title, 1)
        self._btn_reload = self._tool_button("↻", "Seite neu laden", self.reload)
        hl.addWidget(self._btn_reload)
        hl.addWidget(self._tool_button("↗", "Im Browser öffnen", self._open_external))
        hl.addWidget(self._tool_button("✕", "Schließen", self.close_requested.emit))
        lay.addWidget(head)

        self._view = make_offtherecord_view(self, page_class=_PySitePage)
        if self._view is not None:
            self._setup_code_buttons()
            lay.addWidget(self._view, 1)
        else:
            self._btn_reload.setEnabled(False)
            msg = QLabel("Die Seite kann hier nicht angezeigt werden.\n"
                         "Sie benötigt PyQt6-WebEngine.")
            msg.setWordWrap(True)
            msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
            msg.setStyleSheet(f"color:{THEME['text']}; padding:24px;")
            lay.addWidget(msg, 1)

    @staticmethod
    def _tool_button(text, tip, slot) -> QPushButton:
        btn = QPushButton(text)
        btn.setToolTip(tip)
        btn.setFixedSize(28, 28)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(
            f"QPushButton{{background:transparent; color:{THEME['text']}; border:none;"
            f" border-radius:4px;}} QPushButton:hover{{background:{THEME['border']};}}")
        btn.clicked.connect(lambda _=False: slot())
        return btn

    def _setup_code_buttons(self):
        """„Kopieren“ der Seite freischalten und „In Editor“ ergänzen."""
        page = self._view.page()
        # Nur Schreiben: Auslesen darf die Seite die Zwischenablage nicht (JavascriptCanPaste).
        page.settings().setAttribute(
            QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard, True)
        script = QWebEngineScript()
        script.setName("koalino-insert")
        script.setSourceCode(_INSERT_JS)
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
        script.setWorldId(QWebEngineScript.ScriptWorldId.ApplicationWorld.value)
        page.scripts().insert(script)
        page.insert_requested.connect(self._on_insert_requested)

    def _on_insert_requested(self, block_id: int):
        self._view.page().runJavaScript(
            f"window.koalinoCode && window.koalinoCode({block_id})",
            QWebEngineScript.ScriptWorldId.ApplicationWorld.value, self._on_code)

    def _on_code(self, code):
        if isinstance(code, str) and code:
            self.insert_into_editor_requested.emit(code + "\n")

    def ensure_loaded(self):
        """Seite beim ersten Anzeigen laden."""
        if self._view is not None and not self._loaded:
            self._loaded = True
            self._view.setUrl(QUrl(PY_SITE_URL))

    def reload(self):
        if self._view is not None:
            self._loaded = True
            self._view.setUrl(QUrl(PY_SITE_URL))

    def _open_external(self):
        QDesktopServices.openUrl(QUrl(PY_SITE_URL))
