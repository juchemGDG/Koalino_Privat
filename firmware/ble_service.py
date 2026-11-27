# ble_service.py
# Bluetooth-LE-Dienst fuer die Koalino-iPad-App: dieselben Funktionen wie die
# Weboberflaeche (Programm ausfuehren, stoppen, Konsolenausgabe), aber ohne
# WLAN – das iPad bleibt im Schul-WLAN. Protokoll: ble_proto.py und
# docs/ble_protokoll.md.
#
# Gestartet von main.py (Funkmodus "ble" oder "both"). Haelt hoechstens eine
# Verbindung; waehrend sie besteht, wirbt das Board nicht (andere iPads sehen
# es dann nicht in der Liste – gewollt: ein Board, ein iPad).
#
# Nebenlaeufigkeit: Der BLE-IRQ-Handler laeuft ueber den MicroPython-Scheduler
# zwischen beliebigen Bytecodes. Er haengt empfangene Bytes nur an eine Liste
# an (append/pop sind atomar) und zaehlt bei Verbindungswechseln eine
# Sitzungsnummer hoch; alles andere erledigt die asyncio-Task _loop() –
# auch die Dateibefehle (LIST/READ/WRITE/DELETE), nie der IRQ-Handler.
#
# Dateien: hoechstens ein Stueck (4 KB) liegt im RAM. WRITE schreibt in
# <pfad>.part und benennt erst nach dem letzten Stueck um; bricht die
# Verbindung ab, bleibt die alte Datei unveraendert.

import bluetooth
import json
import os
import sys
import uasyncio as asyncio
from micropython import const

import ble_proto as P

_S_IFDIR = const(0x4000)
_ENOENT = const(2)
_EEXIST = const(17)
_ENOSPC = const(28)
_MAX_LIST_JSON = const(8000)   # FILES-Antwort darueber kuerzen ("truncated")

# Ohne diese Dateien waere das Board nicht mehr per WLAN/BLE erreichbar
# (oder liefe mit anderem Namen/Passwort/Funkmodus): WRITE/DELETE -> "denied".
_PROTECTED = (
    "/boot.py", "/main.py", "/ble_service.py", "/ble_proto.py",
    "/wifi_ap.py", "/board_settings.py",
    "/ap_password.txt", "/ap_name.txt", "/ap_txpower.txt", "/radio_mode.txt",
)
_PROTECTED_DIRS = ("/www",)   # Weboberflaeche (WLAN-Editor)

_MSG_BUSY = "Gerade läuft ein Programm. Bitte erst stoppen."
_MSG_NOT_FOUND = "Die Datei gibt es auf dem Board nicht."
_MSG_DENIED = "Diese Datei gehört zur Board-Software und kann nicht geändert werden."
_MSG_FULL = "Der Speicher des Boards ist voll."


def _is_protected(path):
    """path normalisiert. Auch "/" und die geschuetzten Ordner selbst."""
    low = path.lower()   # FAT-Dateisysteme ignorieren Gross-/Kleinschreibung
    if low == "/" or low in _PROTECTED:
        return True
    for d in _PROTECTED_DIRS:
        if low == d or low.startswith(d + "/"):
            return True
    return False


def _errno(e):
    return e.args[0] if e.args else 0

_IRQ_CENTRAL_CONNECT = const(1)
_IRQ_CENTRAL_DISCONNECT = const(2)
_IRQ_GATTS_WRITE = const(3)
_IRQ_MTU_EXCHANGED = const(21)

_FLAG_READ = const(0x0002)
_FLAG_WRITE_NO_RESPONSE = const(0x0004)
_FLAG_WRITE = const(0x0008)
_FLAG_NOTIFY = const(0x0010)

_ADV_INTERVAL_US = const(100000)   # 100 ms: schnell gefunden, moderater Funkverkehr
_RX_BUFFER = const(1024)           # Puffer der RX-Charakteristik (Append-Modus)
_OUT_QUEUE_LIMIT = const(4096)     # ab hier keine weitere Ausgabe nachladen
_OUT_BATCH = const(2048)           # hoechstens so viel Ausgabe pro Durchlauf
_NOTIFY_PER_LOOP = const(8)
_POLL_MS = const(20)
_WRONG_PASSWORD_DELAY_MS = const(500)   # bremst Durchprobieren von Passwoertern

