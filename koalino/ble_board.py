"""Controller über Bluetooth LE programmieren (Boards mit der Koalino-Firmware).

Ein Bluetooth-Board erscheint in der Geräte-Auswahl als Port ``ble:NIT-ESP32-01``.
Koalino ruft für Controller überall ``mpremote connect <port> …`` auf;
:func:`run` leitet diese Befehle bei einem ``ble:``-Port über das Protokoll aus
``firmware/ble_proto.py`` (Beschreibung: docs/ble_protokoll.md) um.

Aufteilung:
  BleLink      Funkverbindung (QtBluetooth), lebt im GUI-Thread
  BoardClient  Protokoll, blockierend – nur aus Hintergrund-Threads aufrufen
  run          Ersatz für subprocess.run bei mpremote-Befehlen
  BleRunner    Programmstart mit Live-Ausgabe (wie MicroPythonRunner)
"""
from __future__ import annotations

import importlib.util
import json
import queue
import re
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QThread, QTimer, pyqtSignal

PREFIX = "ble:"
CONNECT_TIMEOUT = 20      # reicht auch für ein Board, das gerade neu startet
REPLY_TIMEOUT = 10
STOP_TIMEOUT = 8          # das Board wartet selbst bis zu 3 s auf das Programm
_TRACEBACK = "Traceback (most recent call last):"


