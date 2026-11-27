# ble_proto.py
# Bluetooth-LE-Protokoll zwischen Board und Koalino-iPad-App (Version 1).
# Reine Logik ohne Hardware-Zugriff: laeuft unter MicroPython (Board) und
# CPython (Tests, Desktop-Testclient). Spezifikation: docs/ble_protokoll.md
#
# Transport: ein GATT-Dienst mit zwei Charakteristiken.
#   RX (App -> Board): Write (mit Antwort)    TX (Board -> App): Notify
# Beide Richtungen sind ein BYTE-STROM. Darin liegen Frames:
#     Typ (1 Byte) | Laenge (2 Byte, little endian) | Nutzdaten (Laenge Bytes)
# Der Sender darf den Strom beliebig auf Writes/Notifications verteilen
# (je hoechstens ATT-MTU - 3 Bytes); der Empfaenger setzt die Frames wieder
# zusammen. So spielt weder die ausgehandelte MTU noch das Zusammenfassen
# mehrerer Writes auf dem Board eine Rolle.

import struct

PROTO_VERSION = 1

SERVICE_UUID = "4b4f414c-494e-4f00-8d3a-5e1f6c2a9b01"
RX_UUID = "4b4f414c-494e-4f01-8d3a-5e1f6c2a9b01"   # App -> Board (Write)
TX_UUID = "4b4f414c-494e-4f02-8d3a-5e1f6c2a9b01"   # Board -> App (Notify)

# ── App -> Board ──────────────────────────────────────────────────────────
CMD_HELLO = 0x01   # Nutzdaten: Passwort (UTF-8). Antwort: EV_INFO oder EV_ERROR "auth"
CMD_RUN = 0x02     # Nutzdaten: Programmcode (UTF-8). Antwort: EV_STATUS oder EV_ERROR
CMD_STOP = 0x03    # keine Nutzdaten. Antwort: EV_STATUS {"running": false, "reset": ...}
CMD_INFO = 0x04    # keine Nutzdaten. Antwort: EV_INFO (auch ohne Anmeldung)
CMD_PING = 0x05    # beliebige Nutzdaten, kommen in EV_PONG zurueck
# Merkmal "files" (Dateien auf dem Board):
CMD_LIST = 0x06    # Ordnerpfad (UTF-8, leer = "/"). Antwort: EV_FILES
CMD_READ = 0x07    # JSON {"path", "offset", "length"}. Antwort: EV_DATA
CMD_WRITE = 0x08   # binaer, siehe encode_write(). Antwort: EV_DONE
CMD_DELETE = 0x09  # Pfad (UTF-8). Antwort: EV_DONE

# ── Board -> App ──────────────────────────────────────────────────────────
EV_INFO = 0x81     # JSON, siehe docs/ble_protokoll.md
EV_OUTPUT = 0x82   # Konsolenausgabe, UTF-8 (nie mitten in einem Zeichen geteilt)
EV_STATUS = 0x83   # JSON {"running": bool, "reset": bool}
EV_ERROR = 0x84    # JSON {"code": "...", "message": "..."} (message deutsch, fuer die Anzeige)
EV_PONG = 0x85     # Nutzdaten von CMD_PING
EV_FILES = 0x86    # JSON {"path", "free"?, "entries": [{"name", "size", "dir"}], "truncated"?}
EV_DATA = 0x87     # binaer, siehe encode_data()
EV_DONE = 0x88     # JSON {"path": str, "size": int}

HEADER_SIZE = 3
MAX_PAYLOAD = 0xFFFF
MAX_CODE_SIZE = 32 * 1024   # RAM-Schutz des Boards; groessere Programme -> EV_ERROR "too_large"
MAX_OUTPUT_PAYLOAD = 240    # Ausgabe in kleinen Frames: die App zeigt sie sofort an
MAX_READ_CHUNK = 4096       # hoechstens so viele Dateibytes pro EV_DATA
MAX_WRITE_CHUNK = 4096      # hoechstens so viele Dateibytes pro CMD_WRITE
MAX_PATH = 255              # Pfadlaenge in Bytes (WRITE: 1 Byte Laengenfeld)

# Erweiterungen, die das Board kann (INFO "features")
FEATURES = ["files"]

# Fehlercodes in EV_ERROR
ERR_AUTH = "auth"            # falsches Passwort / nicht angemeldet
ERR_BUSY = "busy"            # es laeuft bereits ein Programm
ERR_TOO_LARGE = "too_large"  # Frame oder Programm zu gross
ERR_BAD_FRAME = "bad_frame"  # unbekannter Typ / kaputte Daten
ERR_ENCODING = "encoding"    # Programmcode ist kein gueltiges UTF-8
ERR_NOT_FOUND = "not_found"  # Datei/Ordner fehlt oder Pfad ungueltig
ERR_IO = "io"                # Lese-/Schreibfehler, Ordner nicht leer
ERR_FULL = "full"            # Flash voll
ERR_DENIED = "denied"        # geschuetzte Datei der Board-Software

_WRITE_HEADER = 6            # offset u32 | flags u8 | Pfadlaenge u8
WRITE_LAST = 0x01            # flags Bit 0: letztes Stueck


def encode_frame(ftype, payload=b""):
    """Ein Frame als Bytes."""
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("payload too large")
    return struct.pack("<BH", ftype, len(payload)) + bytes(payload)


