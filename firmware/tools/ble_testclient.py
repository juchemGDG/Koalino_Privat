#!/usr/bin/env python3
"""Desktop-Testclient für den Bluetooth-Dienst der Boards (Protokoll v1).

Zum Prüfen der Firmware vom Mac/PC aus, bevor es die iPad-App gibt – und als
Referenz-Implementierung der App-Seite. Wird NICHT aufs Board kopiert.

    pip install bleak
    python firmware/tools/ble_testclient.py scan
    python firmware/tools/ble_testclient.py info  --name NIT-ESP32-01
    python firmware/tools/ble_testclient.py run   programm.py --name NIT-ESP32-01 [--password ...]

Bei "run" erscheint die Konsolenausgabe live; Strg+C sendet STOP.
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


async def scan(timeout=5.0):
    found = await BleakScanner.discover(timeout=timeout, service_uuids=[P.SERVICE_UUID],
                                        return_adv=True)
    boards = sorted(((adv.rssi, adv.local_name or dev.name or "?", dev)
                     for dev, adv in found.values()), key=lambda x: -x[0])
    return boards


async def find(name):
    for rssi, board_name, dev in await scan():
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


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan", help="Boards in der Nähe auflisten (stärkstes Signal zuerst)")
    p_info = sub.add_parser("info", help="Board-Infos abrufen")
    p_info.add_argument("--name", help="z. B. NIT-ESP32-01 (sonst das nächste Board)")
    p_run = sub.add_parser("run", help="Programm ausführen und Ausgabe zeigen")
    p_run.add_argument("file")
    p_run.add_argument("--name", help="z. B. NIT-ESP32-01 (sonst das nächste Board)")
    p_run.add_argument("--password", default=DEFAULT_PASSWORD)
    args = ap.parse_args()
    handler = {"scan": cmd_scan, "info": cmd_info, "run": cmd_run}[args.cmd]
    try:
        asyncio.run(handler(args))
    except KeyboardInterrupt:
        pass
    except RuntimeError as e:
        sys.exit("Fehler: {}".format(e))


if __name__ == "__main__":
    main()
