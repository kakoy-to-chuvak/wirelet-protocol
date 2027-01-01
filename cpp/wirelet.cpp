/*
 * wirelet-protocol
 *
 * Copyright (c) 2014-2017 JK Energy Ltd.
 * Copyright (c) 2026 kto-to
 *
 * SPDX-License-Identifier: MIT
 *
 * This file is part of wirelet-protocol, a modified version of the MIN protocol.
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in all
 * copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
 * SOFTWARE.
 */

#include "wirelet.hpp"
#include "wirelet_crc32.h"
#include <assert.h>


#define HEADER_BYTE 0xAA
#define STUFF_BYTE 0x55
#define END_BYTE 0x55


wirelet::Handler::Handler(wirelet::handle_frame frame_handler,
                          wirelet::send_byte send_byte,
                          wirelet::send_bytes send_bytes,
                          uint8_t *rx_buf,
                          uint32_t rx_buf_len,
                          uint8_t *tx_buf,
                          uint32_t tx_buf_len):
        rx_frame_buf(rx_buf), rx_buf_len(rx_buf_len),
        tx_buf(tx_buf), tx_buf_len(tx_buf_len),
        frame_handler_(frame_handler), send_byte_(send_byte), send_bytes_(send_bytes)
{
        // buf/len mismatch
        assert(!(rx_buf == nullptr && rx_buf_len != 0)
               && "wirelet::Handler: rx_buf is null but rx_buf_len != 0");
        assert(!(tx_buf == nullptr && tx_buf_len != 0)
               && "wirelet::Handler: tx_buf is null but tx_buf_len != 0");

        assert((frame_handler == nullptr ||
                (rx_buf != nullptr && rx_buf_len != 0))
               && "wirelet::Handler: frame_handler is set but rx_buf/rx_buf_len are invalid");

        assert((send_bytes == nullptr ||
                (tx_buf != nullptr && tx_buf_len != 0))
               && "wirelet::Handler: send_bytes is set but tx_buf/tx_buf_len are invalid");

        bool rx_ok = (frame_handler != nullptr && rx_buf != nullptr && rx_buf_len != 0);
        bool tx_bytes_ok = (send_bytes != nullptr && tx_buf != nullptr && tx_buf_len != 0);
        bool tx_byte_ok = (send_byte != nullptr);
        assert((rx_ok || tx_bytes_ok || tx_byte_ok)
               && "wirelet::Handler: no valid RX or TX path");

        rx_valid = rx_ok;
        tx_valid = !(tx_buf == nullptr && tx_buf_len != 0) && (tx_byte_ok || tx_bytes_ok);

        reset();
}

void wirelet::Handler::reset()
{
        rx_frame_state = STATE_HEADER;
        rx_frame_len   = 0;
        rx_frame_crc   = 0;
        rx_crc         = 0;
        rx_buf_offset  = 0;
        rx_header_bytes_seen = 0;

        tx_buf_offset = 0;
        crc = 0;
        header_count = 0;
        tx_frame_len = 0;
        tx_data_len = 0;
        tx_frame_active = false;
        tx_use_buffer = false;
}

void wirelet::Handler::send_stuffed(uint8_t byte)
{
        send_byte_(byte);

        // send stuff byte only if seen 2 header bytes
        if (byte == HEADER_BYTE) {
                header_count++;
                if (header_count == 2) {
                        send_byte_(STUFF_BYTE);
                        header_count = 0;
                }
        } else {
                header_count = 0;
        }
}

void wirelet::Handler::tx_buf_add_byte_stuffed(uint8_t byte)
{
        tx_buf_add_byte(byte);

        // add stuff byte only if seen 2 header bytes
        if (byte == HEADER_BYTE) {
                header_count++;
                if (header_count == 2) {
                        tx_buf_add_byte(STUFF_BYTE);
                        header_count = 0;
                }
        } else {
                header_count = 0;
        }
}

void wirelet::Handler::tx_buf_add_byte(uint8_t byte)
{
        tx_buf[tx_buf_offset] = byte;
        tx_buf_offset++;

        // send tx buf
        if (tx_buf_offset == tx_buf_len) {
                send_bytes_(tx_buf, tx_buf_offset);
                tx_buf_offset = 0;
        }
}

void wirelet::Handler::tx_add_byte(uint8_t byte)
{
        if (tx_use_buffer)
                tx_buf_add_byte(byte);
        else
                send_byte_(byte);
}

void wirelet::Handler::tx_add_stuffed(uint8_t byte)
{
        if (tx_use_buffer)
                tx_buf_add_byte_stuffed(byte);
        else
                send_stuffed(byte);
}

bool wirelet::Handler::start_frame(uint16_t payload_len)
{
        if (!is_tx_valid() || tx_frame_active)
                return false;

        bool use_buffer = send_bytes_ != nullptr &&
                          tx_buf != nullptr && tx_buf_len != 0;

        // if buffer to small try sending by byte (should be faster)
        if (use_buffer && tx_buf_len <= 2 && send_byte_ != nullptr)
                use_buffer = false;

        if (!use_buffer && send_byte_ == nullptr)
                return false;

        tx_use_buffer = use_buffer;
        tx_frame_len = payload_len;
        tx_data_len = 0;
        tx_buf_offset = 0;
        header_count = 0;
        wirelet_crc32_init(&crc);
        tx_frame_active = true;

        tx_add_byte(HEADER_BYTE);
        tx_add_byte(HEADER_BYTE);
        tx_add_byte(HEADER_BYTE);

        uint8_t length_hi = static_cast<uint8_t>(payload_len >> 8);
        uint8_t length_lo = static_cast<uint8_t>(payload_len & 0xff);
        wirelet_crc32_step(&crc, length_hi);
        tx_add_stuffed(length_hi);
        wirelet_crc32_step(&crc, length_lo);
        tx_add_stuffed(length_lo);
        return true;
}

