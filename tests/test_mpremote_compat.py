"""Raw-REPL-Einstieg, der einen Reset des ESP32 beim Öffnen des Ports übersteht."""
import time

import pytest

pytest.importorskip("mpremote")

from mpremote.transport import TransportError  # noqa: E402
from mpremote.transport_serial import SerialTransport  # noqa: E402

from koalino import mpremote_compat  # noqa: E402

BANNER = b"raw REPL; CTRL-B to exit\r\n"


class _FakeBoard:
    """Serieller Port eines Controllers, der beim Öffnen ``boot_s`` Sekunden bootet.

    Während des Bootens gehen empfangene Zeichen verloren (wie beim ESP32 im
    ROM-Bootloader). Danach verhält er sich wie die MicroPython-REPL.
    """

    def __init__(self, boot_s: float, alive: bool = True):
        self._ready_at = time.monotonic() + boot_s
        self._alive = alive
        self._out = bytearray(b"ets Jun  8 2016 00:22:57\r\nrst:0x1 (POWERON_RESET)\r\n")
        self._raw = False

    def write(self, data: bytes):
        if not self._alive or time.monotonic() < self._ready_at:
            return len(data)   # im Bootvorgang verloren
        for c in data:
            if c == 0x01:
                self._raw = True
                self._out += BANNER + b">"
            elif c == 0x04 and self._raw:
                self._out += b"OK\r\nMPY: soft reboot\r\n" + BANNER + b">"
        return len(data)

    def inWaiting(self):
        return len(self._out)

    def read(self, n=1):
        if not self._out:
            time.sleep(0.01)
            return b""
        chunk = bytes(self._out[:n])
        del self._out[:n]
        return chunk


def _transport(board):
    t = SerialTransport.__new__(SerialTransport)
    t.serial = board
    t.in_raw_repl = False
    t.is_pty = False
    return t


def test_original_scheitert_nach_reset_beim_oeffnen():
    # Belegt die Ursache: mpremote schickt Strg-A in den Bootvorgang.
    with pytest.raises(TransportError):
        _transport(_FakeBoard(boot_s=0.3)).enter_raw_repl(timeout_overall=1.5)


@pytest.mark.parametrize("soft_reset", [True, False])
def test_compat_wartet_auf_den_neustart(soft_reset):
    t = _transport(_FakeBoard(boot_s=0.3))
    mpremote_compat._enter_raw_repl(t, soft_reset=soft_reset, timeout_overall=5)
    assert t.in_raw_repl


def test_compat_ohne_reset_sofort():
    t = _transport(_FakeBoard(boot_s=0))
    start = time.monotonic()
    mpremote_compat._enter_raw_repl(t, timeout_overall=5)
    assert time.monotonic() - start < 0.5


def test_compat_gibt_nach_zeitlimit_auf():
    t = _transport(_FakeBoard(boot_s=0, alive=False))
    start = time.monotonic()
    with pytest.raises(TransportError):
        mpremote_compat._enter_raw_repl(t, timeout_overall=1.5)
    assert time.monotonic() - start < 3
