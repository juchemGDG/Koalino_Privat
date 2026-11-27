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
    return types.SimpleNamespace(ble=ble, svc=svc, board=board, mod=ble_service)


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
    step(env)   # MTU 23: INFO braucht mehr als 8 Notifications (ein Durchlauf)
    info = as_json(received(env), P.EV_INFO)[0]
    assert info["proto"] == 1 and info["name"] == "NIT-ESP32-01" and not info["authorized"]
    assert info["features"] == ["files"]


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


# ── Dateien (Merkmal "files") ─────────────────────────────────────────────
@pytest.fixture
def fenv(env, tmp_path, monkeypatch):
    """Board-Dateisystem in tmp_path; os.ilistdir wie unter MicroPython nachgebaut."""
    import os as real_os
    root = tmp_path / "board"
    root.mkdir()
    for name in ("boot.py", "main.py", "ble_service.py", "ble_proto.py", "ap_password.txt"):
        (root / name).write_text("# Firmware\n")
    (root / "www").mkdir()
    (root / "www" / "app.js").write_text("//\n")

    def ilistdir(path):
        for e in real_os.scandir(path):
            if e.is_dir():
                yield (e.name, 0x4000, 0)
            else:
                yield (e.name, 0x8000, 0, e.stat().st_size)

    shim = types.SimpleNamespace(
        stat=real_os.stat, statvfs=real_os.statvfs, mkdir=real_os.mkdir, remove=real_os.remove,
        rmdir=real_os.rmdir, rename=real_os.rename, ilistdir=ilistdir)
    monkeypatch.setattr(env.mod, "os", shim)
    env.svc._root = str(root)
    env.root = root
    login(env)
    return env


def cmd(env, ftype, payload=b""):
    """Befehl schicken und alle Antworten abholen."""
    write(env, P.encode_frame(ftype, payload), size=182)
    for _ in range(200):
        step(env)
        if not env.svc._out:
            break
    return received(env)


def error_code(frames):
    errors = as_json(frames, P.EV_ERROR)
    return errors[0]["code"] if errors else None


def read_all(env, path, length=4096):
    data, offset = b"", 0
    while True:
        frames = cmd(env, P.CMD_READ, json.dumps({"path": path, "offset": offset, "length": length}))
        ((t, payload),) = frames
        assert t == P.EV_DATA
        off, size, chunk = P.decode_data(payload)
        assert off == offset and len(chunk) <= min(length, P.MAX_READ_CHUNK)
        data += chunk
        offset += len(chunk)
        if offset >= size or not chunk:
            return data, size


def put(env, path, content, piece=P.MAX_WRITE_CHUNK):
    sizes = []
    for off in range(0, max(len(content), 1), piece):
        last = off + piece >= len(content)
        frames = cmd(env, P.CMD_WRITE, P.encode_write(off, last, path, content[off:off + piece]))
        if error_code(frames):
            return error_code(frames), sizes
        sizes.append(as_json(frames, P.EV_DONE)[0]["size"])
    return None, sizes


def test_file_commands_require_login(env):
    connect(env)
    for ftype, payload in ((P.CMD_LIST, b""), (P.CMD_DELETE, b"/x"),
                           (P.CMD_WRITE, P.encode_write(0, True, "/x", b"1"))):
        write(env, P.encode_frame(ftype, payload))
        step(env)
        assert error_code(received(env)) == P.ERR_AUTH


def test_list_root(fenv):
    (fenv.root / "messung.csv").write_bytes(b"1;2\n" * 10)
    (fenv.root / "lib").mkdir()
    files = as_json(cmd(fenv, P.CMD_LIST, b""), P.EV_FILES)[0]
    assert files["path"] == "/" and files["free"] > 0 and "truncated" not in files
    entries = {e["name"]: e for e in files["entries"]}
    assert entries["messung.csv"] == {"name": "messung.csv", "size": 40, "dir": False}
    assert entries["lib"] == {"name": "lib", "size": 0, "dir": True}


def test_list_subdir_and_not_found(fenv):
    (fenv.root / "lib").mkdir()
    (fenv.root / "lib" / "a.py").write_text("x=1\n")
    files = as_json(cmd(fenv, P.CMD_LIST, b"lib/"), P.EV_FILES)[0]
    assert files["path"] == "/lib" and files["entries"] == [{"name": "a.py", "size": 4, "dir": False}]
    assert error_code(cmd(fenv, P.CMD_LIST, b"/gibtsnicht")) == P.ERR_NOT_FOUND
    assert error_code(cmd(fenv, P.CMD_LIST, b"/boot.py")) == P.ERR_NOT_FOUND
    assert error_code(cmd(fenv, P.CMD_LIST, b"/lib/..")) == P.ERR_NOT_FOUND


