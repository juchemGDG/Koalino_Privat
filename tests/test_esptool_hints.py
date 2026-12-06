"""Flash-Konsole: esptool-Ausgabe deuten und Lösungswege anbieten."""
import pytest

pytest.importorskip("PyQt6.QtWidgets")

from koalino.micropython_dialogs import (  # noqa: E402
    BOOT_MODE_HELP, _esptool_connected, esptool_error_hint,
)


@pytest.mark.parametrize("line", [
    "Connected to ESP32-C3 on /dev/cu.usbmodem1101:",        # esptool v5
    "Chip type:          ESP32-C3 (QFN32) (revision v0.4)",  # esptool v5
    "Chip is ESP32-C3 (QFN32) (revision v0.4)",              # esptool v4
])
def test_verbunden_erkannt(line):
    assert _esptool_connected(line)


@pytest.mark.parametrize("line", ["Connecting.......", "esptool v5.7.0", "Serial port COM3:"])
def test_noch_nicht_verbunden(line):
    assert not _esptool_connected(line)


def test_keine_verbindung_erklaert_beide_tastenvarianten():
    out = ("Connecting.......\n"
           "A fatal error occurred: Failed to connect to ESP32-C3: No serial data received.")
    msg = esptool_error_hint(2, out)
    assert "Code 2" in msg
    assert BOOT_MODE_HELP in msg
    assert "zwei Tasten" in msg and "nur einer Taste" in msg


def test_falsches_board():
    out = "A fatal error occurred: This chip is ESP32-S3, not ESP32-C3. Wrong chip argument?"
    msg = esptool_error_hint(2, out)
    assert "Falsches Board" in msg and "ESP32-S3" in msg
    assert BOOT_MODE_HELP not in msg


def test_port_belegt():
    out = "A serial exception error occurred: could not open port /dev/cu.usbmodem1101: [Errno 16] Resource busy"
    assert "belegt" in esptool_error_hint(1, out)


def test_unbekannter_fehler_bleibt_kurz():
    assert esptool_error_hint(1, "irgendwas") == "Fehler (Code 1)"