def _adv_field(adv_type, value):
    return bytes((len(value) + 1, adv_type)) + value


class BoardService:
    def __init__(self, name, password, start_program, request_stop, is_running, snapshot):
        self._name = name
        self._password = password
        self._start_program = start_program
        self._request_stop = request_stop
        self._is_running = is_running
        self._snapshot = snapshot

        # vom IRQ-Handler geschrieben
        self._conn = None
        self._session = 0
        self._chunks = []
        self._mtu = 23

        # nur von der Task benutzt (pro Verbindung zurueckgesetzt)
        self._seen_session = 0
        self._reader = P.FrameReader(P.MAX_CODE_SIZE)
        self._out = bytearray()
        self._authorized = False
        self._since = 0
        self._was_running = False
        self._root = ""        # Praefix fuer Dateipfade (nur Tests setzen ihn)
        self._wpath = None     # laufendes WRITE: Pfad (normalisiert) ...
        self._wfile = None     # ... offene <pfad>.part ...
        self._wsize = 0        # ... und bisher geschriebene Bytes

        self._ble = bluetooth.BLE()
        self._ble.active(True)   # EIO auf dem C3, wenn das WLAN angehalten wurde (wifi_ap.skip_wifi)
        for key, value in (("gap_name", name), ("mtu", 247)):
            try:
                self._ble.config(**{key: value})
            except Exception:
                pass   # aeltere Firmware: Standardwerte (MTU 23 funktioniert auch)
        self._ble.irq(self._irq)
        service = (bluetooth.UUID(P.SERVICE_UUID), (
            (bluetooth.UUID(P.RX_UUID), _FLAG_WRITE | _FLAG_WRITE_NO_RESPONSE),
            (bluetooth.UUID(P.TX_UUID), _FLAG_READ | _FLAG_NOTIFY),
        ))
        ((self._rx, self._tx),) = self._ble.gatts_register_services((service,))
        # Append-Modus: Writes, die vor dem naechsten Auslesen eintreffen,
        # werden angehaengt statt ueberschrieben (Frame-Grenzen stehen im Strom).
        self._ble.gatts_set_buffer(self._rx, _RX_BUFFER, True)

        # Werbung: Flags + Dienst-UUID (21 Bytes); Name in der Scan-Antwort
        self._adv = (_adv_field(0x01, b"\x06")
                     + _adv_field(0x07, bytes(bluetooth.UUID(P.SERVICE_UUID))))
        raw = name.encode()
        self._resp = _adv_field(0x09, raw) if len(raw) <= 29 else _adv_field(0x08, raw[:29])
        self._advertise()

    # ── IRQ (Scheduler-Kontext: kurz halten) ─────────────────────────────────
    def _irq(self, event, data):
        if event == _IRQ_CENTRAL_CONNECT:
            conn, _, _ = data
            self._chunks = []
            self._mtu = 23
            self._conn = conn
            self._session += 1
        elif event == _IRQ_CENTRAL_DISCONNECT:
            conn, _, _ = data
            if conn == self._conn:
                self._conn = None
                self._session += 1
                self._advertise()
        elif event == _IRQ_GATTS_WRITE:
            conn, handle = data[0], data[1]
            if conn == self._conn and handle == self._rx:
                self._chunks.append(self._ble.gatts_read(self._rx))
        elif event == _IRQ_MTU_EXCHANGED:
            conn, mtu = data
            if conn == self._conn:
                self._mtu = mtu

    def _advertise(self):
        try:
            self._ble.gap_advertise(_ADV_INTERVAL_US, adv_data=self._adv, resp_data=self._resp)
        except OSError as e:
            print("BLE-Werbung fehlgeschlagen:", e)

    # ── Task ─────────────────────────────────────────────────────────────────
    async def loop(self):
        while True:
            try:
                await self._step()
            except Exception as e:
                print("BLE-Fehler:", e)
            await asyncio.sleep_ms(_POLL_MS)

    async def _step(self):
        if self._session != self._seen_session:
            self._seen_session = self._session
            self._abort_write()   # abgebrochene Uebertragung: alte Datei bleibt
            self._reader.reset()
            self._out = bytearray()
            self._authorized = False
            self._since = 0
        if self._conn is None:
            return
        while self._chunks:
            self._reader.feed(self._chunks.pop(0))
        while True:
            frame = self._reader.next_frame()
            if frame is None:
                break
            await self._handle(frame[0], frame[1])
        self._pump_output()
        self._flush()

    async def _handle(self, ftype, payload):
        if ftype is None:
            self._error(P.ERR_TOO_LARGE,
                        "Das Programm ist zu groß (höchstens %d KB)." % (P.MAX_CODE_SIZE // 1024))
        elif ftype == P.CMD_INFO:
            self._send_info()
        elif ftype == P.CMD_PING:
            self._send(P.EV_PONG, payload)
        elif ftype == P.CMD_HELLO:
            if payload == self._password.encode():
                self._authorized = True
                self._since = 0   # bisherige Ausgabe (z. B. nach Neuverbindung) nachliefern
                self._was_running = self._is_running()
                self._send_info()
            else:
                self._authorized = False
                await asyncio.sleep_ms(_WRONG_PASSWORD_DELAY_MS)
                self._error(P.ERR_AUTH, "Falsches Passwort.")
        elif not self._authorized:
            self._error(P.ERR_AUTH, "Bitte zuerst mit dem Passwort anmelden.")
        elif ftype == P.CMD_RUN:
            try:
                code = payload.decode("utf-8")
            except Exception:
                self._error(P.ERR_ENCODING, "Der Programmtext ist kein gültiges UTF-8.")
                return
            self._abort_write()   # das Programm soll keine halbe .part-Datei sehen
            err = self._start_program(code)
            if err:
                self._error(P.ERR_BUSY, err)
            else:
                self._since = 0
                self._was_running = True
                self._status(True, False)
        elif ftype == P.CMD_STOP:
            reset = await self._request_stop()
            self._was_running = False
            self._pump_output()
            self._status(False, reset)
            self._flush()   # vor dem Neustart noch rausschicken (reset_soon wartet 300 ms)
        elif ftype in (P.CMD_LIST, P.CMD_READ, P.CMD_WRITE, P.CMD_DELETE):
            if self._is_running():
                # Das Programm koennte dieselben Dateien gerade schreiben.
                self._abort_write()
                self._error(P.ERR_BUSY, _MSG_BUSY)
            elif ftype == P.CMD_LIST:
                self._cmd_list(payload)
            elif ftype == P.CMD_READ:
                self._cmd_read(payload)
            elif ftype == P.CMD_WRITE:
                self._cmd_write(payload)
            else:
                self._cmd_delete(payload)
        else:
            self._error(P.ERR_BAD_FRAME, "Unbekannter Befehl 0x%02x." % ftype)

    # ── Dateien (Merkmal "files") ────────────────────────────────────────────
    def _fs(self, path):
        return self._root + path

    def _path_arg(self, raw):
        """Pfad aus Nutzdaten -> normalisiert; None nach gesendetem Fehler."""
        try:
            text = bytes(raw).decode("utf-8")
        except Exception:
            self._error(P.ERR_BAD_FRAME, "Der Dateiname ist kein gültiges UTF-8.")
            return None
        try:
            return P.normalize_path(text)
        except ValueError:
            self._error(P.ERR_NOT_FOUND, _MSG_NOT_FOUND)
            return None

    def _stat(self, path):
        """os.stat oder None, wenn es den Pfad nicht gibt."""
        try:
            return os.stat(self._fs(path))
        except OSError:
            return None

    def _cmd_list(self, payload):
        path = self._path_arg(payload)
        if path is None:
            return
        st = self._stat(path)
        if st is None or not st[0] & _S_IFDIR:
            self._error(P.ERR_NOT_FOUND, "Diesen Ordner gibt es auf dem Board nicht.")
            return
        entries = []
        used = 0
        truncated = False
        base = self._fs(path).rstrip("/") + "/"
        try:
            for item in os.ilistdir(self._fs(path)):
                name = item[0]
                if name in (".", ".."):
                    continue
                is_dir = bool(item[1] & _S_IFDIR)
                size = 0
                if not is_dir:
                    if len(item) > 3 and item[3] >= 0:
                        size = item[3]
                    else:
                        try:
                            size = os.stat(base + name)[6]
                        except OSError:
                            pass
                entry = {"name": name, "size": size, "dir": is_dir}
                used += len(json.dumps(entry)) + 2
                if used > _MAX_LIST_JSON:
                    truncated = True
                    break
                entries.append(entry)
        except OSError:
            self._error(P.ERR_IO, "Der Ordner konnte nicht gelesen werden.")
            return
        result = {"path": path}
        try:
            vfs = os.statvfs(self._fs("/"))
            result["free"] = vfs[4] * vfs[1]   # f_bavail * f_frsize
        except Exception:
            pass
        result["entries"] = entries
        if truncated:
            result["truncated"] = True
        self._send_json(P.EV_FILES, result)

    def _cmd_read(self, payload):
        try:
            req = json.loads(bytes(payload).decode("utf-8"))
            path = req["path"]
            offset = req["offset"]
            length = req["length"]
            ok = (isinstance(path, str) and isinstance(offset, int) and isinstance(length, int)
                  and offset >= 0 and length >= 0)
        except Exception:
            ok = False
        if not ok:
            self._error(P.ERR_BAD_FRAME, "Die Leseanfrage ist ungültig.")
            return
        try:
            path = P.normalize_path(path)
        except ValueError:
            self._error(P.ERR_NOT_FOUND, _MSG_NOT_FOUND)
            return
        st = self._stat(path)
        if st is None or st[0] & _S_IFDIR:
            self._error(P.ERR_NOT_FOUND, _MSG_NOT_FOUND)
            return
        size = st[6]
        n = min(length, P.MAX_READ_CHUNK)
        try:
            with open(self._fs(path), "rb") as f:   # kein Zustand zwischen zwei READs
                if offset < size and n:
                    f.seek(offset)
                    chunk = f.read(n)
                else:
                    chunk = b""
        except OSError:
            self._error(P.ERR_IO, "Die Datei konnte nicht gelesen werden.")
            return
        # binaer, nicht ueber utf8_chunks: darf mitten in einem Zeichen enden
        self._send(P.EV_DATA, P.encode_data(offset, size, chunk))

    def _abort_write(self):
        """Offene .part-Datei schliessen und loeschen (alte Datei bleibt)."""
        if self._wfile is not None:
            try:
                self._wfile.close()
            except OSError:
                pass
            try:
                os.remove(self._fs(self._wpath + ".part"))
            except OSError:
                pass
        self._wpath = None
        self._wfile = None
        self._wsize = 0

    def _makedirs(self, path):
        """Legt die Ordner oberhalb von path Schritt fuer Schritt an."""
        parts = path.split("/")[1:-1]
        cur = ""
        for seg in parts:
            cur += "/" + seg
            try:
                os.mkdir(self._fs(cur))
            except OSError as e:
                if _errno(e) != _EEXIST:
                    raise

    def _write_failed(self, e):
        full = _errno(e) == _ENOSPC
        self._abort_write()
        if full:
            self._error(P.ERR_FULL, _MSG_FULL)
        else:
            self._error(P.ERR_IO, "Die Datei konnte nicht geschrieben werden.")

    def _cmd_write(self, payload):
        try:
            offset, last, raw_path, data = P.decode_write(memoryview(payload))
        except ValueError:
            self._error(P.ERR_BAD_FRAME, "Das Dateistück ist kaputt.")
            return
        try:
            path = P.normalize_path(raw_path)
        except ValueError:
            self._error(P.ERR_NOT_FOUND, _MSG_NOT_FOUND)
            return
        if _is_protected(path):
            self._error(P.ERR_DENIED, _MSG_DENIED)
            return
        # Groessere Stuecke als MAX_WRITE_CHUNK nehmen wir an, soweit der
        # FrameReader sie durchlaesst (MAX_CODE_SIZE): sie liegen schon im RAM.
        if offset == 0:
            self._abort_write()   # neue Uebertragung (alte .part wird ueberschrieben)
            try:
                self._makedirs(path)
                self._wfile = open(self._fs(path + ".part"), "wb")
            except OSError as e:
                self._wfile = None
                self._write_failed(e)
                return
            self._wpath = path
            self._wsize = 0
        elif self._wfile is None or path != self._wpath or offset != self._wsize:
            self._error(P.ERR_BAD_FRAME, "Das Dateistück passt nicht zur bisherigen Übertragung.")
            return
        try:
            if len(data):
                self._wfile.write(data)
            self._wsize += len(data)
            if last:
                self._wfile.close()   # bleibt bis nach rename gemerkt: bei Fehler .part loeschen
                try:
                    os.remove(self._fs(path))
                except OSError as e:
                    if _errno(e) != _ENOENT:
                        raise
                os.rename(self._fs(path + ".part"), self._fs(path))
        except OSError as e:
            self._write_failed(e)
            return
        size = self._wsize
        if last:
            self._wpath = None
            self._wfile = None
            self._wsize = 0
        self._send_json(P.EV_DONE, {"path": path, "size": size})

    def _cmd_delete(self, payload):
        path = self._path_arg(payload)
        if path is None:
            return
        if _is_protected(path):
            self._error(P.ERR_DENIED, _MSG_DENIED)
            return
        st = self._stat(path)
        if st is None:
            self._error(P.ERR_NOT_FOUND, _MSG_NOT_FOUND)
            return
        if path == self._wpath:
            self._abort_write()
        try:
            if st[0] & _S_IFDIR:
                os.rmdir(self._fs(path))
            else:
                os.remove(self._fs(path))
        except OSError:
            if st[0] & _S_IFDIR:
                self._error(P.ERR_IO, "Der Ordner ist nicht leer.")
            else:
                self._error(P.ERR_IO, "Die Datei konnte nicht gelöscht werden.")
            return
        self._send_json(P.EV_DONE, {"path": path, "size": 0})

    # ── Senden ───────────────────────────────────────────────────────────────
    def _send(self, ftype, payload=b""):
        self._out.extend(P.encode_frame(ftype, payload))

    def _send_json(self, ftype, obj):
        self._send(ftype, json.dumps(obj))

    def _error(self, code, message):
        self._send_json(P.EV_ERROR, {"code": code, "message": message})

    def _status(self, running, reset):
        self._send_json(P.EV_STATUS, {"running": running, "reset": reset})

    def _send_info(self):
        self._send_json(P.EV_INFO, {
            "proto": P.PROTO_VERSION,
            "name": self._name,
            "platform": sys.platform,
            "micropython": ".".join(str(x) for x in sys.implementation.version[:3]),
            "authorized": self._authorized,
            "running": self._is_running(),
            "max_code": P.MAX_CODE_SIZE,
            "features": P.FEATURES,
        })

    def _pump_output(self):
        """Neue Konsolenzeilen als EV_OUTPUT; meldet das Programmende per EV_STATUS."""
        if not self._authorized or len(self._out) > _OUT_QUEUE_LIMIT:
            return
        lines, total = self._snapshot(self._since)
        if total < self._since:            # Puffer wurde geleert (neuer Programmstart)
            self._since = 0
            lines, total = self._snapshot(0)
        first = total - len(lines)         # absoluter Index von lines[0]
        taken = 0
        size = 0
        while taken < len(lines) and size < _OUT_BATCH:
            size += len(lines[taken])
            taken += 1
        if taken:
            text = "".join(lines[:taken]).encode("utf-8")
            for part in P.utf8_chunks(text, P.MAX_OUTPUT_PAYLOAD):
                self._send(P.EV_OUTPUT, part)
        self._since = first + taken
        running = self._is_running()
        if self._was_running and not running and self._since >= total:
            self._status(False, False)    # Programm hat sich selbst beendet
        self._was_running = running

    def _flush(self):
        if self._conn is None or not self._out:
            return
        size = max(20, self._mtu - 3)
        for _ in range(_NOTIFY_PER_LOOP):
            if not self._out:
                break
            chunk = self._out[:size]
            try:
                self._ble.gatts_notify(self._conn, self._tx, chunk)
            except OSError:
                break   # Sendepuffer voll – im naechsten Durchlauf weiter
            self._out = self._out[len(chunk):]


_service = None


def start(name, password, start_program, request_stop, is_running, snapshot):
    """Startet Werbung und GATT-Dienst; die Verarbeitung laeuft als asyncio-Task."""
    global _service
    _service = BoardService(name, password, start_program, request_stop, is_running, snapshot)
    asyncio.create_task(_service.loop())
    print("Bluetooth aktiv:", name)
