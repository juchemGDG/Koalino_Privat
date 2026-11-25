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
