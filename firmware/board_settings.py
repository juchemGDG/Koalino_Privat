# board_settings.py
# Einstellungen dieses Boards, beim Aufspielen von Koalino als kleine
# Textdateien gesetzt. Gemeinsam genutzt von boot.py (WLAN-Accesspoint) und
# main.py / ble_service.py (Bluetooth). Keine Seiteneffekte beim Import.

import machine
import ubinascii
import sys

DEFAULT_AP_PASSWORD = "mint2026"   # min. 8 Zeichen fuer WPA2; oeffentlich im Repo, daher je Klasse aendern
PASSWORD_FILE = "ap_password.txt"   # optional, beim Deploy gesetztes WLAN-Passwort
NAME_FILE = "ap_name.txt"           # optionaler, beim Deploy gesetzter Board-Name

# Nur die drei ueberlappungsfreien 2,4-GHz-Kanaele. Jedes Board waehlt fest
# einen davon: Im Klassensatz verteilen sich die APs so auf drei Kanaele, statt
# sich alle auf einem Kanal gegenseitig zu stoeren (haeufigste Ursache fuer
# "Verbindung fehlgeschlagen" auf dem iPad). Mit Boardnummer: 01 -> 1, 02 -> 6,
# 03 -> 11, 04 -> 1 ... – nebeneinander ausgeteilte Boards funken so garantiert
# auf verschiedenen Kanaelen. Ohne Nummer entscheidet die Chip-ID.
AP_CHANNELS = (1, 6, 11)

# Sendeleistung in dBm. Das iPad liegt direkt neben dem Board; volle Leistung
# (ca. 20 dBm) stoert nur die Nachbar-Boards. Viele ESP32-C3-Mini-Boards mit
# knapper Antenne laufen mit reduzierter Leistung zudem stabiler.
DEFAULT_TXPOWER = 8.5
TXPOWER_FILE = "ap_txpower.txt"   # optional, beim Deploy gesetzt (z. B. "13")

# Hoechstens zwei Geraete gleichzeitig: das iPad der Schuelerin/des Schuelers
# und ggf. die Lehrkraft. Mit 1 wuerde ein iPad, das sich neu verbindet,
# abgewiesen, solange die alte Anmeldung noch nicht abgelaufen ist.
MAX_CLIENTS = 2

# Funkmodus: "wifi" = Accesspoint + Weboberflaeche (Safari),
# "ble" = nur Bluetooth (Koalino-iPad-App), "both" = beides.
RADIO_MODES = ("wifi", "ble", "both")
DEFAULT_RADIO_MODE = "wifi"
RADIO_MODE_FILE = "radio_mode.txt"

# Raspberry Pi Pico (W): Port "rp2", WLAN-Chip CYW43
IS_RP2 = (sys.platform == "rp2")
BOARD_PREFIX = "NIT-PICO-" if IS_RP2 else "NIT-ESP32-"


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def password():
    """Passwort aus ap_password.txt; fehlt die Datei oder ist es ungueltig, der Standard.

    WPA2 verlangt 8 bis 63 Zeichen - ein zu kurzes Passwort wuerde den AP sonst
    gar nicht starten lassen. Bluetooth nutzt dasselbe Passwort.
    """
    pw = _read(PASSWORD_FILE)
    return pw if 8 <= len(pw) <= 63 else DEFAULT_AP_PASSWORD


def board_name():
    """Inhalt von ap_name.txt oder "" (kein Name gesetzt)."""
    return _read(NAME_FILE)


def board_label():
    """SSID bzw. Bluetooth-Name dieses Boards.

    Reihenfolge fuer eindeutige Namen im Klassensatz:
      1. Inhalt von ``ap_name.txt`` (beim Aufspielen gesetzt) -> NIT-ESP32-<Name>
         bzw. NIT-PICO-<Name>
      2. sonst automatisch die letzten 4 Hex-Stellen der eindeutigen Chip-ID
         -> z. B. NIT-ESP32-A1B2 (nie zwei gleiche Namen, auch ohne Konfiguration)
    """
    name = board_name()
    if not name:
        name = ubinascii.hexlify(machine.unique_id()).decode().upper()[-4:]
    return BOARD_PREFIX + name


def board_number(name):
    """Ziffern am Ende des Board-Namens als Zahl ("07" -> 7, "7b-12" -> 12), sonst None."""
    i = len(name)
    while i > 0 and name[i - 1] in "0123456789":
        i -= 1
    digits = name[i:]
    return int(digits) if digits else None


def ap_channel():
    """Fester Kanal (1, 6 oder 11): aus der Boardnummer, sonst aus der Chip-ID."""
    n = board_number(board_name())
    if n is not None:
        return AP_CHANNELS[(n - 1) % len(AP_CHANNELS)]
    return AP_CHANNELS[machine.unique_id()[-1] % len(AP_CHANNELS)]


def ap_txpower():
    """Sendeleistung in dBm aus ap_txpower.txt (2 bis 20), sonst DEFAULT_TXPOWER."""
    try:
        value = float(_read(TXPOWER_FILE))
    except ValueError:
        return DEFAULT_TXPOWER
    return value if 2 <= value <= 20 else DEFAULT_TXPOWER


def radio_mode():
    """"wifi", "ble" oder "both" aus radio_mode.txt, sonst DEFAULT_RADIO_MODE."""
    mode = _read(RADIO_MODE_FILE).lower()
    return mode if mode in RADIO_MODES else DEFAULT_RADIO_MODE


def wifi_enabled():
    return radio_mode() in ("wifi", "both")


def ble_enabled():
    return radio_mode() in ("ble", "both")