bool wirelet::Handler::add_data(const uint8_t *data, uint32_t data_len)
{
        if (!tx_frame_active)
                return false;

        if (data == nullptr && data_len != 0)
                return false;

        if (data_len > static_cast<uint32_t>(tx_frame_len) - tx_data_len)
                return false;

        if (data_len != 0)
                wirelet_crc32_step_bytes(&crc, data, data_len);

        for (uint32_t i = 0; i < data_len; i++)
                tx_add_stuffed(data[i]);

        tx_data_len += data_len;
        return true;
}

bool wirelet::Handler::end_frame()
{
        if (!tx_frame_active)
                return false;

        if (tx_data_len != tx_frame_len)
                return false;

        wirelet_crc32_finalize(&crc);
        tx_add_stuffed(static_cast<uint8_t>((crc >> 24) & 0xff));
        tx_add_stuffed(static_cast<uint8_t>((crc >> 16) & 0xff));
        tx_add_stuffed(static_cast<uint8_t>((crc >> 8) & 0xff));
        tx_add_stuffed(static_cast<uint8_t>((crc >> 0) & 0xff));

        tx_add_byte(END_BYTE);

        if (tx_use_buffer && tx_buf_offset != 0) {
                send_bytes_(tx_buf, tx_buf_offset);
                tx_buf_offset = 0;
        }

        tx_frame_active = false;
        return true;
}

bool wirelet::Handler::send_frame(uint16_t payload_len,
                            const uint8_t *payload)
{
        if (!is_tx_valid())
                return false;

        // buf/len mismatch
        if (payload == nullptr && payload_len != 0)
                return false;

        if (!start_frame(payload_len))
                return false;

        if (!add_data(payload, payload_len))
                return false;

        return end_frame();
}

void wirelet::Handler::poll_byte(uint8_t byte)
{
        if (is_rx_valid())
                poll_byte_nocheck(byte);
}

void wirelet::Handler::poll_byte_nocheck(uint8_t byte)
{
        if (rx_header_bytes_seen == 2) {
                rx_header_bytes_seen = 0;
                if (byte == HEADER_BYTE) {
                        rx_frame_state = STATE_LEN0;
                        return;
                }
                // skip stuff byte if seen 2 header bytes
                if (byte == STUFF_BYTE) {
                        return;
                } else {
                        rx_frame_state = STATE_HEADER;
                        return;
                }
        }

        if (byte == HEADER_BYTE) {
                rx_header_bytes_seen++;
        } else {
                rx_header_bytes_seen = 0;
        }

        switch (rx_frame_state) {
        case STATE_HEADER:
                break;

        case STATE_LEN0:
                rx_frame_len = (uint16_t)byte << 8;
                rx_frame_state = STATE_LEN1;
                wirelet_crc32_init(&rx_crc);
                wirelet_crc32_step(&rx_crc, byte);
                break;
        case STATE_LEN1:
                rx_frame_len |= (uint16_t)byte;
                rx_frame_state = STATE_PAYLOAD;
                wirelet_crc32_step(&rx_crc, byte);
                if (rx_frame_len == 0) {
                        rx_frame_state = STATE_CRC0;
                } else if ( rx_frame_len > rx_buf_len) {
                        rx_frame_state = STATE_HEADER;
                        rx_header_bytes_seen = 0;
                } else {
                        rx_buf_offset = 0;
                }
                break;

        case STATE_PAYLOAD:
                rx_frame_buf[rx_buf_offset] = byte;
                rx_buf_offset++;
                if (rx_buf_offset == rx_frame_len) {
                        wirelet_crc32_step_bytes(&rx_crc,
                                                 rx_frame_buf,
                                                 rx_frame_len);
                        rx_frame_state = STATE_CRC0;
                }
                break;

        case STATE_CRC0:
                rx_frame_crc = (uint32_t)byte << 24;
                rx_frame_state = STATE_CRC1;
                break;
        case STATE_CRC1:
                rx_frame_crc |= (uint32_t)byte << 16;
                rx_frame_state = STATE_CRC2;
                break;
        case STATE_CRC2:
                rx_frame_crc |= (uint32_t)byte << 8;
                rx_frame_state = STATE_CRC3;
                break;
        case STATE_CRC3:
                rx_frame_crc |= (uint32_t)byte;
                wirelet_crc32_finalize(&rx_crc);
                if (rx_crc == rx_frame_crc) {
                        rx_frame_state = STATE_END;
                } else {
                        rx_frame_state = STATE_HEADER;
                        rx_header_bytes_seen = 0;
                }
                break;

        case STATE_END:
                rx_frame_state = STATE_HEADER;
                if (byte == END_BYTE && frame_handler_ != nullptr)
                        frame_handler_(rx_frame_len, rx_frame_buf);
                break;
        }
}

bool wirelet::Handler::poll_bytes(const uint8_t *bytes, uint32_t bytes_len)
{
        if (!is_rx_valid())
                return false;

        if (bytes == nullptr && bytes_len != 0)
                return false;

        for (uint32_t i = 0; i < bytes_len; i++) {
                poll_byte_nocheck(bytes[i]);
        }

        return true;
}