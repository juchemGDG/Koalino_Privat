#!/usr/bin/env python3
"""Erzeugt docs/ble_testvektoren.json aus firmware/ble_proto.py.

    python firmware/tools/gen_ble_testvektoren.py          # Datei neu schreiben
    python firmware/tools/gen_ble_testvektoren.py --check  # nur vergleichen (Exit 1 bei Abweichung)

Die Datei ist der Vertrag zwischen Board und iPad-App: tests/test_ble_proto.py
und die Swift-Tests der App prüfen sich gegen dieselben Hex-Werte.
Neue Vektoren nur hinten anhängen, vorhandene nicht ändern.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "firmware"))
import ble_proto as P  # noqa: E402

OUT = ROOT / "docs" / "ble_testvektoren.json"

INFO_V1 = {"proto": 1, "name": "NIT-ESP32-01", "platform": "esp32", "micropython": "1.24.1",
           "authorized": True, "running": False, "max_code": 32768}


def j(obj):
    """JSON wie auf dem Board: json.dumps mit Standardtrennern ", " und ": "."""
    return json.dumps(obj).encode("utf-8")


def build():
    frames = [
        ("HELLO mit Passwort", P.CMD_HELLO, "mint2026".encode()),
        ("RUN mit Umlauten und Emoji", P.CMD_RUN,
         'import time\nprint("Grüße vom Koala 🐨")\ntime.sleep(1)\n'.encode()),
        ("STOP ohne Nutzdaten", P.CMD_STOP, b""),
        ("INFO-Anfrage", P.CMD_INFO, b""),
        ("PING", P.CMD_PING, b"\x01\x02\x03"),
        ("Antwort INFO", P.EV_INFO, j(INFO_V1)),
        ("Ausgabe", P.EV_OUTPUT, "Grüße vom Koala 🐨\n".encode()),
        ("Status läuft", P.EV_STATUS, j({"running": True, "reset": False})),
        ("Fehler Passwort", P.EV_ERROR, j({"code": "auth", "message": "Falsches Passwort."})),
        ("PONG", P.EV_PONG, b"\x01\x02\x03"),
        ("RUN mit 300 Bytes (Länge > 255)", P.CMD_RUN, b"x" * 300),
        # ── Merkmal "files" ──
        ("LIST Wurzel", P.CMD_LIST, b""),
        ("LIST /lib", P.CMD_LIST, b"/lib"),
        ("READ ab 4096", P.CMD_READ, j({"path": "/messung.csv", "offset": 4096, "length": 4096})),
        ("DATA offset 4096, size 4100, 1;2\\n", P.EV_DATA, P.encode_data(4096, 4100, b"1;2\n")),
        ("WRITE /lib/a.py, letztes Stück, x=1\\n", P.CMD_WRITE,
         P.encode_write(0, True, "/lib/a.py", b"x=1\n")),
        ("DELETE /messung.csv", P.CMD_DELETE, b"/messung.csv"),
        ("DONE /lib/a.py size 4", P.EV_DONE, j({"path": "/lib/a.py", "size": 4})),
        ("Antwort INFO mit Merkmal files", P.EV_INFO, j(dict(INFO_V1, features=P.FEATURES))),
        ("FILES Wurzel", P.EV_FILES, j({"path": "/", "free": 1048576, "entries": [
            {"name": "messung.csv", "size": 1834, "dir": False},
            {"name": "lib", "size": 0, "dir": True}]})),
        ("Fehler Datei fehlt", P.EV_ERROR,
         j({"code": "not_found", "message": "Die Datei gibt es auf dem Board nicht."})),
    ]
    stream_frames = frames[5:9]   # INFO, Ausgabe, Status, Fehler: so wie das Board sie schickt
    stream = b"".join(P.encode_frame(t, p) for _, t, p in stream_frames)
    text = "Grüße 🐨 aus Ulm\n".encode()
    return {
        "_hinweis": "Erzeugt aus firmware/ble_proto.py. Python (tests/test_ble_proto.py) und "
                    "die iOS-App prüfen sich gegen diese Datei. Nicht von Hand ändern.",
        "proto": P.PROTO_VERSION,
        "uuids": {"service": P.SERVICE_UUID, "rx": P.RX_UUID, "tx": P.TX_UUID},
        "frames": [{"desc": d, "type": t, "payload_hex": p.hex(),
                    "frame_hex": P.encode_frame(t, p).hex()} for d, t, p in frames],
        "stream": {
            "desc": "Vier Board-Frames hintereinander, in 20-Byte-Stücke (MTU 23) zerlegt",
            "chunks_hex": [c.hex() for c in P.split_stream(stream, 20)],
            "frames": [{"type": t, "payload_hex": p.hex()} for _, t, p in stream_frames],
        },
        "utf8_chunks": [{"text_hex": text.hex(), "max_len": n,
                         "chunks_hex": [c.hex() for c in P.utf8_chunks(text, n)]}
                        for n in (4, 5, 7, 240)],
        "write_decode": [
            {"desc": "Zwei Stücke, erstes nicht letztes",
             "payload_hex": P.encode_write(0, False, "/lib/nit_bme280.py", b"abc").hex(),
             "offset": 0, "last": False, "path": "/lib/nit_bme280.py", "data_hex": "616263"},
            {"desc": "Leere Datei: ein Stück, 0 Bytes",
             "payload_hex": P.encode_write(0, True, "/leer.txt").hex(),
             "offset": 0, "last": True, "path": "/leer.txt", "data_hex": ""},
        ],
    }


def main():
    text = json.dumps(build(), indent=2)
    if "--check" in sys.argv:
        same = OUT.read_text(encoding="utf-8") == text
        print("aktuell" if same else "VERALTET: bitte neu erzeugen")
        sys.exit(0 if same else 1)
    OUT.write_text(text, encoding="utf-8")
    print("geschrieben:", OUT)


if __name__ == "__main__":
    main()