def _load_proto():
    # Eine Quelle für Board und Koalino; "firmware" liegt auch im gepackten Programm.
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    path = root / "firmware" / "ble_proto.py"
    spec = importlib.util.spec_from_file_location("koalino_ble_proto", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


P = _load_proto()


class BoardError(Exception):
    """Fehler mit deutschem Anzeigetext; ``code`` wie in EV_ERROR."""

    def __init__(self, message: str, code: str = ""):
        super().__init__(message)
        self.code = code


def is_ble(port) -> bool:
    return isinstance(port, str) and port.startswith(PREFIX)


# ──────────────────────────────────────────────────────────────────────────────
# Funkverbindung
# ──────────────────────────────────────────────────────────────────────────────
class BleLink(QObject):
    """Byte-Strom zu einem Board. Qt-Objekte fasst nur der GUI-Thread an;
    ``open``/``write``/``read``/``close`` rufen Hintergrund-Threads auf."""

    _open_req = pyqtSignal(object)   # threading.Event: Verbindungsversuch entschieden
    _write_req = pyqtSignal(bytes)
    _close_req = pyqtSignal()

    def __init__(self, device):
        super().__init__()
        self._device = device      # QBluetoothDeviceInfo
        self._ctl = None
        self._service = None
        self._rx_char = None
        self._chunks: list[bytes] = []
        self._rx: queue.Queue = queue.Queue()
        self._settled = threading.Event()
        self._written = threading.Event()
        self._is_open = False
        self._shutdown = False
        queued = Qt.ConnectionType.QueuedConnection
        self._open_req.connect(self._do_open, queued)
        self._write_req.connect(self._do_write, queued)
        self._close_req.connect(self._do_close, queued)

    # ── Hintergrund-Threads ──────────────────────────────────────────────
    def is_open(self) -> bool:
        return self._is_open

    def open(self, timeout: float):
        deadline = time.monotonic() + timeout
        while not self._shutdown:
            # Eigenes Event je Versuch: ein noch ausstehendes close() entscheidet ihn nicht.
            settled = threading.Event()
            self._open_req.emit(settled)
            while not (settled.wait(0.2) or self._shutdown or time.monotonic() > deadline):
                pass
            if self._is_open:
                return
            self._close_req.emit()
            if time.monotonic() + 1 > deadline:
                break
            time.sleep(1)   # z. B. startet das Board gerade neu
        raise BoardError("Das Board ist per Bluetooth nicht erreichbar. Ist es eingeschaltet, "
                         "in der Nähe und nicht mit einem anderen Gerät verbunden?", "connect")

    def write(self, data: bytes):
        self._written.clear()
        if self._is_open:
            self._write_req.emit(data)
            self._written.wait(10 + len(data) / 400)
        if not self._is_open or not self._written.is_set():
            self.close()
            raise BoardError("Die Bluetooth-Verbindung wurde unterbrochen.", "connect")

    def read(self, timeout: float) -> bytes | None:
        """Nächstes Stück; None = getrennt; queue.Empty = nichts angekommen."""
        return self._rx.get(timeout=max(0.0, timeout)) if timeout > 0 else self._rx.get_nowait()

    def close(self):
        self._is_open = False
        self._close_req.emit()

    def shutdown(self):
        """Beim Beenden (GUI-Thread): trennen und wartende Threads sofort wecken."""
        self._shutdown = True
        self._do_close()

    # ── GUI-Thread ───────────────────────────────────────────────────────
    def _do_open(self, settled):
        self._do_close()
        self._settled = settled
        if self._shutdown:
            return
        from PyQt6.QtBluetooth import QLowEnergyController
        while not self._rx.empty():
            self._rx.get_nowait()
        ctl = QLowEnergyController.createCentral(self._device, self)
        self._ctl = ctl
        # Signale eines bereits abgelösten Controllers ignorieren
        ctl.connected.connect(lambda: ctl.discoverServices() if ctl is self._ctl else None)
        ctl.discoveryFinished.connect(lambda: self._on_services(ctl))
        ctl.disconnected.connect(lambda: self._lost(ctl))
        ctl.errorOccurred.connect(lambda _e: self._lost(ctl))
        ctl.connectToDevice()

    def _on_services(self, ctl):
        if ctl is not self._ctl:
            return
        from PyQt6.QtBluetooth import QBluetoothUuid, QLowEnergyService
        service = ctl.createServiceObject(QBluetoothUuid(P.SERVICE_UUID), self)
        if service is None:
            self._lost(ctl)
            return
        self._service = service
        rx_uuid, tx_uuid = QBluetoothUuid(P.RX_UUID), QBluetoothUuid(P.TX_UUID)

        def on_state(state):
            if ctl is not self._ctl or state != QLowEnergyService.ServiceState.RemoteServiceDiscovered:
                return
            self._rx_char = service.characteristic(rx_uuid)
            cccd = service.characteristic(tx_uuid).descriptor(
                QBluetoothUuid(QBluetoothUuid.DescriptorType.ClientCharacteristicConfiguration))
            if not self._rx_char.isValid() or not cccd.isValid():
                self._lost(ctl)
                return
            service.writeDescriptor(cccd, b"\x01\x00")   # Benachrichtigungen einschalten

        def on_ready(*_):
            if ctl is self._ctl:
                self._is_open = True
                self._settled.set()

        service.stateChanged.connect(on_state)
        service.descriptorWritten.connect(on_ready)
        service.characteristicChanged.connect(
            lambda _c, value: self._rx.put(bytes(value)) if ctl is self._ctl else None)
        service.characteristicWritten.connect(
            lambda *_: self._write_next() if ctl is self._ctl else None)
        service.errorOccurred.connect(lambda _e: self._lost(ctl))
        service.discoverDetails()

    def _do_write(self, data: bytes):
        if self._ctl is None or not self._is_open:
            self._written.set()
            return
        mtu = self._ctl.mtu()
        self._chunks = P.split_stream(data, min(244, max(20, mtu - 3)))
        self._write_next()

    def _write_next(self):
        if self._chunks:
            self._service.writeCharacteristic(self._rx_char, self._chunks.pop(0))   # mit Antwort
        else:
            self._written.set()

    def _lost(self, ctl):
        if ctl is self._ctl:
            self._do_close()

    def _do_close(self):
        ctl, service = self._ctl, self._service
        self._ctl = self._service = self._rx_char = None
        self._chunks = []
        self._is_open = False
        self._rx.put(None)
        self._written.set()
        self._settled.set()
        if ctl is not None:
            ctl.disconnectFromDevice()
            # Verzögert löschen: wir stecken evtl. in einem Signal dieser Objekte.
            QTimer.singleShot(2000, ctl.deleteLater)
            if service is not None:
                QTimer.singleShot(1900, service.deleteLater)


# ──────────────────────────────────────────────────────────────────────────────
# Protokoll
# ──────────────────────────────────────────────────────────────────────────────
class _OutputSplitter:
    """Trennt Programmausgabe und Fehlermeldung: Das Board schickt beides in einem Strom."""

    def __init__(self, emit):
        self._emit = emit
        self._held = ""      # Textende, das der Anfang von _TRACEBACK sein könnte
        self.error = ""

    def feed(self, text: str):
        if self.error:
            self.error += text
            return
        text = self._held + text
        self._held = ""
        i = text.find(_TRACEBACK)
        if i >= 0:
            self.error = text[i:]
            text = text[:i]
        else:
            for n in range(min(len(text), len(_TRACEBACK) - 1), 0, -1):
                if _TRACEBACK.startswith(text[-n:]):
                    text, self._held = text[:-n], text[-n:]
                    break
        if text:
            self._emit(text)

    def finish(self) -> str:
        """Rest ausgeben; liefert die Fehlermeldung ("" = keine)."""
        if self._held:
            self._emit(self._held)
            self._held = ""
        # exec() auf dem Board meldet "<string>"; Koalino kennt "<stdin>" (Raw-REPL).
        return self.error.replace('File "<string>"', 'File "<stdin>"')


class BoardClient:
    """Befehle an ein Board. Jede Methode blockiert; immer nur ein Vorgang gleichzeitig."""

    def __init__(self, link, password: str):
        self._link = link
        self._password = password
        self._lock = threading.Lock()
        self._reader = P.FrameReader(max_payload=P.MAX_PAYLOAD)
        self._authorized = False
        self.info: dict = {}

    # ── Grundlagen ───────────────────────────────────────────────────────
    @contextmanager
    def _session(self):
        """Verbunden, angemeldet und exklusiv."""
        if not self._lock.acquire(timeout=15):
            raise BoardError("Das Board ist gerade beschäftigt. Bitte kurz warten.", P.ERR_BUSY)
        try:
            if not (self._link.is_open() and self._authorized):
                self._login()
            yield
        except queue.Empty:
            self._drop()   # sonst käme die verspätete Antwort beim nächsten Befehl an
            raise BoardError("Das Board antwortet nicht.", "timeout") from None
        finally:
            self._lock.release()

    def _login(self):
        self._authorized = False
        self._link.open(CONNECT_TIMEOUT)
        self._reader.reset()
        try:
            self._send(P.CMD_HELLO, self._password)
            self.info = json.loads(self._expect(P.EV_INFO))
            if self.info.get("proto") != P.PROTO_VERSION:
                raise BoardError("Die Software auf dem Board passt nicht zu dieser Koalino-Version. "
                                 "Bitte per USB neu aufspielen.", "proto")
        except BoardError:
            self._drop()
            raise
        self._authorized = True

    def _drop(self):
        self._authorized = False
        self._link.close()

    def _send(self, ftype: int, payload=b""):
        self._link.write(P.encode_frame(ftype, payload))

    def _next(self, timeout: float):
        deadline = time.monotonic() + timeout
        while (frame := self._reader.next_frame()) is None:
            data = self._link.read(deadline - time.monotonic())
            if data is None:
                self._authorized = False
                raise BoardError("Die Bluetooth-Verbindung wurde unterbrochen.", "connect")
            self._reader.feed(data)
        return frame

    def _expect(self, ftype: int, timeout: float = REPLY_TIMEOUT) -> bytes:
        deadline = time.monotonic() + timeout
        while True:
            got, payload = self._next(deadline - time.monotonic())
            if got == P.EV_ERROR:
                err = json.loads(payload)
                raise BoardError(err.get("message") or "Fehler auf dem Board.", err.get("code", ""))
            if got == ftype:
                return payload

    def _need_files(self):
        if "files" not in self.info.get("features", []):
            raise BoardError("Die Software auf dem Board kann noch keine Dateien übertragen. "
                             "Bitte per USB neu aufspielen.", "features")

    # ── Befehle ──────────────────────────────────────────────────────────
    def connect(self):
        with self._session():
            pass

    def disconnect_if_idle(self):
        """Verbindung freigeben, damit andere das Board finden (auch aus dem GUI-Thread)."""
        if self._lock.acquire(blocking=False):
            try:
                self._drop()
            finally:
                self._lock.release()

    def list_dir(self, path: str = "") -> dict:
        with self._session():
            self._need_files()
            self._send(P.CMD_LIST, path)
            return json.loads(self._expect(P.EV_FILES))

    def read_file(self, path: str) -> bytes:
        data = bytearray()
        with self._session():
            self._need_files()
            while True:
                self._send(P.CMD_READ, json.dumps(
                    {"path": path, "offset": len(data), "length": P.MAX_READ_CHUNK}))
                offset, size, chunk = P.decode_data(self._expect(P.EV_DATA))
                if offset != len(data):
                    raise BoardError("Die Datei kam unvollständig an.", P.ERR_IO)
                data += chunk
                if len(data) >= size or not chunk:
                    return bytes(data)

    def write_file(self, path: str, content: bytes):
        offset = 0
        with self._session():
            self._need_files()
            while True:
                piece = content[offset:offset + P.MAX_WRITE_CHUNK]
                last = offset + len(piece) >= len(content)
                self._send(P.CMD_WRITE, P.encode_write(offset, last, path, piece))
                self._expect(P.EV_DONE)
                offset += len(piece)
                if last:
                    return

    def delete(self, path: str):
        with self._session():
            self._need_files()
            self._send(P.CMD_DELETE, path)
            self._expect(P.EV_DONE)

    def run_code(self, code: str, on_output, should_stop=lambda: False,
                 replace_running: bool = False) -> str:
        """Programm ausführen, bis es endet. Rückgabe: Fehlermeldung des Programms oder "".

        ``replace_running``: ein noch laufendes Programm vorher stoppen.
        """
        if len(code.encode("utf-8")) > P.MAX_CODE_SIZE:
            raise BoardError(f"Das Programm ist zu groß für Bluetooth (höchstens "
                             f"{P.MAX_CODE_SIZE // 1024} KB).", P.ERR_TOO_LARGE)
        out = _OutputSplitter(on_output)
        with self._session():
            try:
                self._start(code)
            except BoardError as e:
                if e.code != P.ERR_BUSY or not replace_running:
                    raise
                self._stop_program()
                if not self._authorized:   # Board startet neu
                    time.sleep(1)
                    self._login()
                self._start(code)
            while True:
                if should_stop():
                    self._stop_program(out.feed)
                    break
                try:
                    ftype, payload = self._next(0.2)
                except queue.Empty:
                    continue
                if ftype == P.EV_OUTPUT:
                    out.feed(payload.decode("utf-8", "replace"))
                elif ftype == P.EV_STATUS and not json.loads(payload)["running"]:
                    break
        return out.finish()

    def _start(self, code: str):
        self._send(P.CMD_RUN, code)
        # Alte Ausgabe und ein verspätetes „beendet“ vom vorigen Lauf überspringen
        while not json.loads(self._expect(P.EV_STATUS))["running"]:
            pass

    def _stop_program(self, on_output=lambda _t: None):
        self._send(P.CMD_STOP)
        deadline = time.monotonic() + STOP_TIMEOUT
        while True:
            ftype, payload = self._next(deadline - time.monotonic())
            if ftype == P.EV_OUTPUT:
                on_output(payload.decode("utf-8", "replace"))
            elif ftype == P.EV_STATUS:
                status = json.loads(payload)
                if not status["running"]:
                    if status.get("reset"):
                        self._drop()
                    return


# ──────────────────────────────────────────────────────────────────────────────
# Bekannte Boards
# ──────────────────────────────────────────────────────────────────────────────
_boards: dict[str, BoardClient] = {}
_links: dict[str, BleLink] = {}


def register(name: str, device, password: str) -> str:
    """Board bekannt machen (GUI-Thread); liefert den Port ``ble:<name>``."""
    port = PREFIX + name
    old = _links.get(port)
    if old is not None:
        old.shutdown()
    _links[port] = BleLink(device)
    _boards[port] = BoardClient(_links[port], password)
    return port


def client(port: str) -> BoardClient:
    try:
        return _boards[port]
    except KeyError:
        raise BoardError("Das Bluetooth-Board ist nicht mehr verbunden.", "connect") from None


def release_others(port) -> None:
    """Alle Boards außer ``port`` freigeben."""
    for p, c in _boards.items():
        if p != port:
            c.disconnect_if_idle()


def shutdown() -> None:
    for link in _links.values():
        link.shutdown()


# ──────────────────────────────────────────────────────────────────────────────
# mpremote-Befehle
# ──────────────────────────────────────────────────────────────────────────────
def _split_command(cmd) -> tuple[str, list[str]] | None:
    """(port, argumente) eines mpremote-Befehls an ein Bluetooth-Board, sonst None."""
    cmd = list(cmd)
    if "mpremote" in cmd:
        rest = cmd[cmd.index("mpremote") + 1:]
        if len(rest) > 2 and rest[0] == "connect" and is_ble(rest[1]):
            return rest[1], rest[2:]
    return None


def is_ble_command(cmd) -> bool:
    return _split_command(cmd) is not None


def _execute(board: BoardClient, args: list[str], timeout) -> tuple[str, str]:
    """Ein einzelner mpremote-Befehl; Rückgabe (stdout, Fehlermeldung des Programms)."""
    op = args[0]
    if op == "cp" and len(args) == 3:
        src, dst = args[1:]
        if dst.startswith(":"):
            board.write_file(dst[1:], Path(src).read_bytes())
        else:
            Path(dst).write_bytes(board.read_file(src[1:]))
        return "", ""
    if op == "rm" and len(args) == 2:
        board.delete(args[1][1:])
        return "", ""
    if op == "mkdir" and len(args) == 2:
        return "", ""   # WRITE legt fehlende Ordner selbst an
    if op == "reset":
        try:
            board.run_code("import machine\nmachine.reset()", lambda _t: None, replace_running=True)
        except BoardError as e:
            if e.code != "connect":   # die Verbindung bricht beim Neustart erwartungsgemäß ab
                raise
        return "", ""
    if op == "exec" and len(args) == 2:
        out: list[str] = []
        end = time.monotonic() + timeout if timeout else None
        err = board.run_code(args[1], out.append,
                             lambda: end is not None and time.monotonic() > end)
        if end is not None and time.monotonic() > end:
            raise subprocess.TimeoutExpired("mpremote", timeout)
        return "".join(out), err
    raise BoardError("Das geht nur mit USB-Kabel, nicht über Bluetooth.", "unsupported")


def run(cmd, *, text: bool = False, timeout=None, **kwargs) -> subprocess.CompletedProcess:
    """Wie ``subprocess.run``; mpremote-Befehle an Bluetooth-Boards gehen über Funk."""
    target = _split_command(cmd)
    if target is None:
        return subprocess.run(cmd, text=text, timeout=timeout, **kwargs)
    port, args = target
    rc, stdout, stderr = 0, "", ""
    try:
        board = client(port)
        while args and not rc:
            end = args.index("+") if "+" in args else len(args)
            out, stderr = _execute(board, args[:end], timeout)
            stdout += out
            rc = 1 if stderr else 0
            args = args[end + 1:]
    except (BoardError, OSError, ValueError) as e:
        rc, stderr = 1, f"{e}\n"
    if not text:
        stdout, stderr = stdout.encode("utf-8"), stderr.encode("utf-8")
    return subprocess.CompletedProcess(cmd, rc, stdout, stderr)


# ──────────────────────────────────────────────────────────────────────────────
# Programmstart
# ──────────────────────────────────────────────────────────────────────────────
class BleRunner(QThread):
    """Startet ein Programm über Bluetooth; Schnittstelle wie MicroPythonRunner."""

    output = pyqtSignal(str, str)   # (text, kind)
    finished_run = pyqtSignal(int)

    def __init__(self, port: str, script_path: str):
        super().__init__()
        self._port = port
        self._script_path = script_path
        self._abort = threading.Event()

    def send_input(self, _text: str):
        self.output.emit("⚠  Eingaben mit input() gehen nur mit USB-Kabel.\n", "stderr")

    def terminate_process(self):
        self._abort.set()

    def run(self):
        try:
            code = Path(self._script_path).read_text(encoding="utf-8")
            if re.search(r"^[^#\n]*\binput\s*\(", code, re.M):
                self.output.emit("⚠  Das Programm benutzt input(). Das geht nur mit USB-Kabel – "
                                 "über Bluetooth bleibt es dort stehen.\n", "stdout")
            error = client(self._port).run_code(
                code, lambda t: self.output.emit(t, "stdout"), self._abort.is_set,
                replace_running=True)
            if error and not self._abort.is_set():
                self.output.emit(error, "stderr")
            self.finished_run.emit(1 if error else 0)
        except (BoardError, OSError, ValueError) as e:
            self.output.emit(f"⚠  {e}\n", "stderr")
            self.finished_run.emit(1)