class FrameReader:
    """Setzt Frames aus einem beliebig zerstueckelten Byte-Strom zusammen.

    ``feed(data)`` haengt empfangene Bytes an; ``next_frame()`` liefert das
    naechste vollstaendige Frame als ``(typ, nutzdaten)`` oder None.
    Ein angekuendigtes Frame ueber ``max_payload`` liefert einmal
    ``(None, ERR_TOO_LARGE)``; seine Nutzdaten werden beim Eintreffen
    ueberlesen, ohne sie zu speichern – der Strom bleibt synchron.
    """

    def __init__(self, max_payload=MAX_CODE_SIZE):
        self.max_payload = max_payload
        self._buf = bytearray()
        self._skip = 0   # noch zu ueberlesende Bytes eines zu grossen Frames

    def reset(self):
        self._buf = bytearray()
        self._skip = 0

    def feed(self, data):
        if self._skip:
            n = min(self._skip, len(data))
            self._skip -= n
            data = data[n:]
        self._buf.extend(data)

    def pending(self):
        return len(self._buf)

    def next_frame(self):
        if len(self._buf) < HEADER_SIZE:
            return None
        ftype, length = struct.unpack("<BH", self._buf[:HEADER_SIZE])
        if length > self.max_payload:
            available = len(self._buf) - HEADER_SIZE
            n = min(length, available)
            self._skip = length - n
            self._buf = self._buf[HEADER_SIZE + n:]
            return (None, ERR_TOO_LARGE)
        end = HEADER_SIZE + length
        if len(self._buf) < end:
            return None
        payload = bytes(self._buf[HEADER_SIZE:end])
        self._buf = self._buf[end:]   # MicroPython: kein del auf bytearray-Slices
        return (ftype, payload)


def utf8_chunks(data, max_len):
    """Teilt UTF-8-Bytes in Stuecke <= max_len, ohne ein Zeichen zu zerschneiden."""
    out = []
    start = 0
    n = len(data)
    while start < n:
        end = start + max_len
        if end >= n:
            out.append(data[start:])
            break
        # zurueck bis vor ein Folgebyte (10xxxxxx) – dort beginnt ein Zeichen
        cut = end
        while cut > start and (data[cut] & 0xC0) == 0x80:
            cut -= 1
        if cut == start:   # kaputtes UTF-8: hart schneiden statt endlos laufen
            cut = end
        out.append(data[start:cut])
        start = cut
    return out


def split_stream(data, chunk):
    """Teilt einen Byte-Strom in Transportstuecke (Writes/Notifications) <= chunk."""
    return [data[i:i + chunk] for i in range(0, len(data), chunk)]


# ── Dateien (Merkmal "files") ─────────────────────────────────────────────
def normalize_path(path):
    """Absoluter Pfad ohne doppelte und abschliessende "/"; leer -> "/".

    ``"messung.csv"`` -> ``"/messung.csv"``, ``"//lib//a.py"`` -> ``"/lib/a.py"``.
    ValueError bei ``..``/``.``-Segmenten, Steuerzeichen, Backslash oder zu
    langem Pfad. Laeuft unveraendert unter MicroPython (kein os.path).
    """
    if isinstance(path, (bytes, bytearray)):
        path = bytes(path).decode("utf-8")
    parts = []
    for seg in path.split("/"):
        if not seg:
            continue
        if seg == "." or seg == "..":
            raise ValueError("bad path")
        for ch in seg:
            if ord(ch) < 0x20 or ch == "\\":
                raise ValueError("bad path")
        parts.append(seg)
    out = "/" + "/".join(parts)
    if len(out.encode("utf-8")) > MAX_PATH:
        raise ValueError("path too long")
    return out


def encode_data(offset, size, chunk):
    """Nutzdaten fuer EV_DATA: offset u32 LE | size u32 LE | Bytes."""
    return struct.pack("<II", offset, size) + bytes(chunk)


def decode_data(payload):
    """EV_DATA-Nutzdaten -> (offset, size, bytes); ValueError wenn zu kurz."""
    if len(payload) < 8:
        raise ValueError("DATA too short")
    offset, size = struct.unpack("<II", bytes(payload[:8]))
    return offset, size, bytes(payload[8:])


def encode_write(offset, last, path, data=b""):
    """Nutzdaten fuer CMD_WRITE: offset u32 LE | flags u8 | Pfadlaenge u8 | Pfad | Bytes."""
    if isinstance(path, str):
        path = path.encode("utf-8")
    if len(path) > MAX_PATH:
        raise ValueError("path too long")
    return (struct.pack("<IBB", offset, WRITE_LAST if last else 0, len(path))
            + bytes(path) + bytes(data))


def decode_write(payload):
    """CMD_WRITE-Nutzdaten -> (offset, last, path, data).

    ``path`` ist der Pfad als str (noch nicht normalisiert), ``data`` die
    Dateibytes. ValueError bei zu kurzen Daten, Pfadlaenge ueber das Ende
    hinaus oder einem Pfad, der kein gueltiges UTF-8 ist.
    """
    if len(payload) < _WRITE_HEADER:
        raise ValueError("WRITE too short")
    offset, flags, plen = struct.unpack("<IBB", bytes(payload[:_WRITE_HEADER]))
    end = _WRITE_HEADER + plen
    if end > len(payload):
        raise ValueError("path length beyond end")
    try:
        path = bytes(payload[_WRITE_HEADER:end]).decode("utf-8")
    except Exception:   # MicroPython: UnicodeError
        raise ValueError("path not UTF-8")
    return offset, bool(flags & WRITE_LAST), path, payload[end:]