def test_list_truncated(fenv):
    (fenv.root / "viel").mkdir()
    for i in range(300):
        (fenv.root / "viel" / ("messung_mit_langem_namen_%03d.csv" % i)).write_text("1")
    frames = cmd(fenv, P.CMD_LIST, b"/viel")
    files = as_json(frames, P.EV_FILES)[0]
    assert files["truncated"] is True and 0 < len(files["entries"]) < 300
    assert len(frames[0][1]) < 8500


def test_read_byte_exact_in_chunks(fenv):
    content = b"".join(("%d;%d;Grüße 🐨\n" % (i, i * i)).encode() for i in range(500))
    (fenv.root / "messung.csv").write_bytes(content)
    data, size = read_all(fenv, "messung.csv")
    assert data == content and size == len(content)
    data, _ = read_all(fenv, "/messung.csv", length=1000)   # krumme Stücke, mitten in Zeichen
    assert data == content
    data, _ = read_all(fenv, "/messung.csv", length=100000)  # Board begrenzt auf 4096
    assert data == content


def test_read_past_end_and_errors(fenv):
    (fenv.root / "a.txt").write_bytes(b"abc")
    ((t, payload),) = cmd(fenv, P.CMD_READ, json.dumps({"path": "/a.txt", "offset": 3, "length": 10}))
    assert P.decode_data(payload) == (3, 3, b"")
    ((t, payload),) = cmd(fenv, P.CMD_READ, json.dumps({"path": "/a.txt", "offset": 99, "length": 10}))
    assert P.decode_data(payload) == (99, 3, b"")
    req = lambda **kw: json.dumps(dict({"path": "/a.txt", "offset": 0, "length": 10}, **kw))
    assert error_code(cmd(fenv, P.CMD_READ, req(path="/gibtsnicht.csv"))) == P.ERR_NOT_FOUND
    assert error_code(cmd(fenv, P.CMD_READ, req(path="/www"))) == P.ERR_NOT_FOUND
    assert error_code(cmd(fenv, P.CMD_READ, req(path="../a.txt"))) == P.ERR_NOT_FOUND
    assert error_code(cmd(fenv, P.CMD_READ, req(offset=-1))) == P.ERR_BAD_FRAME
    assert error_code(cmd(fenv, P.CMD_READ, b"{kaputt")) == P.ERR_BAD_FRAME
    assert error_code(cmd(fenv, P.CMD_READ, json.dumps({"path": "/a.txt"}))) == P.ERR_BAD_FRAME
    # Lesen geschützter Dateien ist erlaubt
    data, _ = read_all(fenv, "/ap_password.txt")
    assert data == b"# Firmware\n"


def test_read_data_respects_mtu(fenv):
    (fenv.root / "a.bin").write_bytes(bytes(range(256)) * 16)
    write(fenv, P.encode_frame(P.CMD_READ, json.dumps({"path": "/a.bin", "offset": 0, "length": 4096})))
    for _ in range(10):
        step(fenv)
    assert all(len(n) <= 182 for n in fenv.ble.notified)   # MTU 185 aus login()
    ((t, payload),) = received(fenv)
    assert P.decode_data(payload) == (0, 4096, bytes(range(256)) * 16)


def test_write_multi_chunk_creates_dirs_and_replaces(fenv):
    content = bytes(range(256)) * 41   # 10496 Bytes: drei Stücke
    err, sizes = put(fenv, "/lib/nit/nit_test.py", content)
    assert err is None and sizes == [4096, 8192, 10496]
    target = fenv.root / "lib" / "nit" / "nit_test.py"
    assert target.read_bytes() == content
    assert not (fenv.root / "lib" / "nit" / "nit_test.py.part").exists()
    err, sizes = put(fenv, "lib//nit/nit_test.py", b"neu")   # ersetzt die alte Datei
    assert err is None and sizes == [3] and target.read_bytes() == b"neu"
    assert sorted(p.name for p in target.parent.iterdir()) == ["nit_test.py"]


def test_write_empty_file(fenv):
    frames = cmd(fenv, P.CMD_WRITE, P.encode_write(0, True, "/leer.txt"))
    assert as_json(frames, P.EV_DONE) == [{"path": "/leer.txt", "size": 0}]
    assert (fenv.root / "leer.txt").read_bytes() == b""


def test_write_wrong_offset_is_bad_frame(fenv):
    assert error_code(cmd(fenv, P.CMD_WRITE, P.encode_write(10, True, "/a.py", b"x"))) == P.ERR_BAD_FRAME
    cmd(fenv, P.CMD_WRITE, P.encode_write(0, False, "/a.py", b"1234"))
    assert error_code(cmd(fenv, P.CMD_WRITE, P.encode_write(3, True, "/a.py", b"x"))) == P.ERR_BAD_FRAME
    assert error_code(cmd(fenv, P.CMD_WRITE, P.encode_write(4, True, "/b.py", b"x"))) == P.ERR_BAD_FRAME
    frames = cmd(fenv, P.CMD_WRITE, P.encode_write(4, True, "/a.py", b"5"))   # richtiges Stück geht weiter
    assert as_json(frames, P.EV_DONE) == [{"path": "/a.py", "size": 5}]
    assert (fenv.root / "a.py").read_bytes() == b"12345"
    assert error_code(cmd(fenv, P.CMD_WRITE, b"\x00\x00\x00\x00\x01\x09/a")) == P.ERR_BAD_FRAME


