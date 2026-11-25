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
# Sitzungsnummer hoch; alles andere erledigt die asyncio-Task _loop().

import bluetooth
import json
import sys
import uasyncio as asyncio
from micropython import const

import ble_proto as P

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

        self._ble = bluetooth.BLE()
        self._ble.active(True)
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
        else:
            self._error(P.ERR_BAD_FRAME, "Unbekannter Befehl 0x%02x." % ftype)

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
