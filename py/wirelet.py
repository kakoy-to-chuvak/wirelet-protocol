# wirelet-protocol
#
# Copyright (c) 2014-2017 JK Energy Ltd.
# Copyright (c) 2026 kto-to
#
# SPDX-License-Identifier: MIT
#
# This file is part of wirelet-protocol, a modified version of the MIN protocol.
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""Python implementation of the Wirelet framed serial protocol."""

from __future__ import annotations

from binascii import crc32
from enum import IntEnum
from typing import Callable, Optional, Union


HEADER_BYTE = 0xAA
STUFF_BYTE  = 0x55
END_BYTE    = 0x55

BytesLike = Union[bytes, bytearray, memoryview]
FrameHandler = Callable[[bytes], object]
SendByte = Callable[[int], object]
SendBytes = Callable[[bytes], object]

_AA = b"\xaa"
_AA_PAIR = b"\xaa\xaa"
_AA_PAIR_STUFFED = b"\xaa\xaa\x55"
_AA_STUFFED = b"\xaa\x55"
_FRAME_HEADER = bytes((HEADER_BYTE, HEADER_BYTE, HEADER_BYTE))

_STATE_HEADER = 0
_STATE_LEN0 = 1
_STATE_LEN1 = 2
_STATE_PAYLOAD = 3
_STATE_CRC0 = 4
_STATE_CRC1 = 5
_STATE_CRC2 = 6
_STATE_CRC3 = 7
_STATE_END = 8


def _coerce_view(data: object) -> Optional[Union[bytes, bytearray]]:
    """Return a bytes/bytearray representation of *data*.

    ``bytes`` and ``bytearray`` are returned without copying. ``memoryview``
    input is normalized to ``bytes`` once so downstream processing can use
    the fast bytes/bytearray paths.
    """
    if isinstance(data, (bytes, bytearray)):
        return data
    if isinstance(data, memoryview):
        try:
            data = data.cast("B")
        except (TypeError, ValueError):
            pass
        try:
            return bytes(data)
        except (TypeError, ValueError):
            return None
    return None


def _prepare_stuffed(
    chunk: Union[bytes, bytearray],
    header_count: int,
) -> tuple[Optional[bytes], Union[bytes, bytearray], int]:
    if not chunk:
        return None, chunk, header_count

    prefix = None
    if header_count == 1 and chunk[0] == HEADER_BYTE:
        prefix = _AA_STUFFED
        body = chunk[1:]
        if not body:
            return prefix, body, 0
    else:
        body = chunk

    if _AA_PAIR in body:
        body = body.replace(_AA_PAIR, _AA_PAIR_STUFFED)

    return prefix, body, 1 if body[-1] == HEADER_BYTE else 0


class State(IntEnum):
    HEADER  = _STATE_HEADER
    LEN0    = _STATE_LEN0
    LEN1    = _STATE_LEN1
    PAYLOAD = _STATE_PAYLOAD
    CRC0    = _STATE_CRC0
    CRC1    = _STATE_CRC1
    CRC2    = _STATE_CRC2
    CRC3    = _STATE_CRC3
    END     = _STATE_END


class Handler:
    """Stateful encoder/decoder for Wirelet frames.

    At least one of ``frame_handler``, ``send_byte`` and ``send_bytes`` must be
    callable.  ``max_frame_len`` must be an integer in the range ``0..65535``.
    """

    handle_frame: Optional[FrameHandler]
    send_byte: Optional[SendByte]
    send_bytes: Optional[SendBytes]
    max_frame_len: int

    rx_frame_state: int
    rx_frame_buf: bytearray
    rx_frame_len: int
    rx_frame_crc: int
    rx_crc: int
    rx_header_bytes_seen: int

    tx_buf: bytearray
    crc: int
    header_count: int
    tx_frame_len: int
    tx_data_len: int
    tx_frame_active: bool
    tx_use_buffer: bool

    def __init__(self,
                 frame_handler: Optional[FrameHandler],
                 send_byte: Optional[SendByte],
                 send_bytes: Optional[SendBytes],
                 max_frame_len: int = 0xFFFF) -> None:
        if frame_handler is None and send_byte is None and send_bytes is None:
            raise ValueError("wirelet.Handler: no valid RX or TX path")

        for name, callback in (("frame_handler", frame_handler),
                               ("send_byte", send_byte),
                               ("send_bytes", send_bytes)):
            if callback is not None and not callable(callback):
                raise TypeError(
                    f"wirelet.Handler: {name} must be callable or None")

        if isinstance(max_frame_len, bool) or not isinstance(max_frame_len, int):
            raise TypeError("wirelet.Handler: max_frame_len must be an int")
        if not 0 <= max_frame_len <= 0xFFFF:
            raise ValueError(
                "wirelet.Handler: max_frame_len must be between 0 and 65535")

        self.handle_frame = frame_handler
        self.send_byte = send_byte
        self.send_bytes = send_bytes

        self.max_frame_len = max_frame_len

        self.rx_frame_state = _STATE_HEADER
        self.rx_frame_buf = bytearray()
        self.rx_frame_len = 0
        self.rx_frame_crc = 0
        self.rx_crc = 0
        self.rx_header_bytes_seen = 0

        self.tx_buf = bytearray()
        self.crc = 0
        self.header_count = 0
        self.tx_frame_len = 0
        self.tx_data_len = 0
        self.tx_frame_active = False
        self.tx_use_buffer = False

    def reset(self) -> None:
        self.rx_frame_state = _STATE_HEADER
        self.rx_frame_buf.clear()
        self.rx_frame_len = 0
        self.rx_frame_crc = 0
        self.rx_crc = 0
        self.rx_header_bytes_seen = 0

        self.tx_buf.clear()
        self.crc = 0
        self.header_count = 0
        self.tx_frame_len = 0
        self.tx_data_len = 0
        self.tx_frame_active = False
        self.tx_use_buffer = False

    def _emit_stuffed(self,
                      prefix: Optional[bytes],
                      body: Union[bytes, bytearray]) -> None:
        if self.tx_use_buffer:
            if prefix is not None:
                self.tx_buf.extend(prefix)
            if body:
                self.tx_buf.extend(body)
            return

        send_byte = self.send_byte
        assert send_byte is not None
        if prefix is not None:
            for byte in prefix:
                send_byte(byte)
        for byte in body:
            send_byte(byte)

    def start_frame(self, payload_len: int) -> bool:
        if self.send_bytes is None and self.send_byte is None:
            return False

        if self.tx_frame_active:
            return False

        if (isinstance(payload_len, bool) or
                not isinstance(payload_len, int) or
                not 0 <= payload_len <= 0xFFFF):
            return False

        self.tx_use_buffer = self.send_bytes is not None
        self.tx_frame_len = payload_len
        self.tx_data_len = 0
        self.tx_buf.clear()
        self.crc = 0
        self.header_count = 0
        self.tx_frame_active = True

        if self.tx_use_buffer:
            self.tx_buf.extend(_FRAME_HEADER)
        else:
            send_byte = self.send_byte
            assert send_byte is not None
            for byte in _FRAME_HEADER:
                send_byte(byte)

        length_hi = (payload_len >> 8) & 0xFF
        length_lo = payload_len & 0xFF
        length_bytes = bytes((length_hi, length_lo))
        self.crc = crc32(length_bytes) & 0xFFFFFFFF
        prefix, body, self.header_count = _prepare_stuffed(length_bytes, 0)
        self._emit_stuffed(prefix, body)
        return True

    def _add_data_chunk(self,
                        chunk: Union[bytes, bytearray]) -> bool:
        if len(chunk) > self.tx_frame_len - self.tx_data_len:
            return False

        if chunk:
            self.crc = crc32(chunk, self.crc) & 0xFFFFFFFF
            prefix, body, self.header_count = _prepare_stuffed(
                chunk, self.header_count)
            self._emit_stuffed(prefix, body)

        self.tx_data_len += len(chunk)
        return True

    def add_data(self, data: BytesLike) -> bool:
        if not self.tx_frame_active or data is None:
            return False

        chunk = _coerce_view(data)
        if chunk is None:
            return False

        return self._add_data_chunk(chunk)

    def end_frame(self) -> bool:
        if not self.tx_frame_active:
            return False

        if self.tx_data_len != self.tx_frame_len:
            return False

        crc_bytes = (self.crc & 0xFFFFFFFF).to_bytes(4, "big")
        prefix, body, self.header_count = _prepare_stuffed(
            crc_bytes, self.header_count)
        self._emit_stuffed(prefix, body)

        if self.tx_use_buffer:
            self.tx_buf.append(END_BYTE)
            assert self.send_bytes is not None
            self.send_bytes(bytes(self.tx_buf))
            self.tx_buf.clear()
        else:
            assert self.send_byte is not None
            self.send_byte(END_BYTE)

        self.tx_frame_active = False
        return True

    def send_frame(self, payload: BytesLike) -> bool:
        if self.send_bytes is None and self.send_byte is None:
            return False

        if payload is None:
            return False

        chunk = _coerce_view(payload)
        if chunk is None:
            return False

        if len(chunk) > 0xFFFF:
            return False

        if not self.start_frame(len(chunk)):
            return False

        if not self._add_data_chunk(chunk):
            return False

        return self.end_frame()

    def poll_byte(self, byte: int) -> bool:
        if self.handle_frame is None or byte is None:
            return False
        if (isinstance(byte, bool) or
                not isinstance(byte, int) or
                not 0 <= byte <= 0xFF):
            return False

        self._poll_byte_unchecked(byte)
        return True

    def _poll_byte_unchecked(self, byte: int) -> None:
        state = self.rx_frame_state
        header_seen = self.rx_header_bytes_seen
        frame_len = self.rx_frame_len
        frame_crc = self.rx_frame_crc
        rx_crc = self.rx_crc
        buf = self.rx_frame_buf

        if header_seen == 2:
            header_seen = 0
            if byte == HEADER_BYTE:
                state = _STATE_LEN0
            elif byte != STUFF_BYTE:
                state = _STATE_HEADER
            self.rx_frame_state = state
            self.rx_header_bytes_seen = header_seen
            return

        if byte == HEADER_BYTE:
            header_seen += 1
        else:
            header_seen = 0

        if state == _STATE_LEN0:
            frame_len = byte << 8
            state = _STATE_LEN1
        elif state == _STATE_LEN1:
            frame_len |= byte
            buf.clear()
            if frame_len == 0:
                rx_crc = crc32(frame_len.to_bytes(2, "big")) & 0xFFFFFFFF
                state = _STATE_CRC0
            elif frame_len > self.max_frame_len:
                state = _STATE_HEADER
                header_seen = 0
            else:
                rx_crc = crc32(frame_len.to_bytes(2, "big")) & 0xFFFFFFFF
                state = _STATE_PAYLOAD
        elif state == _STATE_PAYLOAD:
            buf.append(byte)
            if len(buf) == frame_len:
                state = _STATE_CRC0
        elif state == _STATE_CRC0:
            frame_crc = byte << 24
            state = _STATE_CRC1
        elif state == _STATE_CRC1:
            frame_crc |= byte << 16
            state = _STATE_CRC2
        elif state == _STATE_CRC2:
            frame_crc |= byte << 8
            state = _STATE_CRC3
        elif state == _STATE_CRC3:
            frame_crc = (frame_crc | byte) & 0xFFFFFFFF
            if (crc32(buf, rx_crc) & 0xFFFFFFFF) == frame_crc:
                state = _STATE_END
            else:
                state = _STATE_HEADER
                header_seen = 0
        elif state == _STATE_END:
            state = _STATE_HEADER
            self.rx_frame_state = state
            self.rx_header_bytes_seen = header_seen
            self.rx_frame_len = frame_len
            self.rx_frame_crc = frame_crc
            self.rx_crc = rx_crc
            if byte == END_BYTE and self.handle_frame is not None:
                self.handle_frame(bytes(buf))
            return

        self.rx_frame_state = state
        self.rx_header_bytes_seen = header_seen
        self.rx_frame_len = frame_len
        self.rx_frame_crc = frame_crc
        self.rx_crc = rx_crc

    def poll_bytes(self, data: BytesLike) -> bool:
        if self.handle_frame is None or data is None:
            return False

        view = _coerce_view(data)
        if view is None:
            return False

        state = self.rx_frame_state
        header_seen = self.rx_header_bytes_seen
        frame_len = self.rx_frame_len
        frame_crc = self.rx_frame_crc
        rx_crc = self.rx_crc
        buf = self.rx_frame_buf
        max_len = self.max_frame_len
        handle_frame = self.handle_frame

        total = len(view)
        pos = 0

        while pos < total:
            if state == _STATE_PAYLOAD and header_seen == 0:
                remaining = frame_len - len(buf)
                limit = pos + remaining
                if limit > total:
                    limit = total
                end = view.find(_AA, pos, limit)
                if end < 0:
                    end = limit
                if end > pos:
                    buf.extend(view[pos:end])
                    if len(buf) == frame_len:
                        state = _STATE_CRC0
                    pos = end
                    continue
            elif state == _STATE_HEADER and header_seen == 0:
                end = view.find(_AA, pos)
                if end < 0:
                    pos = total
                    break
                pos = end

            byte = view[pos]
            pos += 1

            if header_seen == 2:
                header_seen = 0
                if byte == HEADER_BYTE:
                    state = _STATE_LEN0
                elif byte != STUFF_BYTE:
                    state = _STATE_HEADER
                continue

            if byte == HEADER_BYTE:
                header_seen += 1
            else:
                header_seen = 0

            if state == _STATE_LEN0:
                frame_len = byte << 8
                state = _STATE_LEN1
            elif state == _STATE_LEN1:
                frame_len |= byte
                buf.clear()
                if frame_len == 0:
                    rx_crc = crc32(frame_len.to_bytes(2, "big")) & 0xFFFFFFFF
                    state = _STATE_CRC0
                elif frame_len > max_len:
                    state = _STATE_HEADER
                    header_seen = 0
                else:
                    rx_crc = crc32(frame_len.to_bytes(2, "big")) & 0xFFFFFFFF
                    state = _STATE_PAYLOAD
            elif state == _STATE_PAYLOAD:
                buf.append(byte)
                if len(buf) == frame_len:
                    state = _STATE_CRC0
            elif state == _STATE_CRC0:
                frame_crc = byte << 24
                state = _STATE_CRC1
            elif state == _STATE_CRC1:
                frame_crc |= byte << 16
                state = _STATE_CRC2
            elif state == _STATE_CRC2:
                frame_crc |= byte << 8
                state = _STATE_CRC3
            elif state == _STATE_CRC3:
                frame_crc = (frame_crc | byte) & 0xFFFFFFFF
                if (crc32(buf, rx_crc) & 0xFFFFFFFF) == frame_crc:
                    state = _STATE_END
                else:
                    state = _STATE_HEADER
                    header_seen = 0
            elif state == _STATE_END:
                state = _STATE_HEADER
                self.rx_frame_state = state
                self.rx_header_bytes_seen = header_seen
                self.rx_frame_len = frame_len
                self.rx_frame_crc = frame_crc
                self.rx_crc = rx_crc
                if byte == END_BYTE and handle_frame is not None:
                    handle_frame(bytes(buf))
                    state = self.rx_frame_state
                    header_seen = self.rx_header_bytes_seen
                    frame_len = self.rx_frame_len
                    frame_crc = self.rx_frame_crc
                    rx_crc = self.rx_crc
                    buf = self.rx_frame_buf
                    max_len = self.max_frame_len
                    handle_frame = self.handle_frame
                    if handle_frame is None:
                        break

        self.rx_frame_state = state
        self.rx_header_bytes_seen = header_seen
        self.rx_frame_len = frame_len
        self.rx_frame_crc = frame_crc
        self.rx_crc = rx_crc
        self.rx_frame_buf = buf
        return True
