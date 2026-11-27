# main.py
# Laeuft nach boot.py. Startet einen Webserver, der
#  1) die Editor-Oberflaeche (Text, MicroPython) aus /www ausliefert
#  2) per POST /api/run Python-Code entgegennimmt und ihn in einem
#     Hintergrund-Thread ausfuehrt – print-Ausgaben und Fehler werden
#     abgefangen und in einem Ringpuffer gesammelt
#  3) per GET /api/output?since=N neue Ausgabezeilen liefert (die Weboberflaeche
#     pollt diesen Endpunkt und zeigt sie in der Konsole)
#  4) per POST /api/stop das laufende Programm kooperativ beendet (siehe unten);
#     nur wenn es nicht reagiert, bleibt als Notausgang ein Board-Reset
#  5) einen Mini-DNS-Server betreibt (jeder Name -> Board-IP) und die
#     Internet-Pruefanfragen von iOS/Android/Windows mit "alles okay"
#     beantwortet (siehe unten: kein Captive-Portal-Pop-up, kein Netzwechsel)
#  6) je nach Funkmodus (board_settings.radio_mode) zusaetzlich oder statt
#     WLAN einen Bluetooth-LE-Dienst fuer die Koalino-iPad-App startet
#     (ble_service.py) – mit denselben Funktionen: Ausfuehren, Stopp, Ausgabe
#
# Der Webserver bleibt waehrend der Ausfuehrung erreichbar (eigener Thread).
# Hinweis: Der ESP32-C3 hat nur einen Kern – ein Nutzerprogramm mit einer
# reinen Endlosschleife OHNE sleep kann den Webserver ausbremsen. In der Praxis
# enthalten Schuelerprogramme fast immer ein time.sleep(_ms), das anderen
# Tasks Rechenzeit gibt.

import uasyncio as asyncio
import os
import sys
import io
import json
import _thread
import machine
import network
import socket

STATIC_DIR = "/www"
CODE_FILE = "/user_code.py"
STOP_WAIT_MS = 3000   # so lange auf ein sauberes Ende warten, dann Reset
MAX_LINES = 800   # Ringpuffer-Groesse fuer Konsolenausgaben
MAX_BODY = 64 * 1024   # Obergrenze fuer POST-Bodies (RAM-Schutz des ESP32)

MIME_TYPES = {
    ".html": "text/html",
    ".js": "application/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".mp3": "audio/mpeg",
    ".png": "image/png",
    ".gif": "image/gif",
}

# ── Konsolen-Ausgabepuffer (thread-sicher) ────────────────────────────────
_out_lock = _thread.allocate_lock()
_out_lines = []     # gesammelte Ausgabezeilen
_out_base = 0       # wie viele Zeilen vorne bereits verworfen wurden
_running = False     # laeuft gerade ein Nutzerprogramm?


def _append(text):
    global _out_base
    with _out_lock:
        _out_lines.append(text)
        if len(_out_lines) > MAX_LINES:
            drop = len(_out_lines) - MAX_LINES
            del _out_lines[:drop]
            _out_base += drop


def _reset_output():
    global _out_base
    with _out_lock:
        _out_lines.clear()
        _out_base = 0


def _snapshot(since):
    """Liefert (neue_zeilen, gesamtzahl) ab absolutem Index ``since``."""
    with _out_lock:
        total = _out_base + len(_out_lines)
        start = since - _out_base
        if start < 0:
            start = 0
        return _out_lines[start:], total


# ── Kooperatives Beenden ──────────────────────────────────────────────────
# Ein MicroPython-Thread laesst sich nicht von aussen abbrechen. Statt das
# Board zu resetten (das WLAN verschwindet, das iPad verliert die Verbindung
# und der Browser haengt), setzt "Stopp" ein Flag. Das Nutzerprogramm prueft es
# bei jedem print() und in time.sleep*() und beendet sich dann selbst.
# Programme ganz ohne print/sleep (reine Busy-Loops) reagieren nicht -> Reset.
_stop_requested = False


class _Stopped(BaseException):
    """Beendet das Nutzerprogramm (BaseException: ein 'except Exception' faengt es nicht)."""


def _check_stop():
    if _stop_requested:
        raise _Stopped()


