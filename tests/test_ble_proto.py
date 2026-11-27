"""Bluetooth-Protokoll (firmware/ble_proto.py) gegen die gemeinsamen Testvektoren.

docs/ble_testvektoren.json ist der Vertrag zwischen Board und iOS-App: Die
App prüft ihre Swift-Implementierung gegen dieselbe Datei.
"""
import json
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "firmware"))
import ble_proto as P  # noqa: E402

VECTORS = json.loads((ROOT / "docs" / "ble_testvektoren.json").read_text(encoding="utf-8"))


def test_uuids_and_version_match_vectors():
    assert VECTORS["proto"] == P.PROTO_VERSION
    assert VECTORS["uuids"] == {"service": P.SERVICE_UUID, "rx": P.RX_UUID, "tx": P.TX_UUID}


@pytest.mark.parametrize("vec", VECTORS["frames"], ids=lambda v: v["desc"])
def test_encode_frame_matches_vectors(vec):
    assert P.encode_frame(vec["type"], bytes.fromhex(vec["payload_hex"])).hex() == vec["frame_hex"]


def test_reader_reassembles_stream_vector():
    reader = P.FrameReader()
    got = []
    for chunk in VECTORS["stream"]["chunks_hex"]:
        reader.feed(bytes.fromhex(chunk))
        while (frame := reader.next_frame()) is not None:
            got.append({"type": frame[0], "payload_hex": frame[1].hex()})
    assert got == VECTORS["stream"]["frames"]
    assert reader.pending() == 0


@pytest.mark.parametrize("vec", VECTORS["utf8_chunks"], ids=lambda v: str(v["max_len"]))
def test_utf8_chunks_match_vectors(vec):
    chunks = P.utf8_chunks(bytes.fromhex(vec["text_hex"]), vec["max_len"])
    assert [c.hex() for c in chunks] == vec["chunks_hex"]


def test_reader_random_splits():
    frames = [(f["type"], bytes.fromhex(f["payload_hex"])) for f in VECTORS["frames"]]
    stream = b"".join(P.encode_frame(t, p) for t, p in frames)
    rng = random.Random(4711)
    for _ in range(50):
        reader, got, i = P.FrameReader(), [], 0
        while i < len(stream):
            n = rng.randint(1, 40)
            reader.feed(stream[i:i + n])
            i += n
            while (frame := reader.next_frame()) is not None:
                got.append(frame)
        assert got == frames


@pytest.mark.parametrize("piece", [1, 3, 7, 100])
def test_reader_skips_oversized_frame_and_stays_in_sync(piece):
    """Die Nutzdaten eines zu großen Frames kommen stückweise und später an."""
    reader = P.FrameReader(max_payload=10)
    stream = (P.encode_frame(P.CMD_RUN, bytes(range(40)))   # zu groß; enthält "Frame-artige" Bytes
              + P.encode_frame(P.CMD_STOP) + P.encode_frame(P.CMD_PING, b"ok"))
    got = []
    for i in range(0, len(stream), piece):
        reader.feed(stream[i:i + piece])
        while (frame := reader.next_frame()) is not None:
            got.append(frame)
    assert got == [(None, P.ERR_TOO_LARGE), (P.CMD_STOP, b""), (P.CMD_PING, b"ok")]
    assert reader.pending() == 0


def test_utf8_chunks_never_split_characters():
    text = ("Grüße 🐨 " * 40).encode()
    for n in range(4, 60):
        chunks = P.utf8_chunks(text, n)
        assert b"".join(chunks) == text
        assert all(0 < len(c) <= n for c in chunks)
        for c in chunks:
            c.decode("utf-8")   # wirft, wenn ein Zeichen zerschnitten wurde


def test_utf8_chunks_broken_input_terminates():
    data = b"\x80" * 20   # nur Folgebytes
    assert b"".join(P.utf8_chunks(data, 4)) == data


def test_encode_frame_limits():
    with pytest.raises(ValueError):
        P.encode_frame(P.CMD_RUN, b"x" * (P.MAX_PAYLOAD + 1))
    assert P.encode_frame(P.CMD_INFO) == b"\x04\x00\x00"


# ── Dateien (Merkmal "files") ─────────────────────────────────────────────
def test_vectors_file_is_current():
    """docs/ble_testvektoren.json entspricht dem Generator (nicht von Hand geändert)."""
    sys.path.insert(0, str(ROOT / "firmware" / "tools"))
    import gen_ble_testvektoren as gen
    assert json.loads(json.dumps(gen.build())) == VECTORS


def test_file_features_and_constants():
    assert P.FEATURES == ["files"]
    assert (P.CMD_LIST, P.CMD_READ, P.CMD_WRITE, P.CMD_DELETE) == (6, 7, 8, 9)
    assert (P.EV_FILES, P.EV_DATA, P.EV_DONE) == (0x86, 0x87, 0x88)
    assert P.MAX_READ_CHUNK == P.MAX_WRITE_CHUNK == 4096


@pytest.mark.parametrize("vec", VECTORS["write_decode"], ids=lambda v: v["desc"])
def test_decode_write_vectors(vec):
    offset, last, path, data = P.decode_write(bytes.fromhex(vec["payload_hex"]))
    assert (offset, last, path, bytes(data).hex()) == (
        vec["offset"], vec["last"], vec["path"], vec["data_hex"])


def test_write_roundtrip_and_data():
    payload = P.encode_write(123456, False, "/lib/grüße.py", bytes(range(256)))
    assert P.decode_write(payload) == (123456, False, "/lib/grüße.py", bytes(range(256)))
    assert P.decode_write(memoryview(payload))[2] == "/lib/grüße.py"
    assert P.decode_data(P.encode_data(4096, 4100, b"1;2\n")) == (4096, 4100, b"1;2\n")
    assert P.decode_data(P.encode_data(9, 9, b"")) == (9, 9, b"")


@pytest.mark.parametrize("payload", [
    b"",                                            # leer
    b"\x00\x00\x00\x00\x01",                        # Kopf zu kurz
    b"\x00\x00\x00\x00\x01\x05/a",                  # Pfadlänge über das Ende hinaus
    b"\x00\x00\x00\x00\x01\x02\xff\xfe",            # Pfad kein UTF-8
    b"\x00\x00\x00\x00\x01\x02\xc3",                # abgeschnittenes Zeichen + zu kurz
], ids=["leer", "kopf", "pfadlaenge", "utf8", "halbes-zeichen"])
def test_decode_write_broken(payload):
    with pytest.raises(ValueError):
        P.decode_write(payload)


def test_encode_write_path_too_long():
    with pytest.raises(ValueError):
        P.encode_write(0, True, "/" + "a" * 255)


@pytest.mark.parametrize("raw,want", [
    ("", "/"), ("/", "/"), ("messung.csv", "/messung.csv"), ("//lib//a.py", "/lib/a.py"),
    ("/lib/", "/lib"), ("lib/nit/x.py", "/lib/nit/x.py"), (b"/m\xc3\xbcll.csv", "/müll.csv"),
])
def test_normalize_path(raw, want):
    assert P.normalize_path(raw) == want


@pytest.mark.parametrize("raw", [
    "../x", "/lib/../boot.py", "..", "/./a", "a/.", "a\\b", "a\x00b", "/" + "x" * 300,
])
def test_normalize_path_rejects(raw):
    with pytest.raises(ValueError):
        P.normalize_path(raw)
