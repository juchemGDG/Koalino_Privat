#!/usr/bin/env python3
"""Desktop-Testclient für den Bluetooth-Dienst der Boards (Protokoll v1).

Zum Prüfen der Firmware vom Mac/PC aus, bevor es die iPad-App gibt – und als
Referenz-Implementierung der App-Seite. Wird NICHT aufs Board kopiert.

    pip install bleak
    python firmware/tools/ble_testclient.py scan
    python firmware/tools/ble_testclient.py info  --name NIT-ESP32-01
    python firmware/tools/ble_testclient.py run   programm.py --name NIT-ESP32-01 [--password ...]
    python firmware/tools/ble_testclient.py ls    [/lib]              --name ...
    python firmware/tools/ble_testclient.py get   messung.csv [ziel]  --name ...
    python firmware/tools/ble_testclient.py put   nit_test.py /lib/nit_test.py --name ...
    python firmware/tools/ble_testclient.py rm    messung.csv         --name ...

Bei "run" erscheint die Konsolenausgabe live; Strg+C sendet STOP.
ls/get/put/rm brauchen ein Board mit "features": ["files"] (siehe "info").
Board vorher im Koalino-Deploy-Dialog mit Verbindung "Bluetooth" oder
"WLAN und Bluetooth" bespielen.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ble_proto as P  # noqa: E402

try:
    from bleak import BleakClient, BleakScanner
except ImportError:
    sys.exit("Bitte zuerst installieren: pip install bleak")

DEFAULT_PASSWORD = "mint2026"


async def scan(timeout=6.0, want=None):
    """Boards mit unserer Dienst-UUID, stärkstes Signal zuerst.

    Der Name steht in der Scan-Antwort, die oft erst nach dem ersten
    Werbepaket kommt: Namen deshalb über alle Pakete merken. Mit ``want``
    endet die Suche, sobald dieses Board gefunden ist.
    """
    boards = {}   # Adresse -> [rssi, name, dev]
    done = asyncio.Event()

    def on_adv(dev, adv):
        if P.SERVICE_UUID not in [u.lower() for u in adv.service_uuids]:
            return
        entry = boards.setdefault(dev.address, [adv.rssi, None, dev])
        entry[0], entry[2] = adv.rssi, dev
        entry[1] = adv.local_name or dev.name or entry[1]
        if want is not None and entry[1] == want:
            done.set()

    async with BleakScanner(on_adv, service_uuids=[P.SERVICE_UUID]):
        try:
            await asyncio.wait_for(done.wait(), timeout)
        except asyncio.TimeoutError:
            pass
    return sorted(((r, n or "?", d) for r, n, d in boards.values()), key=lambda x: -x[0])


async def find(name):
    for rssi, board_name, dev in await scan(timeout=10.0 if name else 6.0, want=name):
        if name is None or board_name == name:
            return dev, board_name
    sys.exit("Kein Board gefunden" + (" mit Namen " + name if name else "") + ".")


class Session:
    def __init__(self, client):
        self.client = client
        self.reader = P.FrameReader(max_payload=P.MAX_PAYLOAD)
        self.queue = asyncio.Queue()
        self.chunk = 20

    async def start(self):
        await self.client.start_notify(P.TX_UUID, self._on_notify)
        mtu = getattr(self.client, "mtu_size", 23) or 23
        self.chunk = max(20, mtu - 3)

    def _on_notify(self, _sender, data):
        self.reader.feed(bytes(data))
        while (frame := self.reader.next_frame()) is not None:
            self.queue.put_nowait(frame)

    async def send(self, ftype, payload=b""):
        for part in P.split_stream(P.encode_frame(ftype, payload), self.chunk):
            await self.client.write_gatt_char(P.RX_UUID, part, response=True)

    async def expect(self, *types, timeout=10):
        while True:
            ftype, payload = await asyncio.wait_for(self.queue.get(), timeout)
            if ftype == P.EV_ERROR:
                err = json.loads(payload)
                raise RuntimeError("{}: {}".format(err.get("code"), err.get("message")))
            if ftype in types:
                return ftype, payload


async def cmd_scan(_args):
    boards = await scan()
    if not boards:
        print("Keine Boards gefunden.")
    for rssi, name, dev in boards:
        print("{:>5} dBm  {:<24} {}".format(rssi, name, dev.address))


async def cmd_info(args):
    dev, name = await find(args.name)
    async with BleakClient(dev) as client:
        s = Session(client)
        await s.start()
        await s.send(P.CMD_INFO)
        _, payload = await s.expect(P.EV_INFO)
        print(json.dumps(json.loads(payload), indent=2, ensure_ascii=False))


async def cmd_run(args):
    code = Path(args.file).read_text(encoding="utf-8")
    dev, name = await find(args.name)
    print("Verbinde mit", name, "…")
    async with BleakClient(dev) as client:
        s = Session(client)
        await s.start()
        await s.send(P.CMD_HELLO, args.password)
        await s.expect(P.EV_INFO)
        await s.send(P.CMD_RUN, code)
        await s.expect(P.EV_STATUS)
        print("▶ läuft (Strg+C = Stopp)\n")
        try:
            while True:
                ftype, payload = await s.queue.get()
                if ftype == P.EV_OUTPUT:
                    print(payload.decode("utf-8"), end="", flush=True)
                elif ftype == P.EV_STATUS and not json.loads(payload)["running"]:
                    print("\n■ Programm beendet")
                    return
                elif ftype == P.EV_ERROR:
                    print("\nFehler:", json.loads(payload))
        except (KeyboardInterrupt, asyncio.CancelledError):
            await s.send(P.CMD_STOP)
            _, payload = await s.expect(P.EV_STATUS)
            print("\n■ gestoppt", "(Board startet neu)" if json.loads(payload).get("reset") else "")


class files_session:
    """async with files_session(args) as s: verbunden und angemeldet."""

    def __init__(self, args):
        self.args = args
        self.client = None

    async def __aenter__(self):
        dev, name = await find(self.args.name)
        print("Verbinde mit", name, "…", file=sys.stderr)
        self.client = BleakClient(dev)
        await self.client.connect()
        s = Session(self.client)
        await s.start()
        await s.send(P.CMD_HELLO, self.args.password)
        _, payload = await s.expect(P.EV_INFO)
        if "files" not in json.loads(payload).get("features", []):
            raise RuntimeError("Die Firmware des Boards kann noch keine Dateien (bitte aktualisieren).")
        return s

    async def __aexit__(self, *exc):
        await self.client.disconnect()


def _progress(done, total, label):
    pct = 100 if not total else done * 100 // total
    print("\r{} {:>7} / {:<7} Bytes  {:3d} %".format(label, done, total, pct),
          end="", file=sys.stderr, flush=True)


async def cmd_ls(args):
    async with files_session(args) as s:
        await s.send(P.CMD_LIST, args.path)
        _, payload = await s.expect(P.EV_FILES)
    listing = json.loads(payload)
    print(listing["path"])
    for e in sorted(listing["entries"], key=lambda e: (not e["dir"], e["name"])):
        print("  {:<32} {:>9}".format(e["name"] + ("/" if e["dir"] else ""),
                                       "" if e["dir"] else e["size"]))
    if listing.get("truncated"):
        print("  … (Liste gekürzt)")
    if "free" in listing:
        print("frei: {} KB".format(listing["free"] // 1024))


async def cmd_get(args):
    target = Path(args.target or Path(args.path).name)
    data = bytearray()
    async with files_session(args) as s:
        while True:
            req = {"path": args.path, "offset": len(data), "length": P.MAX_READ_CHUNK}
            await s.send(P.CMD_READ, json.dumps(req))
            _, payload = await s.expect(P.EV_DATA)
            offset, size, chunk = P.decode_data(payload)
            if offset != len(data):
                raise RuntimeError("DATA mit falschem offset {} (erwartet {})".format(offset, len(data)))
            data += chunk
            _progress(len(data), size, "get")
            if len(data) >= size or not chunk:
                break
    print(file=sys.stderr)
    target.write_bytes(bytes(data))
    print("{} Bytes → {}".format(len(data), target))


async def cmd_put(args):
    content = Path(args.local).read_bytes()
    async with files_session(args) as s:
        offset = 0
        while True:
            piece = content[offset:offset + P.MAX_WRITE_CHUNK]
            last = offset + len(piece) >= len(content)
            await s.send(P.CMD_WRITE, P.encode_write(offset, last, args.path, piece))
            _, payload = await s.expect(P.EV_DONE)
            offset += len(piece)
            done = json.loads(payload)["size"]
            if done != offset:
                raise RuntimeError("DONE meldet {} Bytes, erwartet {}".format(done, offset))
            _progress(offset, len(content), "put")
            if last:
                break
    print(file=sys.stderr)
    print("{} Bytes → {}".format(len(content), args.path))


async def cmd_rm(args):
    async with files_session(args) as s:
        await s.send(P.CMD_DELETE, args.path)
        _, payload = await s.expect(P.EV_DONE)
    print("gelöscht:", json.loads(payload)["path"])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan", help="Boards in der Nähe auflisten (stärkstes Signal zuerst)")

    def board_args(p, password=True):
        p.add_argument("--name", help="z. B. NIT-ESP32-01 (sonst das nächste Board)")
        if password:
            p.add_argument("--password", default=DEFAULT_PASSWORD)

    board_args(sub.add_parser("info", help="Board-Infos abrufen"), password=False)
    p_run = sub.add_parser("run", help="Programm ausführen und Ausgabe zeigen")
    p_run.add_argument("file")
    board_args(p_run)
    p_ls = sub.add_parser("ls", help="Dateien eines Ordners auf dem Board auflisten")
    p_ls.add_argument("path", nargs="?", default="")
    board_args(p_ls)
    p_get = sub.add_parser("get", help="Datei vom Board holen")
    p_get.add_argument("path")
    p_get.add_argument("target", nargs="?", help="lokaler Dateiname (sonst wie auf dem Board)")
    board_args(p_get)
    p_put = sub.add_parser("put", help="Datei aufs Board spielen")
    p_put.add_argument("local")
    p_put.add_argument("path", help="Pfad auf dem Board, z. B. /lib/nit_test.py")
    board_args(p_put)
    p_rm = sub.add_parser("rm", help="Datei oder leeren Ordner auf dem Board löschen")
    p_rm.add_argument("path")
    board_args(p_rm)
    args = ap.parse_args()
    handler = {"scan": cmd_scan, "info": cmd_info, "run": cmd_run, "ls": cmd_ls,
               "get": cmd_get, "put": cmd_put, "rm": cmd_rm}[args.cmd]
    try:
        asyncio.run(handler(args))
    except KeyboardInterrupt:
        pass
    except RuntimeError as e:
        sys.exit("Fehler: {}".format(e))


if __name__ == "__main__":
    main()