class _TimeProxy:
    """Ersetzt das Modul ``time`` fuer Nutzercode: sleep* ist abbrechbar."""

    def __init__(self):
        import time as _t
        self._t = _t

    def sleep_ms(self, ms):
        end = self._t.ticks_add(self._t.ticks_ms(), int(ms))
        while True:
            _check_stop()
            left = self._t.ticks_diff(end, self._t.ticks_ms())
            if left <= 0:
                return
            self._t.sleep_ms(min(left, 50))

    def sleep(self, secs):
        self.sleep_ms(int(secs * 1000))

    def sleep_us(self, us):
        _check_stop()
        self._t.sleep_us(us)

    def __getattr__(self, name):
        return getattr(self._t, name)


sys.modules["time"] = _TimeProxy()


def _user_print(*args, **kwargs):
    _check_stop()
    sep = kwargs.get("sep", " ")
    end = kwargs.get("end", "\n")
    _append(sep.join(str(a) for a in args) + end)


def _run_code(code):
    """Fuehrt den Nutzercode aus (im Hintergrund-Thread)."""
    global _running, _stop_requested
    _stop_requested = False
    _running = True
    try:
        g = {"__name__": "__main__", "print": _user_print}
        exec(code, g)
    except _Stopped:
        _append("■ Programm gestoppt\n")
    except Exception as e:
        buf = io.StringIO()
        sys.print_exception(e, buf)
        _append(buf.getvalue())
    finally:
        _running = False


# ── Gemeinsam fuer WLAN (HTTP) und Bluetooth ──────────────────────────────
def start_program(code):
    """Startet Nutzercode im Hintergrund-Thread; Rueckgabe None oder Fehlertext."""
    if _running:
        return "Es laeuft bereits ein Programm – erst Stopp."
    _reset_output()
    try:
        with open(CODE_FILE, "w") as f:
            f.write(code)
    except OSError:
        pass
    _thread.start_new_thread(_run_code, (code,))
    return None


async def request_stop():
    """Beendet das laufende Programm kooperativ; Rueckgabe True, wenn ein Reset noetig ist.

    Bei True hat der Aufrufer noch Zeit fuer eine Antwort, dann startet das
    Board neu (reset_soon).
    """
    global _stop_requested
    if not _running:
        return False
    _stop_requested = True
    waited = 0
    while _running and waited < STOP_WAIT_MS:
        await asyncio.sleep_ms(50)
        waited += 50
    if not _running:
        return False
    asyncio.create_task(reset_soon())
    return True


def is_running():
    return _running


# ── Internet-Pruefanfragen ("Captive Portal") ─────────────────────────────
# Nach dem Verbinden prueft jedes Betriebssystem eine feste Adresse. Ohne
# Antwort meldet es "Kein Internet"; erkennt es eine Umleitung, oeffnet es ein
# Captive-Portal-Fenster. In diesem Mini-Browser ist localStorage fluechtig
# (gespeicherte Programme waeren nach dem Schliessen weg), "Abbrechen" trennt
# auf iOS oft das WLAN. Deshalb bekommt jede Pruefanfrage genau die Antwort,
# die ein Netz MIT Internet liefern wuerde: kein Pop-up, keine Warnung, kein
# Grund, zu einem anderen Netz zu wechseln. Die Anfragen landen dank des
# DNS-Servers unten hier.
_PROBE_APPLE = b"<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>"
PROBE_RESPONSES = {
    "/hotspot-detect.html": ("200 OK", "text/html", _PROBE_APPLE),        # iOS, macOS
    "/library/test/success.html": ("200 OK", "text/html", _PROBE_APPLE),  # aeltere iOS
    "/generate_204": ("204 No Content", "text/plain", b""),             # Android, Chrome
    "/gen_204": ("204 No Content", "text/plain", b""),
    "/connecttest.txt": ("200 OK", "text/plain", b"Microsoft Connect Test"),  # Windows
    "/ncsi.txt": ("200 OK", "text/plain", b"Microsoft NCSI"),
}


# ── Mini-DNS-Server ───────────────────────────────────────────────────────
# Beantwortet jede A-Anfrage mit der IP des Boards (der DHCP-Server des AP
# traegt das Board selbst als DNS-Server ein). IPv6-Anfragen (AAAA) und
# andere Typen bekommen eine leere, gueltige Antwort, damit das Geraet sofort
# auf IPv4 zurueckfaellt statt auf ein Timeout zu warten.
DNS_TTL = b"\x00\x00\x00\x3c"   # 60 s


