"""Independent reference codec and deterministic test data for Wirelet.

This module deliberately does not import the implementation under test.  It is
used by the test runner to produce expected wire data and by the Python unit
tests as a second opinion.
"""

import binascii
import random
import struct
from collections import namedtuple

HEADER_BYTE = 0xAA
STUFF_BYTE = 0x55
END_BYTE = 0x55


TestVector = namedtuple("TestVector", "payload encoded")


def _stuff(body):
    out = bytearray()
    seen = 0
    for byte in body:
        out.append(byte)
        if byte == HEADER_BYTE:
            seen += 1
            if seen == 2:
                out.append(STUFF_BYTE)
                seen = 0
        else:
            seen = 0
    return bytes(out)


def _wire_from_body(body):
    return bytes((HEADER_BYTE, HEADER_BYTE, HEADER_BYTE)) + _stuff(body) + bytes((END_BYTE,))


def body(payload):
    """Return the unescaped body (payload length, payload and CRC)."""
    header = struct.pack(">H", len(payload))
    crc = binascii.crc32(header + payload) & 0xFFFFFFFF
    return header + payload + struct.pack(">I", crc)


def encode(payload):
    """Reference encoder, independent of py/wirelet.py."""
    if len(payload) > 0xFFFF:
        raise ValueError("payload too large")
    return _wire_from_body(body(payload))


def vectors():
    """Return a deterministic set of frame vectors covering stuffing edges."""
    result = []

    def add(payload):
        result.append(TestVector(payload, encode(payload)))

    structured = [
        b"",
        b"hello",
        b"\xaa",
        b"\xaa\xaa",
        b"\xaa\xaa\xaa",
        b"\xaa\xaa\x55",
        b"\x55\x55",
        b"\xaa\x00\xaa",
        bytes(range(256)),
        b"\xaa" * 255,
        b"\xaa" * 256,
        b"\x55" * 300,
        b"\xaa" * 0x00AA,
        b"\xaa\x55" * 100,
        bytes(range(256)) * 4,
    ]
    for payload in structured:
        add(payload)

    rng = random.Random(20261023)
    for _ in range(100):
        length = rng.randrange(0, 201)
        payload = bytes(rng.choice((HEADER_BYTE, STUFF_BYTE, rng.randrange(256)))
                        for _ in range(length))
        add(payload)

    return result


def clean_stream(test_vectors=None):
    """Concatenate all reference frames into one valid stream."""
    if test_vectors is None:
        test_vectors = vectors()
    return b"".join(v.encoded for v in test_vectors)


GOOD_FRAME_1 = b"one"
GOOD_FRAME_2 = b"\xaa\xaa\x00\x55"
GOOD_FRAME_3 = b"three"


def resync_cases():
    """Return {name: (stream, expected_last_payload)} recovery scenarios.

    The parser is allowed to lose the frame immediately following ambiguous
    noise, but the last frame in every case must be recovered.
    """
    good1 = encode(GOOD_FRAME_1)
    good2 = encode(GOOD_FRAME_2)
    good3 = encode(GOOD_FRAME_3)
    cases = {}

    def add(name, stream, expected=GOOD_FRAME_2):
        cases[name] = (stream, expected)

    bad = bytearray(body(b"bad"))
    bad[-1] = HEADER_BYTE
    add("bad_crc_crc3_aa", _wire_from_body(bytes(bad)) + good1 + good2)

    bad = bytearray(body(b"bad"))
    bad[-2] = HEADER_BYTE
    bad[-1] = HEADER_BYTE
    add("bad_crc_crc23_aa", _wire_from_body(bytes(bad)) + good1 + good2)

    add("truncated", encode(b"truncated")[:9] + good1 + good2)
    add("missing_end", encode(b"x")[:-1] + good1 + good2)

    head = struct.pack(">H", 0xFFFF)
    crc = binascii.crc32(head) & 0xFFFFFFFF
    oversize = _wire_from_body(head + struct.pack(">I", crc))
    add("oversize_then_good", oversize + good1 + good2)

    add("noise_one_aa", b"\x42\xaa" + good1 + good2)
    add("noise_four_aa", b"\xaa\xaa\xaa\xaa" + good1 + good2)
    add("noise_five_aa", b"\xaa\xaa\xaa\xaa\xaa" + good1 + good2)

    corrupt = bytearray(encode(b"corruptme"))
    corrupt[5] ^= 0xFF
    add("corrupt_payload", bytes(corrupt) + good1 + good2)

    cases["back_to_back"] = (good1 + good2 + good3, GOOD_FRAME_3)
    return cases