def test_disconnect_mid_write_keeps_old_file(fenv):
    (fenv.root / "a.py").write_bytes(b"alt")
    cmd(fenv, P.CMD_WRITE, P.encode_write(0, False, "/a.py", b"neu" * 100))
    assert (fenv.root / "a.py.part").exists()
    fenv.ble.handler(2, (1, 0, b"\x00" * 6))
    step(fenv)
    assert fenv.svc._wfile is None
    assert (fenv.root / "a.py").read_bytes() == b"alt"
    assert not (fenv.root / "a.py.part").exists()
    login(fenv)   # Board weiter erreichbar, Fortsetzen ohne Neubeginn geht nicht
    assert error_code(cmd(fenv, P.CMD_WRITE, P.encode_write(300, True, "/a.py", b"x"))) == P.ERR_BAD_FRAME


@pytest.mark.parametrize("errno,code", [(28, P.ERR_FULL), (5, P.ERR_IO)])
def test_write_errors(fenv, monkeypatch, errno, code):
    class Broken:
        def __init__(self, f):
            self.f = f

        def write(self, data):
            raise OSError(errno, "kaputt")

        def close(self):
            self.f.close()

    monkeypatch.setattr(fenv.mod, "open", lambda p, m="r": Broken(open(p, m)), raising=False)
    (fenv.root / "a.py").write_bytes(b"alt")
    assert error_code(cmd(fenv, P.CMD_WRITE, P.encode_write(0, True, "/a.py", b"neu"))) == code
    assert (fenv.root / "a.py").read_bytes() == b"alt"
    assert not (fenv.root / "a.py.part").exists() and fenv.svc._wfile is None


@pytest.mark.parametrize("path", [
    "boot.py", "/main.py", "//ble_service.py", "/ble_proto.py", "/ap_password.txt",
    "/radio_mode.txt", "/BOOT.PY", "/www", "/www/app.js", "/",
])
def test_protected_files(fenv, path):
    assert error_code(cmd(fenv, P.CMD_WRITE, P.encode_write(0, True, path, b"x"))) == P.ERR_DENIED
    assert error_code(cmd(fenv, P.CMD_DELETE, path.encode())) == P.ERR_DENIED
    assert (fenv.root / "boot.py").read_text() == "# Firmware\n"


def test_delete(fenv):
    (fenv.root / "messung.csv").write_text("1;2\n")
    (fenv.root / "lib").mkdir()
    (fenv.root / "lib" / "a.py").write_text("x")
    (fenv.root / "leer").mkdir()
    assert as_json(cmd(fenv, P.CMD_DELETE, b"messung.csv"), P.EV_DONE) == [
        {"path": "/messung.csv", "size": 0}]
    assert not (fenv.root / "messung.csv").exists()
    assert error_code(cmd(fenv, P.CMD_DELETE, b"messung.csv")) == P.ERR_NOT_FOUND
    assert error_code(cmd(fenv, P.CMD_DELETE, b"/lib")) == P.ERR_IO
    assert as_json(cmd(fenv, P.CMD_DELETE, b"/leer"), P.EV_DONE)[0]["path"] == "/leer"
    assert as_json(cmd(fenv, P.CMD_DELETE, b"/lib/a.py"), P.EV_DONE)[0]["path"] == "/lib/a.py"
    assert error_code(cmd(fenv, P.CMD_DELETE, b"\xff")) == P.ERR_BAD_FRAME


def test_busy_while_program_runs(fenv):
    (fenv.root / "a.py").write_bytes(b"alt")
    cmd(fenv, P.CMD_WRITE, P.encode_write(0, False, "/a.py", b"neu"))
    fenv.board.running = True
    for ftype, payload in ((P.CMD_LIST, b""),
                           (P.CMD_READ, json.dumps({"path": "/a.py", "offset": 0, "length": 9})),
                           (P.CMD_WRITE, P.encode_write(3, True, "/a.py", b"!")),
                           (P.CMD_DELETE, b"/a.py")):
        assert error_code(cmd(fenv, ftype, payload)) == P.ERR_BUSY
    assert (fenv.root / "a.py").read_bytes() == b"alt"
    assert not (fenv.root / "a.py.part").exists()
    fenv.board.running = False
    received(fenv)
    assert as_json(cmd(fenv, P.CMD_LIST, b""), P.EV_FILES)


def test_run_aborts_open_write(fenv):
    cmd(fenv, P.CMD_WRITE, P.encode_write(0, False, "/a.py", b"neu"))
    cmd(fenv, P.CMD_RUN, b"print(1)")
    assert fenv.board.started == ["print(1)"]
    assert not (fenv.root / "a.py.part").exists() and not (fenv.root / "a.py").exists()