def dns_reply(req, ip_bytes):
    """Antwortpaket zu einer DNS-Anfrage, oder None, wenn sie nicht passt."""
    if len(req) < 17 or req[2] & 0x80 or (req[2] >> 3) & 0x0F:
        return None   # zu kurz, selbst eine Antwort oder keine Standard-Anfrage
    if req[4:6] != b"\x00\x01":
        return None   # genau eine Frage erwartet
    i = 12
    while i < len(req) and req[i]:
        if req[i] & 0xC0:
            return None   # Kompressionszeiger gehoeren nicht in eine Frage
        i += req[i] + 1
    i += 5   # Null-Label + QTYPE + QCLASS
    if i > len(req):
        return None
    question = req[12:i]
    is_a = req[i - 4:i] == b"\x00\x01\x00\x01"   # Typ A, Klasse IN
    header = req[0:2] + b"\x81\x80\x00\x01" + (b"\x00\x01" if is_a else b"\x00\x00") + b"\x00\x00\x00\x00"
    if not is_a:
        return header + question
    answer = b"\xc0\x0c\x00\x01\x00\x01" + DNS_TTL + b"\x00\x04" + ip_bytes
    return header + question + answer


async def dns_server():
    try:
        ip = network.WLAN(network.AP_IF).ifconfig()[0]
        ip_bytes = bytes(int(x) for x in ip.split("."))
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", 53))
        sock.setblocking(False)
    except Exception as e:
        print("DNS-Server nicht gestartet:", e)
        return
    print("DNS-Server laeuft (alle Namen ->", ip + ")")
    while True:
        try:
            req, addr = sock.recvfrom(512)
        except OSError:
            # nichts angekommen: kurz abgeben (uasyncio kennt kein async UDP)
            await asyncio.sleep_ms(30)
            continue
        try:
            resp = dns_reply(req, ip_bytes)
            if resp:
                sock.sendto(resp, addr)
        except Exception as e:
            print("DNS-Fehler:", e)


# ── HTTP-Hilfen ───────────────────────────────────────────────────────────
def guess_mime(path):
    for ext, mime in MIME_TYPES.items():
        if path.endswith(ext):
            return mime
    return "application/octet-stream"


async def send_file(writer, path):
    try:
        size = os.stat(path)[6]
    except OSError:
        writer.write(b"HTTP/1.0 404 Not Found\r\nConnection: close\r\n\r\nNot found")
        await writer.drain()
        return
    mime = guess_mime(path)
    header = ("HTTP/1.0 200 OK\r\nContent-Type: {}\r\nContent-Length: {}\r\n"
              "Connection: close\r\n\r\n").format(mime, size)
    writer.write(header.encode())
    await writer.drain()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(512)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()


async def send_text(writer, body, status="200 OK", mime="text/plain"):
    if isinstance(body, str):
        body = body.encode()
    header = ("HTTP/1.0 {}\r\nContent-Type: {}\r\nContent-Length: {}\r\n"
              "Connection: close\r\n\r\n").format(status, mime, len(body))
    writer.write(header.encode())
    writer.write(body)
    await writer.drain()


async def read_headers(reader):
    headers = {}
    while True:
        line = await reader.readline()
        if line in (b"\r\n", b""):
            break
        if b":" in line:
            k, _, v = line.decode().partition(":")
            headers[k.strip().lower()] = v.strip()
    return headers


async def read_body(reader, n):
    body = b""
    while len(body) < n:
        chunk = await reader.read(n - len(body))
        if not chunk:
            break
        body += chunk
    return body


async def reset_soon():
    await asyncio.sleep_ms(300)
    machine.reset()


