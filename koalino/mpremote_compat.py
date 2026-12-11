"""mpremote mit einem Raw-REPL-Einstieg, der einen Reset beim Öffnen des Ports übersteht.

Viele ESP32-DevKits (CP210x/CH340 mit Auto-Reset-Schaltung an EN/IO0) starten
neu, sobald der serielle Port geöffnet wird: Beim Öffnen setzt das Betriebssystem
DTR/RTS, und je nach Treiber (z. B. macOS mit dem Apple-CP210x-Treiber) entsteht
dabei ein kurzer Reset-Impuls. mpremote schickt Strg-C/Strg-A sofort nach dem
Öffnen – die Zeichen landen im Bootvorgang und gehen verloren. mpremote wartet
dann 10 s vergeblich auf „raw REPL“ und meldet „could not enter raw repl“. Jeder
neue Versuch öffnet den Port wieder und löst wieder einen Reset aus, deshalb
klappt es nie (Thonny dagegen wiederholt Strg-C, bis die Eingabeaufforderung kommt).

Hier wird ``SerialTransport.enter_raw_repl`` so ersetzt, dass Strg-C/Strg-A
wiederholt werden, bis der Controller antwortet. Antwortet er sofort (der Normalfall),
ändert sich nichts. Das Modul wird von ``release/launcher.py`` (App-Bundle) und im
Dev-Modus direkt als Skript gestartet, siehe ``config.tool_command``.
"""
import sys
import time

_BANNER = b"raw REPL; CTRL-B to exit\r\n"
# So lange wird pro Versuch auf die Antwort gewartet. Ein bereits laufendes
# MicroPython antwortet in Millisekunden; nach einem Reset braucht der ESP32
# etwa 1 s (beim ersten Start nach dem Flashen länger: Dateisystem anlegen).
_ATTEMPT_WINDOW = 1.0


def _enter_raw_repl(self, soft_reset=True, timeout_overall=10):
    from mpremote.transport import TransportError

    deadline = time.monotonic() + timeout_overall
    data = b""
    while True:
        self.serial.write(b"\r\x03")  # Strg-C: laufendes Programm unterbrechen
        n = self.serial.inWaiting()
        while n > 0:
            self.serial.read(n)
            n = self.serial.inWaiting()
        self.serial.write(b"\r\x01")  # Strg-A: Raw-REPL (gibt das Banner erneut aus)
        remaining = deadline - time.monotonic()
        data = self.read_until(
            1, _BANNER + b">", timeout_overall=max(0.1, min(_ATTEMPT_WINDOW, remaining)))
        if data.endswith(_BANNER + b">"):
            break
        if time.monotonic() >= deadline:
            print(data)
            raise TransportError("could not enter raw repl")

    if soft_reset:
        self.serial.write(b"\x04")  # Strg-D: Soft-Reset
        data = self.read_until(1, b"soft reboot\r\n", timeout_overall=timeout_overall)
        if not data.endswith(b"soft reboot\r\n"):
            print(data)
            raise TransportError("could not enter raw repl")
        data = self.read_until(1, _BANNER, timeout_overall=timeout_overall)
        if not data.endswith(_BANNER):
            print(data)
            raise TransportError("could not enter raw repl")

    self.in_raw_repl = True


def apply() -> None:
    from mpremote.transport_serial import SerialTransport
    SerialTransport.enter_raw_repl = _enter_raw_repl


def main() -> int:
    """``mpremote …`` mit dem robusten Raw-REPL-Einstieg ausführen."""
    apply()
    from mpremote import main as mpremote_main
    return mpremote_main.main()


if __name__ == "__main__":
    # Dev-Modus: ``python …/koalino/mpremote_compat.py mpremote <args>``. Das eigene
    # Verzeichnis nicht als Modulpfad benutzen – dort liegen Koalino-Module
    # (config.py, main.py …), die sonst Bibliotheksmodule verdecken könnten.
    import os
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != here]
    sys.argv = ["mpremote", *sys.argv[2:]]
    sys.exit(main())
