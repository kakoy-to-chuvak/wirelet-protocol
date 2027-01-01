"""Tests for the Python implementation of Wirelet."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "py"))
sys.path.insert(0, str(ROOT / "tests"))

import reference  # noqa: E402
import wirelet  # noqa: E402


class WireletTests(unittest.TestCase):
    def test_encode_matches_reference(self):
        for vector in reference.vectors():
            with self.subTest(payload_len=len(vector.payload)):
                sent = []
                handler = wirelet.Handler(None, None, sent.append)
                self.assertTrue(handler.send_frame(vector.payload))
                self.assertEqual(sent, [vector.encoded])

                byte_sent = []
                handler = wirelet.Handler(None, byte_sent.append, None)
                self.assertTrue(handler.send_frame(vector.payload))
                self.assertEqual(bytes(byte_sent), vector.encoded)

    def test_streaming_matches_reference(self):
        for vector in reference.vectors():
            for buffered in (False, True):
                with self.subTest(payload_len=len(vector.payload),
                                  buffered=buffered):
                    sent = []
                    handler = wirelet.Handler(
                        None,
                        None if buffered else sent.append,
                        sent.append if buffered else None)

                    self.assertTrue(handler.start_frame(len(vector.payload)))
                    self.assertFalse(handler.start_frame(len(vector.payload)))

                    if vector.payload:
                        before = len(sent)
                        self.assertFalse(handler.end_frame())
                        self.assertEqual(len(sent), before)

                        before = len(sent)
                        self.assertFalse(handler.add_data(
                            vector.payload + b"\x00"))
                        self.assertEqual(len(sent), before)

                        self.assertTrue(handler.add_data(vector.payload[:1]))
                        if len(vector.payload) > 1:
                            before = len(sent)
                            self.assertFalse(handler.end_frame())
                            self.assertEqual(len(sent), before)

                        rest = vector.payload[1:]
                        for offset in range(0, len(rest), 5):
                            self.assertTrue(handler.add_data(
                                rest[offset:offset + 5]))
                        self.assertTrue(handler.end_frame())
                    else:
                        before = len(sent)
                        self.assertTrue(handler.add_data(b""))
                        self.assertFalse(handler.add_data(b"x"))
                        self.assertEqual(len(sent), before)
                        self.assertTrue(handler.end_frame())

                    before = len(sent)
                    self.assertFalse(handler.end_frame())
                    self.assertFalse(handler.add_data(b""))
                    self.assertEqual(len(sent), before)

                    if buffered:
                        self.assertEqual(sent, [vector.encoded])
                    else:
                        self.assertEqual(bytes(sent), vector.encoded)

    def test_streaming_reset_and_validation(self):
        for buffered in (False, True):
            with self.subTest(buffered=buffered):
                sent = []
                handler = wirelet.Handler(
                    None,
                    None if buffered else sent.append,
                    sent.append if buffered else None)

                self.assertFalse(handler.add_data(b"x"))
                self.assertFalse(handler.end_frame())
                self.assertFalse(handler.start_frame(-1))
                self.assertFalse(handler.start_frame(0x10000))

                self.assertTrue(handler.start_frame(4))
                self.assertTrue(handler.add_data(b"ab"))
                handler.reset()
                self.assertFalse(handler.end_frame())
                self.assertFalse(handler.add_data(b"cd"))
                sent.clear()

                self.assertTrue(handler.start_frame(2))
                self.assertTrue(handler.add_data(b"hi"))
                self.assertTrue(handler.end_frame())
                encoded = reference.encode(b"hi")
                if buffered:
                    self.assertEqual(sent, [encoded])
                else:
                    self.assertEqual(bytes(sent), encoded)

        received = []
        rx_only = wirelet.Handler(received.append, None, None)
        self.assertFalse(rx_only.start_frame(0))
        self.assertFalse(rx_only.add_data(b""))
        self.assertFalse(rx_only.end_frame())

    def test_loopback(self):
        payload = b"\xaa\x55\xaa\xaa"
        sent = []
        received = []
        handler = wirelet.Handler(received.append, None, sent.append)

        self.assertTrue(handler.send_frame(payload))
        self.assertTrue(handler.poll_bytes(sent[0]))
        self.assertEqual(received, [payload])

    def test_bytes_like_inputs(self):
        for payload in (b"", b"hi", b"\xaa\x55\xaa\xaa", bytes(range(256))):
            with self.subTest(payload_len=len(payload)):
                expected = reference.encode(payload)

                raw_payload = bytearray(2 * len(payload))
                raw_payload[0::2] = payload
                strided_payload = memoryview(raw_payload)[0::2]

                tx_inputs = (
                    payload,
                    bytearray(payload),
                    memoryview(payload),
                    memoryview(bytearray(payload)),
                    strided_payload,
                )
                for data in tx_inputs:
                    sent = []
                    handler = wirelet.Handler(None, None, sent.append)
                    self.assertTrue(handler.send_frame(data))
                    self.assertEqual(sent, [expected])

                sent = []
                handler = wirelet.Handler(None, None, sent.append)
                self.assertTrue(handler.start_frame(len(payload)))
                view = memoryview(payload)
                for offset in range(0, len(payload), 7):
                    self.assertTrue(handler.add_data(view[offset:offset + 7]))
                self.assertTrue(handler.end_frame())
                self.assertEqual(sent, [expected])

                raw_stream = bytearray(2 * len(expected))
                raw_stream[0::2] = expected
                strided_stream = memoryview(raw_stream)[0::2]
                rx_inputs = (
                    expected,
                    bytearray(expected),
                    memoryview(expected),
                    memoryview(bytearray(expected)),
                    strided_stream,
                )
                if len(expected) % 2 == 0:
                    rx_inputs += (memoryview(bytearray(expected)).cast("H"),)
                for data in rx_inputs:
                    received = []
                    handler = wirelet.Handler(received.append, None, None)
                    self.assertTrue(handler.poll_bytes(data))
                    self.assertEqual(received, [payload])

    def test_clean_stream(self):
        vectors = reference.vectors()
        received = []
        handler = wirelet.Handler(received.append, None, None)

        self.assertTrue(handler.poll_bytes(reference.clean_stream(vectors)))
        self.assertEqual(received, [v.payload for v in vectors])

    def test_poll_byte(self):
        vector = reference.vectors()[1]
        received = []
        handler = wirelet.Handler(received.append, None, None)

        for byte in vector.encoded:
            self.assertTrue(handler.poll_byte(byte))
        self.assertEqual(received, [vector.payload])

    def test_resync(self):
        for name, (stream, expected) in reference.resync_cases().items():
            with self.subTest(name=name):
                received = []
                handler = wirelet.Handler(
                    received.append, None, None, max_frame_len=4096)
                self.assertTrue(handler.poll_bytes(stream))
                self.assertTrue(received, "no frame recovered")
                self.assertEqual(received[-1], expected)

    def test_max_frame_len(self):
        payload = b"x" * 65
        encoded = reference.encode(payload)

        received = []
        handler = wirelet.Handler(
            received.append, None, None, max_frame_len=64)
        handler.poll_bytes(encoded)
        self.assertEqual(received, [])

        handler = wirelet.Handler(
            received.append, None, None, max_frame_len=65)
        handler.poll_bytes(encoded)
        self.assertEqual(received, [payload])

        empty = reference.encode(b"")
        handler = wirelet.Handler(
            received.append, None, None, max_frame_len=0)
        handler.poll_bytes(empty)
        self.assertEqual(received[-1], b"")

    def test_configuration(self):
        with self.assertRaises(ValueError):
            wirelet.Handler(None, None, None)

        received = []
        rx_only = wirelet.Handler(received.append, None, None)
        self.assertFalse(rx_only.send_frame(b""))
        self.assertFalse(rx_only.start_frame(0))
        self.assertFalse(rx_only.add_data(b""))
        self.assertFalse(rx_only.end_frame())
        self.assertTrue(rx_only.poll_bytes(b""))

        sent = []
        tx_only = wirelet.Handler(None, None, sent.append)
        self.assertTrue(tx_only.send_frame(b""))
        self.assertEqual(len(sent), 1)
        self.assertFalse(tx_only.poll_bytes(b""))

        huge = wirelet.Handler(None, None, sent.append)
        before = len(sent)
        self.assertFalse(huge.send_frame(b"\x00" * 65536))
        self.assertEqual(len(sent), before)

    def test_reset(self):
        vector = reference.vectors()[2]
        received = []
        handler = wirelet.Handler(received.append, None, None)

        handler.poll_bytes(vector.encoded[:5])
        handler.reset()
        handler.poll_bytes(vector.encoded)
        self.assertEqual(received, [vector.payload])

    def test_max_payload(self):
        payload = b"\xaa" * 0xFFFF
        sent = []
        received = []
        handler = wirelet.Handler(received.append, None, sent.append)

        self.assertTrue(handler.send_frame(payload))
        self.assertTrue(handler.poll_bytes(sent[0]))
        self.assertEqual(received, [payload])


if __name__ == "__main__":
    unittest.main()
