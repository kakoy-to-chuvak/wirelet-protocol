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

from binascii import crc32
from enum import IntEnum



HEADER_BYTE = 0xAA
STUFF_BYTE  = 0x55
END_BYTE    = 0x55

class State(IntEnum):
    HEADER  = 0
    LEN0    = 1
    LEN1    = 2
    PAYLOAD = 3
    CRC0    = 4
    CRC1    = 5
    CRC2    = 6
    CRC3    = 7
    END     = 8

class Handler:
    def __init__(self, frame_handler, send_byte, send_bytes, max_frame_len = 0xFFFF):
        if frame_handler is None and send_byte is None and send_bytes is None:
            raise ValueError("wirelet.Handler: no valid RX or TX path")

        self.handle_frame = frame_handler
        self.send_byte = send_byte
        self.send_bytes = send_bytes

        self.max_frame_len = max_frame_len

        self.rx_frame_state: State = State.HEADER
        self.rx_frame_buf: bytearray = bytearray()
        self.rx_frame_len: int = 0
        self.rx_frame_crc: int = 0
        self.rx_header_bytes_seen: int = 0

        self.tx_buf: bytearray = bytearray()
        self.crc: int = 0
        self.header_count: int = 0
        self.tx_frame_len: int = 0
        self.tx_data_len: int = 0
        self.tx_frame_active: bool = False
        self.tx_use_buffer: bool = False

    def reset(self):
        self.rx_frame_state = State.HEADER
        self.rx_frame_buf = bytearray()
        self.rx_frame_len = 0
        self.rx_frame_crc = 0
        self.rx_header_bytes_seen = 0

        self.tx_buf = bytearray()
        self.crc = 0
        self.header_count = 0
        self.tx_frame_len = 0
        self.tx_data_len = 0
        self.tx_frame_active = False
        self.tx_use_buffer = False

    def start_frame(self, payload_len: int) -> bool:
        if self.send_bytes is None and self.send_byte is None:
            return False

        if self.tx_frame_active:
            return False

        if not isinstance(payload_len, int) or not 0 <= payload_len <= 0xFFFF:
            return False

        self.tx_use_buffer = self.send_bytes is not None
        self.tx_frame_len = payload_len
        self.tx_data_len = 0
        self.tx_buf = bytearray()
        self.crc = 0
        self.header_count = 0
        self.tx_frame_active = True

        self._tx_add_byte(HEADER_BYTE)
        self._tx_add_byte(HEADER_BYTE)
        self._tx_add_byte(HEADER_BYTE)

        self._tx_add_stuffed(True, (payload_len >> 8) & 0xFF)
        self._tx_add_stuffed(True, payload_len & 0xFF)
        return True

    def add_data(self, data: bytes) -> bool:
        if not self.tx_frame_active or data is None:
            return False

        try:
            chunk = bytes(data)
        except (TypeError, ValueError):
            return False

        if len(chunk) > self.tx_frame_len - self.tx_data_len:
            return False

        for byte in chunk:
            self._tx_add_stuffed(True, byte)

        self.tx_data_len += len(chunk)
        return True

    def end_frame(self) -> bool:
        if not self.tx_frame_active:
            return False

        if self.tx_data_len != self.tx_frame_len:
            return False

        crc = self.crc & 0xFFFFFFFF
        self._tx_add_stuffed(False, (crc >> 24) & 0xFF)
        self._tx_add_stuffed(False, (crc >> 16) & 0xFF)
        self._tx_add_stuffed(False, (crc >> 8) & 0xFF)
        self._tx_add_stuffed(False, (crc >> 0) & 0xFF)

        self._tx_add_byte(END_BYTE)

        if self.tx_use_buffer:
            self.send_bytes(bytes(self.tx_buf))
            self.tx_buf = bytearray()

        self.tx_frame_active = False
        return True

    def send_frame(self, payload: bytes) -> bool:
        if self.send_bytes is None and self.send_byte is None:
            return False

        if payload is None:
            return False

        try:
            chunk = bytes(payload)
        except (TypeError, ValueError):
            return False

        if len(chunk) > 0xFFFF:
            return False

        if not self.start_frame(len(chunk)):
            return False

        if not self.add_data(chunk):
            return False

        return self.end_frame()

    def _tx_add_byte(self, byte: int):
        if self.tx_use_buffer:
            self.tx_buf.append(byte)
        else:
            self.send_byte(byte)

    def _tx_add_stuffed(self, use_crc: bool, byte: int):
        if self.tx_use_buffer:
            self._tx_buf_add_byte_stuffed(use_crc, byte)
        else:
            self._send_stuffed(use_crc, byte)

    def _send_stuffed(self, use_crc: bool, byte: int):
        if use_crc:
            self.crc = crc32(bytes((byte,)), self.crc) & 0xFFFFFFFF

        self.send_byte(byte)

        if byte == HEADER_BYTE:
            self.header_count += 1
            if self.header_count == 2:
                self.send_byte(STUFF_BYTE)
                self.header_count = 0
        else:
            self.header_count = 0

    def _tx_buf_add_byte_stuffed(self, use_crc: bool, byte: int):
        if use_crc:
            self.crc = crc32(bytes((byte,)), self.crc) & 0xFFFFFFFF

        self.tx_buf.append(byte)

        if byte == HEADER_BYTE:
            self.header_count += 1
            if self.header_count == 2:
                self.tx_buf.append(STUFF_BYTE)
                self.header_count = 0
        else:
            self.header_count = 0

    def poll_byte(self, byte) -> bool:
        if self.handle_frame is None or byte is None:
            return False

        if self.rx_header_bytes_seen == 2:
            self.rx_header_bytes_seen = 0
            if byte == HEADER_BYTE:
                self.rx_frame_state = State.LEN0
                return True
            elif byte == STUFF_BYTE:
                return True
            else:
                self.rx_frame_state = State.HEADER
                return True

        if byte == HEADER_BYTE:
            self.rx_header_bytes_seen += 1
        else:
            self.rx_header_bytes_seen = 0

        if self.rx_frame_state == State.LEN0:
            self.rx_frame_len = byte << 8
            self.rx_frame_state = State.LEN1
        elif self.rx_frame_state == State.LEN1:
            self.rx_frame_len |= byte
            self.rx_frame_buf = bytearray()
            if self.rx_frame_len == 0:
                self.rx_frame_state = State.CRC0
            elif self.rx_frame_len > self.max_frame_len:
                self.rx_frame_state = State.HEADER
                self.rx_header_bytes_seen = 0
            else:
                self.rx_frame_state = State.PAYLOAD

        elif self.rx_frame_state == State.PAYLOAD:
            self.rx_frame_buf.append(byte)
            if len(self.rx_frame_buf) == self.rx_frame_len:
                self.rx_frame_state = State.CRC0

        elif self.rx_frame_state == State.CRC0:
            self.rx_frame_crc = byte << 24
            self.rx_frame_state = State.CRC1
        elif self.rx_frame_state == State.CRC1:
            self.rx_frame_crc |= byte << 16
            self.rx_frame_state = State.CRC2
        elif self.rx_frame_state == State.CRC2:
            self.rx_frame_crc |= byte << 8
            self.rx_frame_state = State.CRC3
        elif self.rx_frame_state == State.CRC3:
            self.rx_frame_crc |= byte
            self.rx_frame_crc &= 0xFFFFFFFF
            crc = crc32(
                self.rx_frame_len.to_bytes(2, 'big') +
                self.rx_frame_buf
            )
            if crc == self.rx_frame_crc:
                    self.rx_frame_state = State.END
            else:
                self.rx_frame_state = State.HEADER
                self.rx_header_bytes_seen = 0

        elif self.rx_frame_state == State.END:
            if byte == END_BYTE and self.handle_frame is not None:
                self.handle_frame(bytes(self.rx_frame_buf))
            self.rx_frame_state = State.HEADER

        return True

    def poll_bytes(self, data: bytes) -> bool:
        if self.handle_frame is None or data is None:
            return False
        for byte in data:
            self.poll_byte(byte)
        return True