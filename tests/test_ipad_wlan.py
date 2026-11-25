"""Funk-Einstellungen des iPad-Boards: Kanalwahl, Sendeleistung, DNS-Antworten.

main.py startet beim Import sofort den Webserver, board_settings.py braucht
die MicroPython-Module machine/ubinascii; deshalb werden die zu testenden
Funktionen per ast herausgelöst und einzeln ausgeführt. So wird der echte Firmware-Code geprüft, nicht eine Kopie.
"""
import ast
import re
import struct
from pathlib import Path

import pytest

from koalino import ipad_wlan

FW = Path(__file__).resolve().parent.parent / "firmware"


def _load(filename, names, extra_globals=None):
    """Führt nur die genannten Top-Level-Funktionen/Zuweisungen einer Datei aus."""
    tree = ast.parse((FW / filename).read_text(encoding="utf-8"))
    keep = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            keep.append(node)
        elif isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id in names for t in node.targets):
            keep.append(node)
    ns = dict(extra_globals or {})
    exec(compile(ast.Module(body=keep, type_ignores=[]), filename, "exec"), ns)
    return ns


# ── Kanal und Sendeleistung ────────────────────────────────────────────────
@pytest.mark.parametrize("name,expected", [
    ("01", 1), ("02", 6), ("03", 11), ("04", 1), ("12", 11),
    ("7b-05", 6), ("Raum3-10", 1), ("0", 11),
    ("", None), ("Gruen", None), ("A1B", None),
])
def test_channel_for_name(name, expected):
    assert ipad_wlan.channel_for_name(name) == expected


@pytest.mark.parametrize("name", ["01", "7b-12", "abc", "", "Raum3-10", "0"])
def test_board_number_matches_firmware(name):
    fw = _load("board_settings.py", {"board_number"})
    assert fw["board_number"](name) == ipad_wlan.board_number(name)


def test_constants_match_boot_py():
    fw = _load("board_settings.py", {"AP_CHANNELS", "DEFAULT_TXPOWER", "MAX_CLIENTS",
                                     "RADIO_MODES", "DEFAULT_RADIO_MODE"})
    assert tuple(fw["AP_CHANNELS"]) == ipad_wlan.AP_CHANNELS
    assert fw["DEFAULT_TXPOWER"] == ipad_wlan.read_default_txpower(FW)
    assert fw["MAX_CLIENTS"] >= 2   # 1 sperrt iPads aus, die sich neu verbinden
    assert fw["DEFAULT_RADIO_MODE"] == ipad_wlan.DEFAULT_RADIO_MODE
    assert {m for _l, m in ipad_wlan.RADIO_MODE_OPTIONS} == set(fw["RADIO_MODES"])


def test_txpower_options_in_firmware_range():
    for _label, dbm in ipad_wlan.TXPOWER_OPTIONS:
        assert dbm is None or 2 <= dbm <= 20   # sonst ignoriert die Firmware den Wert


def test_read_default_txpower_fallback(tmp_path):
    assert ipad_wlan.read_default_txpower(tmp_path) == 8.5


# ── DNS-Antworten (main.dns_reply) ─────────────────────────────────────────
IP = bytes([192, 168, 4, 1])


@pytest.fixture(scope="module")
def dns_reply():
    return _load("main.py", {"dns_reply", "DNS_TTL"})["dns_reply"]


def _query(name, qtype=1, txid=0x1234, flags=0x0100, extra=b"", arcount=0):
    q = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\x00"
    header = struct.pack(">HHHHHH", txid, flags, 1, 0, 0, arcount)
    return header + q + struct.pack(">HH", qtype, 1) + extra


def test_dns_a_record(dns_reply):
    req = _query("captive.apple.com")
    resp = dns_reply(req, IP)
    txid, flags, qd, an, ns, ar = struct.unpack(">HHHHHH", resp[:12])
    assert (txid, qd, an, ns, ar) == (0x1234, 1, 1, 0, 0)
    assert flags & 0x8000 and flags & 0x000F == 0   # Antwort, NOERROR
    assert resp[12:len(req)] == req[12:]             # Frage unverändert
    assert resp[-4:] == IP
    assert resp[-10:-6] == b"\x00\x00\x00\x3c"       # TTL 60 s


def test_dns_aaaa_is_empty_noerror(dns_reply):
    resp = dns_reply(_query("captive.apple.com", qtype=28), IP)
    _, flags, qd, an, _, _ = struct.unpack(">HHHHHH", resp[:12])
    assert (qd, an, flags & 0x000F) == (1, 0, 0)


def test_dns_ignores_edns_additional_record(dns_reply):
    opt = b"\x00\x00\x29\x10\x00\x00\x00\x00\x00\x00\x00"   # OPT-RR (EDNS0)
    req = _query("example.org", extra=opt, arcount=1)
    resp = dns_reply(req, IP)
    assert struct.unpack(">H", resp[10:12])[0] == 0     # kein Additional in der Antwort
    assert resp[-4:] == IP and opt not in resp


@pytest.mark.parametrize("req", [
    b"",
    b"\x00" * 11,
    _query("x.de", flags=0x8180),            # selbst schon eine Antwort
    _query("x.de", flags=0x2800),            # Opcode UPDATE
    _query("x.de")[:-3],                     # abgeschnitten
    struct.pack(">HHHHHH", 1, 0x0100, 2, 0, 0, 0) + b"\x01a\x00\x00\x01\x00\x01",
])
def test_dns_rejects_odd_packets(dns_reply, req):
    assert dns_reply(req, IP) is None


# ── Prüfanfragen der Betriebssysteme ───────────────────────────────────────
def test_probe_responses_present():
    text = (FW / "main.py").read_text(encoding="utf-8")
    for path in ("/hotspot-detect.html", "/generate_204", "/connecttest.txt"):
        assert re.search(re.escape('"%s"' % path), text), path
    assert "asyncio.create_task(dns_server())" in text


def test_boot_py_uses_settings_and_wifi_ap():
    text = (FW / "boot.py").read_text(encoding="utf-8")
    assert "board_settings.wifi_enabled()" in text and "wifi_ap.start_ap()" in text
