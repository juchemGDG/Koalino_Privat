"""BLE-Dienst des Boards (firmware/ble_service.py) mit nachgebautem bluetooth-Modul.

Prüft den kompletten Ablauf ohne Hardware: Werbung, Verbinden, Anmelden,
Programm starten, Ausgabe empfangen, Stopp, Trennen. Die Bytes, die der
Dienst als Notifications verschickt, werden wie in der App wieder zu Frames
zusammengesetzt.
"""
import asyncio
import json
import sys
import types
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "firmware"))
import ble_proto as P  # noqa: E402


class FakeUUID:
    def __init__(self, s):
        self.s = s

    def __bytes__(self):
        return uuid.UUID(self.s).bytes[::-1]   # wie MicroPython: little endian


class FakeBLE:
    def __init__(self):
        self.handler = None
        self.rx_pending = b""
        self.notified = []
        self.adv = []
        self.config_calls = {}
        self.services = None
        self.notify_fail = 0

    def active(self, on=None):
        return True

    def config(self, **kw):
        self.config_calls.update(kw)

    def irq(self, handler):
        self.handler = handler

    def gatts_register_services(self, services):
        self.services = services
        return ((10, 11),)

    def gatts_set_buffer(self, handle, size, append=False):
        assert handle == 10 and append

    def gap_advertise(self, interval, adv_data=None, resp_data=None):
        self.adv.append((interval, adv_data, resp_data))

    def gatts_read(self, handle):
        data, self.rx_pending = self.rx_pending, b""
        return data

    def gatts_notify(self, conn, handle, data):
        if self.notify_fail:
            self.notify_fail -= 1
            raise OSError(12)
        assert handle == 11
        self.notified.append(bytes(data))


@pytest.fixture
def env(monkeypatch):
    ble = FakeBLE()
    bt = types.SimpleNamespace(BLE=lambda: ble, UUID=FakeUUID)
    monkeypatch.setitem(sys.modules, "bluetooth", bt)
    monkeypatch.setitem(sys.modules, "micropython", types.SimpleNamespace(const=lambda x: x))

    async def sleep_ms(ms):
        await asyncio.sleep(0)
    monkeypatch.setitem(sys.modules, "uasyncio",
                        types.SimpleNamespace(sleep_ms=sleep_ms, create_task=lambda c: c.close()))
    sys.modules.pop("ble_service", None)
    import ble_service

    board = types.SimpleNamespace(lines=[], base=0, running=False, started=[], stops=0, reset=False)

    def start_program(code):
        if board.running:
            return "Es laeuft bereits ein Programm – erst Stopp."
        board.started.append(code)
        board.lines, board.base, board.running = [], 0, True
        return None

    async def request_stop():
        board.stops += 1
        board.running = False
        return board.reset

    def snapshot(since):
        total = board.base + len(board.lines)
        start = max(since - board.base, 0)
        return board.lines[start:], total

    svc = ble_service.BoardService("NIT-ESP32-01", "mint2026", start_program, request_stop,
                                   lambda: board.running, snapshot)
    return types.SimpleNamespace(ble=ble, svc=svc, board=board)


def step(env):
    asyncio.run(env.svc._step())


def connect(env, conn=1, mtu=None):
    env.ble.handler(1, (conn, 0, b"\x00" * 6))
    if mtu:
        env.ble.handler(21, (conn, mtu))
    step(env)


def write(env, data, conn=1, size=20):
    for i in range(0, len(data), size):   # wie mehrere Writes kurz hintereinander
        env.ble.rx_pending += data[i:i + size]
        env.ble.handler(3, (conn, 10))


def received(env):
    """Alle bisher empfangenen Frames (setzt den Notification-Strom zusammen)."""
    reader = P.FrameReader(max_payload=P.MAX_PAYLOAD)
    for n in env.ble.notified:
        reader.feed(n)
    out = []
    while (f := reader.next_frame()) is not None:
        out.append(f)
    env.ble.notified.clear()
    return out


def as_json(frames, ftype):
    return [json.loads(p) for t, p in frames if t == ftype]


def login(env):
    connect(env, mtu=185)
    write(env, P.encode_frame(P.CMD_HELLO, "mint2026"))
    step(env)
    return received(env)


def test_advertises_service_uuid_and_name(env):
    interval, adv, resp = env.ble.adv[-1]
    assert bytes(FakeUUID(P.SERVICE_UUID)) in adv and len(adv) <= 31
    assert resp == bytes((13, 0x09)) + b"NIT-ESP32-01"
    assert env.ble.config_calls["gap_name"] == "NIT-ESP32-01"


