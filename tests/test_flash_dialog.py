"""Flash-Dialog: board-abhängige Elemente passen nach jedem Board-Wechsel."""
import pytest

QtWidgets = pytest.importorskip("PyQt6.QtWidgets")

from koalino.micropython_dialogs import FlashDialog  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _select(dlg, board):
    dlg._board_combo_dlg.setCurrentIndex(dlg._board_combo_dlg.findData(board))


@pytest.mark.parametrize("start", ["ESP32", "micro:bit", "RPI Pico 2W"])
@pytest.mark.parametrize("ziel", ["ESP32-C3", "micro:bit", "RPI Pico 2W"])
def test_microbit_zeile_nur_beim_microbit(app, start, ziel):
    dlg = FlashDialog(board=start)
    _select(dlg, "micro:bit")       # Zeile einmal sichtbar machen
    _select(dlg, ziel)
    erwartet = ziel == "micro:bit"
    assert dlg._microbit_mode.isHidden() is not erwartet
    assert dlg._microbit_mode_lbl.isHidden() is not erwartet
    assert dlg._port_group.isHidden() is (ziel != "ESP32-C3")
