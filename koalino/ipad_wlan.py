"""Funk-Einstellungen des iPad-Boards (firmware/boot.py): Kanal und Sendeleistung.

Spiegelt die Logik von ``boot.py``, damit der Deploy-Dialog vorher anzeigen
kann, auf welchem Kanal ein Board funken wird. Ändert sich ``boot.py``, muss
dieses Modul mitziehen (tests/test_ipad_wlan.py prüft die Konstanten).
"""
import re
from pathlib import Path

AP_CHANNELS = (1, 6, 11)

# (Beschriftung, dBm). None = Firmware-Standard (DEFAULT_TXPOWER in boot.py),
# dann wird keine ap_txpower.txt geschrieben.
TXPOWER_OPTIONS = (
    ("Niedrig – Board liegt neben dem iPad (empfohlen)", None),
    ("Mittel – bis ca. 5 m", 13.0),
    ("Hoch – volle Leistung, z. B. für Vorführungen", 20.0),
)

_DEFAULT_TXPOWER_RE = re.compile(r"^DEFAULT_TXPOWER\s*=\s*([0-9.]+)", re.M)


def board_number(name: str):
    """Ziffern am Ende des Board-Namens als Zahl ("07" -> 7, "7b-12" -> 12), sonst None."""
    m = re.search(r"([0-9]+)$", name or "")
    return int(m.group(1)) if m else None


def channel_for_name(name: str):
    """Kanal, den boot.py für diesen Namen wählt; None = hängt von der Chip-ID ab."""
    n = board_number(name)
    if n is None:
        return None
    return AP_CHANNELS[(n - 1) % len(AP_CHANNELS)]


def read_default_txpower(firmware_dir) -> float:
    """DEFAULT_TXPOWER aus boot.py (Rückfall 8.5)."""
    try:
        text = (Path(firmware_dir) / "boot.py").read_text(encoding="utf-8")
    except OSError:
        return 8.5
    m = _DEFAULT_TXPOWER_RE.search(text)
    return float(m.group(1)) if m else 8.5