def test_info_without_login(env):
    connect(env)
    write(env, P.encode_frame(P.CMD_INFO))
    step(env)
    info = as_json(received(env), P.EV_INFO)[0]
    assert info["proto"] == 1 and info["name"] == "NIT-ESP32-01" and not info["authorized"]


def test_run_requires_login(env):
    connect(env)
    write(env, P.encode_frame(P.CMD_RUN, "print(1)"))
    step(env)
    assert as_json(received(env), P.EV_ERROR)[0]["code"] == P.ERR_AUTH
    assert env.board.started == []


def test_wrong_password(env):
    connect(env)
    write(env, P.encode_frame(P.CMD_HELLO, "falsch123"))
    step(env)
    assert as_json(received(env), P.EV_ERROR)[0]["code"] == P.ERR_AUTH


def test_full_session(env):
    info = as_json(login(env), P.EV_INFO)[0]
    assert info["authorized"]

    code = 'print("Grüße 🐨")\n' * 50   # > 20 Bytes: kommt in vielen Writes an
    write(env, P.encode_frame(P.CMD_RUN, code))
    step(env)
    assert env.board.started == [code]
    assert as_json(received(env), P.EV_STATUS) == [{"running": True, "reset": False}]

    env.board.lines += ["Grüße 🐨\n"] * 3
    step(env)
    frames = received(env)
    text = b"".join(p for t, p in frames if t == P.EV_OUTPUT).decode()
    assert text == "Grüße 🐨\n" * 3

    write(env, P.encode_frame(P.CMD_RUN, "print(2)"))
    step(env)
    assert as_json(received(env), P.EV_ERROR)[0]["code"] == P.ERR_BUSY

    write(env, P.encode_frame(P.CMD_STOP))
    step(env)
    assert env.board.stops == 1
    assert as_json(received(env), P.EV_STATUS) == [{"running": False, "reset": False}]


def test_program_end_reported_after_output(env):
    login(env)
    write(env, P.encode_frame(P.CMD_RUN, "print('fertig')"))
    step(env)
    received(env)
    env.board.lines.append("fertig\n")
    env.board.running = False
    step(env)
    frames = received(env)
    types_ = [t for t, _ in frames]
    assert types_ == [P.EV_OUTPUT, P.EV_STATUS]
    assert json.loads(frames[1][1]) == {"running": False, "reset": False}


def test_output_respects_mtu(env):
    login(env)   # MTU 185
    write(env, P.encode_frame(P.CMD_RUN, "x"))
    step(env)
    env.board.lines += ["a" * 100 + "\n"] * 30
    for _ in range(10):
        step(env)
    assert all(len(n) <= 182 for n in env.ble.notified)
    text = b"".join(p for t, p in received(env) if t == P.EV_OUTPUT).decode()
    assert text == ("a" * 100 + "\n") * 30


def test_notify_buffer_full_is_retried(env):
    login(env)
    env.ble.notify_fail = 1
    write(env, P.encode_frame(P.CMD_PING, b"hi"))
    step(env)   # erster Notify scheitert -> bleibt in der Warteschlange
    step(env)
    assert received(env) == [(P.EV_PONG, b"hi")]


def test_reconnect_resets_login_and_replays_output(env):
    login(env)
    write(env, P.encode_frame(P.CMD_RUN, "x"))
    step(env)
    env.board.lines += ["eins\n", "zwei\n"]
    step(env)
    received(env)
    env.ble.handler(2, (1, 0, b"\x00" * 6))   # Verbindung weg
    step(env)
    assert len(env.ble.adv) == 2               # wirbt wieder
    frames = login(env)
    text = b"".join(p for t, p in frames if t == P.EV_OUTPUT).decode()
    assert text == "eins\nzwei\n"              # Ausgabe des laufenden Programms nachgeliefert


def test_too_large_program_then_normal_use(env):
    login(env)
    data = P.encode_frame(P.CMD_RUN, b"x" * (P.MAX_CODE_SIZE + 1))
    for i in range(0, len(data), 4096):   # trifft über mehrere Durchläufe verteilt ein
        write(env, data[i:i + 4096], size=512)
        step(env)
    errors = as_json(received(env), P.EV_ERROR)
    assert [e["code"] for e in errors] == [P.ERR_TOO_LARGE]   # genau ein Fehler, kein Folgemüll
    assert env.board.started == []
    write(env, P.encode_frame(P.CMD_RUN, "print(1)"))
    step(env)
    assert env.board.started == ["print(1)"]


def test_unknown_command(env):
    login(env)
    write(env, P.encode_frame(0x7F))
    step(env)
    assert as_json(received(env), P.EV_ERROR)[0]["code"] == P.ERR_BAD_FRAME
