"""WLAN-Passwort des iPad-Boards (firmware/board_settings.py): Standardwert lesen und prüfen.

Das Board schreibt ein vom Standard abweichendes Passwort beim Aufspielen in
``ap_password.txt``; ``board_settings.py`` liest es von dort (siehe firmware/README.md,
Abschnitt „Sicherheit“).
"""
import re
from pathlib import Path

FALLBACK_PASSWORD = "mint2026"
MIN_LEN, MAX_LEN = 8, 63   # WPA2-PSK
_DEFAULT_RE = re.compile(r'^DEFAULT_AP_PASSWORD\s*=\s*["\']([^"\']+)["\']', re.M)


def read_default(firmware_dir) -> str:
    """Standardpasswort der Firmware (Konstante DEFAULT_AP_PASSWORD).

    Seit dem Bluetooth-Umbau steht sie in board_settings.py, davor in boot.py.
    """
    for name in ("board_settings.py", "boot.py"):
        try:
            text = (Path(firmware_dir) / name).read_text(encoding="utf-8")
        except OSError:
            continue
        m = _DEFAULT_RE.search(text)
        if m:
            return m.group(1)
    return FALLBACK_PASSWORD


def validate(password: str) -> str:
    """Leerer String = gültig, sonst eine verständliche Fehlermeldung."""
    if not (MIN_LEN <= len(password) <= MAX_LEN):
        return f"Das WLAN-Passwort muss {MIN_LEN} bis {MAX_LEN} Zeichen lang sein."
    if not password.isascii() or not password.isprintable():
        return "Bitte nur Buchstaben ohne Umlaute, Ziffern und Sonderzeichen verwenden."
    return ""
