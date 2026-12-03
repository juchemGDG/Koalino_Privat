"""Koalino-Seite der Bluetooth-Verbindung (koalino/ble_board.py).

Gegenstelle ist der echte Board-Dienst aus firmware/ble_service.py; nachgebaut
sind nur das Funkmodul (test_ble_service.env) und die Programmausführung.
"""
import os
import queue
import subprocess
import types

import pytest
from test_ble_service import env, step, write  # noqa: F401  (env ist eine Fixture)

pytest.importorskip("PyQt6.QtCore")   # fehlt in der GitHub-Testumgebung
from koalino import ble_board as B  # noqa: E402

PORT = "ble:NIT-ESP32-01"
MP = ["python", "-m", "mpremote", "connect", PORT]
TRACE = ('Traceback (most recent call last):\n  File "<string>", line 2, in <module>\n'
         "ZeroDivisionError: divide by zero\n")


class FakeLink:
    def __init__(self, env):
        self.env, self.opened, self.opens, self.on_idle = env, False, 0, lambda: None

    def is_open(self):
        return self.opened

    def open(self, _timeout):
        self.opened = True
        self.opens += 1
        self.env.ble.notified.clear()
        self.env.ble.handler(1, (1, 0, b""))
        step(self.env)

    def write(self, data):
        write(self.env, data)

    def read(self, _timeout):
        if not self.env.ble.notified:
            step(self.env)
        if not self.env.ble.notified:
            self.on_idle()
            raise queue.Empty
        return self.env.ble.notified.pop(0)

    def close(self):
        if self.opened:
            self.opened = False
            self.env.ble.handler(2, (1, 0, b""))


@pytest.fixture
def board(env, monkeypatch, tmp_path):  # noqa: F811
    root = tmp_path / "flash"
    root.mkdir()
    env.svc._root = str(root)
    monkeypatch.setattr(os, "ilistdir", lambda p: [
        (e.name, 0x4000 if e.is_dir() else 0x8000, 0) for e in os.scandir(p)], raising=False)
    link = FakeLink(env)
    client = B.BoardClient(link, "mint2026")
    monkeypatch.setitem(B._boards, PORT, client)

    def program(*lines):
        """Programm, das beim nächsten Leerlauf diese Ausgabe schreibt und endet."""
        def finish():
            if env.board.running:
                env.board.lines = list(lines)
                env.board.running = False
        link.on_idle = finish
    return types.SimpleNamespace(env=env, link=link, client=client, root=root, program=program)


def test_upload_list_download_delete(board, tmp_path):
    content = os.urandom(9000)
    src, dst = tmp_path / "a.bin", tmp_path / "b.bin"
    src.write_bytes(content)
    r = B.run([*MP, "cp", str(src), ":lib/a.bin", "+", "cp", str(src), ":c.bin"], text=True)
    assert (r.returncode, r.stderr) == (0, "")
    assert (board.root / "lib" / "a.bin").read_bytes() == content
    assert {e["name"] for e in board.client.list_dir()["entries"]} == {"lib", "c.bin"}
    assert B.run([*MP, "cp", ":lib/a.bin", str(dst)]).returncode == 0
    assert dst.read_bytes() == content
    assert B.run([*MP, "rm", ":c.bin"]).returncode == 0
    assert not (board.root / "c.bin").exists()
    assert board.link.opens == 1   # eine Verbindung für alles


def test_protected_file_and_unsupported_command_report_message(board, tmp_path):
    src = tmp_path / "main.py"
    src.write_text("x")
    r = B.run([*MP, "cp", str(src), ":main.py"], text=True)
    assert r.returncode == 1 and "Board-Software" in r.stderr
    r = B.run([*MP, "mip", "install", "x"])
    assert r.returncode == 1 and b"USB" in r.stderr


def test_run_separates_output_and_traceback(board):
    board.program("Hallo Tür\n", "T", TRACE)
    out = []
    err = board.client.run_code("print(1)", out.append)
    assert "".join(out) == "Hallo Tür\nT"
    assert err == TRACE.replace("<string>", "<stdin>")


def test_second_run_does_not_show_old_output(board):
    board.program("alt\n")
    board.client.run_code("a", lambda t: None)
    board.program("neu\n")
    out = []
    assert board.client.run_code("b", out.append) == ""
    assert "".join(out) == "neu\n"


def test_exec_returns_stdout(board):
    board.program("42\n")
    r = B.run([*MP, "exec", "print(42)"], text=True, timeout=5)
    assert (r.returncode, r.stdout) == (0, "42\n")


def test_stop_and_replace_running_program(board):
    board.client.run_code("while True: pass", lambda t: None, should_stop=lambda: True)
    assert board.env.board.stops == 1 and not board.env.board.running
    board.env.board.running = True   # läuft noch von vorher
    board.env.board.lines = []
    with pytest.raises(B.BoardError):
        board.client.run_code("x", lambda t: None)
    board.program("ok\n")
    out = []
    board.client.run_code("x", out.append, replace_running=True)
    assert "".join(out) == "ok\n" and board.env.board.stops == 2


def test_stop_with_board_reset_reconnects(board):
    board.env.board.reset = True
    board.client.run_code("x", lambda t: None, should_stop=lambda: True)
    assert not board.link.opened
    board.program("da\n")
    board.client.run_code("y", lambda t: None)
    assert board.link.opens == 2


def test_wrong_password(board):
    board.client._password = "falsch"
    with pytest.raises(B.BoardError, match="Falsches Passwort"):
        board.client.connect()
    assert not board.link.opened


def test_traceback_marker_split_across_chunks():
    out = []
    s = B._OutputSplitter(out.append)
    for ch in "abc T" + TRACE:
        s.feed(ch)
    assert s.finish().startswith("Traceback") and "".join(out) == "abc T"


def test_usb_commands_go_to_subprocess(monkeypatch):
    seen = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: seen.append((cmd, kw)))
    cmd = ["python", "-m", "mpremote", "connect", "/dev/cu.usb1", "exec", "pass"]
    B.run(cmd, capture_output=True, text=True, timeout=3)
    assert seen == [(cmd, {"capture_output": True, "text": True, "timeout": 3})]