# ── Request-Handler ───────────────────────────────────────────────────────
async def handle_client(reader, writer):
    try:
        request_line = await reader.readline()
        if not request_line:
            return
        parts = request_line.decode().split()
        if len(parts) < 2:
            return
        method, path = parts[0], parts[1]
        headers = await read_headers(reader)
        try:
            content_length = int(headers.get("content-length", 0))
        except ValueError:
            content_length = 0
        if content_length > MAX_BODY:
            # Zu grosse Bodies gar nicht erst einlesen – wuerde den knappen
            # RAM des ESP32 erschoepfen und das Board zum Absturz bringen.
            await send_text(writer, "Anfrage zu gross", status="413 Payload Too Large")
            return

        if method == "GET" and path.startswith("/api/output"):
            since = 0
            if "?" in path:
                for kv in path.split("?", 1)[1].split("&"):
                    if kv.startswith("since="):
                        try:
                            since = int(kv[6:])
                        except ValueError:
                            since = 0
            lines, total = _snapshot(since)
            payload = json.dumps({"lines": lines, "next": total, "running": _running})
            await send_text(writer, payload, mime="application/json")

        elif method == "GET" and path == "/api/info":
            ap = network.WLAN(network.AP_IF)
            info = {"ssid": ""}
            for key in ("essid", "ssid"):   # Pico (CYW43) kennt je nach Version nur eine
                try:
                    info["ssid"] = ap.config(key)
                    break
                except Exception:
                    pass
            for key in ("channel", "txpower"):   # zur Fehlersuche im Klassensatz
                try:
                    info[key] = ap.config(key)
                except Exception:
                    pass
            await send_text(writer, json.dumps(info), mime="application/json")

        elif method == "GET" and path.split("?", 1)[0] in PROBE_RESPONSES:
            status, mime, body = PROBE_RESPONSES[path.split("?", 1)[0]]
            await send_text(writer, body, status=status, mime=mime)

        elif method == "GET":
            # Nur Dateien unterhalb von /www ausliefern: ".."-Segmente wuerden
            # sonst beliebige Dateien vom Flash lesbar machen (Path Traversal,
            # z. B. GET /../user_code.py). Query-String ignorieren.
            path = path.split("?", 1)[0]
            # Prozent-kodierte Varianten (%2e%2e) sind hier egal: der Pfad wird nicht
            # dekodiert, sondern unveraendert an os.stat gegeben – dort gibt es die Datei nicht.
            if ".." in path or "\\" in path:
                await send_text(writer, "Not found", status="404 Not Found")
                return
            if path == "/":
                path = "/index.html"
            await send_file(writer, STATIC_DIR + path)

        elif method == "POST" and path == "/api/run":
            body = await read_body(reader, content_length)
            err = start_program(body.decode("utf-8"))
            if err:
                await send_text(writer, err, status="409 Conflict")
            else:
                await send_text(writer, "OK")

        elif method == "POST" and path == "/api/stop":
            # Reagiert das Programm nicht (z. B. Busy-Loop), startet das Board
            # kurz nach dieser Antwort neu (Notausgang).
            reset = await request_stop()
            await send_text(writer, json.dumps({"stopped": True, "reset": reset}),
                            mime="application/json")

        else:
            await send_text(writer, "Not found", status="404 Not Found")

    except Exception as e:
        print("Fehler im Request-Handler:", e)
    finally:
        try:
            await writer.wait_closed()
        except Exception:
            pass


async def main():
    import board_settings as cfg
    wifi = cfg.wifi_enabled()
    if cfg.ble_enabled():
        try:
            import ble_service
            ble_service.start(
                name=cfg.board_label(), password=cfg.password(),
                start_program=start_program, request_stop=request_stop,
                is_running=is_running, snapshot=_snapshot)
        except Exception as e:
            # z. B. Firmware ohne Bluetooth oder zu wenig RAM
            print("Bluetooth nicht gestartet:", e)
            sys.print_exception(e)   # Stelle des Fehlers fuer die Diagnose per USB
            if not wifi:
                # Reiner BLE-Modus ohne BLE waere unerreichbar -> WLAN als Rueckfall
                print("Rueckfall: starte WLAN-Accesspoint")
                import wifi_ap
                wifi_ap.start_ap()
                wifi = True
    if not wifi:
        while True:   # nur Bluetooth: die BLE-Tasks laufen in dieser Schleife
            await asyncio.sleep(3600)
    asyncio.create_task(dns_server())
    server = await asyncio.start_server(handle_client, "0.0.0.0", 80)
    print("Webserver laeuft: http://<AP-IP>/  (Standard: 192.168.4.1)")
    async with server:
        await server.wait_closed()


asyncio.run(main())
