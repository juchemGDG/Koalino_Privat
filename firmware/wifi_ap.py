# wifi_ap.py
# Richtet den ESP32 / Raspberry Pi Pico (2) W als eigenen WLAN-Accesspoint ein.
# Aufgerufen von boot.py; main.py nutzt start_ap() ausserdem als Rueckfall,
# wenn im reinen Bluetooth-Modus BLE nicht startet.

import network
import time

import board_settings as cfg

AP_PASSWORD = cfg.password()

# WPA2-PSK. Die Namens-Konstante existiert nicht in jeder MicroPython-Version,
# der Zahlwert 3 (WPA2-PSK) ist aber stabil – daher mit Fallback.
AUTHMODE_WPA2_PSK = getattr(network, "AUTH_WPA2_PSK", 3)

# CYW43-"security"-Wert fuer WPA2 (AES-PSK). Neuere MicroPython-Versionen haben
# eine Konstante, sonst der feste Zahlwert aus dem CYW43-Treiber.
SECURITY_WPA2 = getattr(network.WLAN, "SEC_WPA2", 0x00400004)


def _try_config(ap, **kw):
    """Setzt eine AP-Option; False, wenn diese MicroPython-Version sie nicht kennt.

    Jede Option einzeln: Ein unbekannter Schluessel (z. B. ``authmode`` auf dem
    Pico, dort heisst er ``security``) wirft ValueError und wuerde sonst auch
    SSID und Passwort verwerfen -> AP liefe mit Standardname/-passwort.
    """
    try:
        ap.config(**kw)
        return True
    except (ValueError, TypeError):
        return False


def _apply_ap_config(ap, ssid):
    """Wendet SSID, Passwort, Sicherheit und Kanal an (idempotent)."""
    # SSID: aeltere Ports kennen nur "essid", neuere auch "ssid" (rp2: beide)
    if not _try_config(ap, essid=ssid):
        _try_config(ap, ssid=ssid)
    if cfg.IS_RP2:
        # CYW43: "security" statt "authmode"; vor dem Passwort setzen
        _try_config(ap, security=SECURITY_WPA2)
        _try_config(ap, password=AP_PASSWORD)
    else:
        _try_config(ap, password=AP_PASSWORD)
        _try_config(ap, authmode=AUTHMODE_WPA2_PSK)
    _try_config(ap, channel=cfg.ap_channel())


def _apply_radio_options(ap):
    """Sendeleistung und Client-Limit – nur wo der Port sie kennt.

    Bewusst getrennt von SSID/Passwort und gegen jeden Fehler abgesichert:
    Scheitert eine dieser Optionen (unbekannter Schluessel, Treiberfehler),
    darf das den AP nie mit falscher SSID oder ohne Passwort zuruecklassen.
    ESP32: beide Optionen. Pico (CYW43): txpower je nach MicroPython-Version,
    max_clients gibt es dort nicht.
    """
    for key, value in (("txpower", cfg.ap_txpower()), ("max_clients", cfg.MAX_CLIENTS)):
        try:
            ap.config(**{key: value})
        except Exception:
            pass


def start_ap():
    ssid = cfg.board_label()

    # Station-Modus zuerst abschalten: ein spaeterer Moduswechsel wuerde den
    # AP kurz neu starten und laufende Verbindungsversuche abbrechen.
    sta = network.WLAN(network.STA_IF)
    sta.active(False)

    ap = network.WLAN(network.AP_IF)
    if cfg.IS_RP2:
        # Pico: SSID/Passwort vor dem Aktivieren setzen (so macht es auch die
        # offizielle Doku) und danach nochmals zur Sicherheit.
        _apply_ap_config(ap, ssid)
    ap.active(True)

    # Direkt nach active(True) wirft config() auf dem C3 gelegentlich
    # "Wifi Internal Error" - der AP liefe dann mit Default-SSID/-Passwort
    # weiter. Deshalb mit kurzen Pausen erneut versuchen.
    for _ in range(5):
        try:
            _apply_ap_config(ap, ssid)
            break
        except OSError:
            time.sleep_ms(200)
    _apply_radio_options(ap)

    # WLAN-Stromsparmodus (Modem-Sleep) abschalten: Der AP verpasst sonst
    # Anmelde-Frames des iPads -> haeufige "Verbindung fehlgeschlagen"-Fehler.
    try:
        ap.config(pm=network.WLAN.PM_NONE)
    except (AttributeError, ValueError, OSError, TypeError):
        pass   # aeltere MicroPython-Version ohne pm-Option

    while not ap.active():
        pass

    print("Accesspoint aktiv")
    print("SSID:    ", _get_ssid(ap))
    print("Passwort:", AP_PASSWORD)
    for label, key in (("Kanal:   ", "channel"), ("Leistung:", "txpower")):
        try:
            print(label, ap.config(key))
        except (ValueError, OSError):
            pass
    print("IP:      ", ap.ifconfig()[0])
    return ap


def skip_wifi():
    """Reiner Bluetooth-Modus: WLAN bleibt aus.

    Hier bewusst KEIN network.WLAN(...).active(False): Schon das Anlegen der
    Schnittstelle initialisiert den WLAN-Treiber, und danach scheitert auf
    dem ESP32-C3 bluetooth.BLE().active(True) dauerhaft mit OSError EIO
    (getestet: MicroPython 1.29, ESP32-C3 Super Mini). Nach dem Einschalten
    bzw. dem Hard-Reset am Ende des Deploys ist das WLAN ohnehin aus.
    """
    print("WLAN aus (Bluetooth-Modus) – Board:", cfg.board_label())


def _get_ssid(ap):
    """Tatsaechlich aktive SSID (zur Kontrolle); Rueckgabe wie im Treiber."""
    for key in ("essid", "ssid"):
        try:
            return ap.config(key)
        except (ValueError, OSError):
            pass
    return ""

