"""Controller-Dateiliste: keine Dateien eines vorigen Controllers stehen lassen."""
import pytest

QtWidgets = pytest.importorskip("PyQt6.QtWidgets")

from koalino import file_panel  # noqa: E402
from koalino.file_panel import DeviceFilePanel  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class _FakeWorker:
    """Ersetzt DeviceListWorker: kein mpremote, keine Hardware."""
    def __init__(self, port, subdir=""):
        self.result = self.firmware_info = self.storage_info = self.error = self.finished = _Sig()

    def isRunning(self):
        return False

    def start(self):
        pass


class _Sig:
    def connect(self, *_):
        pass

    def disconnect(self, *_):
        pass


@pytest.fixture
def panel(app, monkeypatch):
    monkeypatch.setattr(file_panel, "DeviceListWorker", _FakeWorker)
    p = DeviceFilePanel()
    p.refresh("/dev/cu.usbmodem1101")
    p._on_result([("main.py", "120", False), ("lib", "0", True)])
    assert p._list.count() == 2
    return p


def test_fresh_verwirft_alte_liste_sofort(panel):
    panel.refresh("/dev/cu.usbmodem1101", fresh=True)
    assert panel._list.count() == 0
    assert "Lade" in panel._status_lbl.text()


def test_normaler_refresh_laesst_liste_stehen(panel):
    panel.refresh("/dev/cu.usbmodem1101")
    assert panel._list.count() == 2


def test_fehler_nach_allen_versuchen_leert_liste(panel):
    for _ in range(3):   # automatische Wiederholungen: Liste bleibt
        panel._on_error("Controller antwortet nicht")
        assert panel._list.count() == 2
    panel._on_error("Controller antwortet nicht")
    assert panel._list.count() == 0
    assert "antwortet nicht" in panel._status_lbl.text()


def test_manueller_refresh_setzt_versuche_zurueck(panel):
    for _ in range(3):
        panel._on_error("x")
    panel.refresh("/dev/cu.usbmodem1101")   # ↻ vom Nutzer
    panel._on_error("x")
    assert panel._list.count() == 2


# ── Port-Scan im Hauptfenster: Einstecken / Abziehen / Tauschen ──────────────
from koalino import main_window  # noqa: E402


class _Recorder:
    def __init__(self):
        self.calls = []

    def refresh(self, port, fresh=False):
        self.calls.append((port, fresh))

    def set_device_connected(self, _):
        pass


class _Win:
    """Nur das, was _apply_port_scan braucht – ohne komplettes Hauptfenster."""
    _apply_port_scan = main_window.MainWindow._apply_port_scan
    _on_port_selected = main_window.MainWindow._on_port_selected
    _select_port = main_window.MainWindow._select_port
    _ble_label = staticmethod(lambda p: p)

    def __init__(self):
        self._port_combo = QtWidgets.QComboBox()
        self._status_mode = QtWidgets.QLabel()
        self._file_panel = _Recorder()
        self._device_panel = _Recorder()
        self._ble_ports = []
        self._mode = "micropython"


P = "/dev/cu.usbmodem1101"


def test_einstecken_abziehen_tauschen(app):
    w = _Win()
    w._apply_port_scan([(P, "USB JTAG", "AA")])
    assert w._device_panel.calls[-1] == (P, False)          # erstes Befüllen
    w._device_panel.calls.clear()

    w._apply_port_scan([(P, "USB JTAG", "AA")])             # nichts passiert
    assert w._device_panel.calls == []

    w._apply_port_scan([(P, "USB JTAG", "BB")])             # anderer Controller, gleicher Port
    assert w._device_panel.calls == [(P, True)]
    w._device_panel.calls.clear()

    w._apply_port_scan([])                                   # abgezogen
    assert w._device_panel.calls == [("", False)]
    w._device_panel.calls.clear()

    w._apply_port_scan([(P, "USB JTAG", "CC")])             # wieder eingesteckt
    assert w._device_panel.calls == [(P, True)]
    assert w._port_combo.currentData() == P


def test_wieder_eingesteckt_neben_anderem_geraet(app):
    w = _Win()
    other = "/dev/cu.usbserial-1410"
    w._apply_port_scan([(P, "C3", "AA"), (other, "CH340", "")])
    w._device_panel.calls.clear()
    w._apply_port_scan([(other, "CH340", "")])               # C3 abgezogen
    w._apply_port_scan([(P, "C3", "AA"), (other, "CH340", "")])
    assert w._device_panel.calls[-1] == (P, True)
    assert w._port_combo.currentData() == P
