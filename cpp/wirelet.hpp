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

#ifndef WIRELET_HPP
#define WIRELET_HPP


#include <stdint.h>

namespace wirelet {
enum State : uint8_t {
        STATE_HEADER,
        STATE_LEN0,
        STATE_LEN1,
        STATE_PAYLOAD,
        STATE_CRC0,
        STATE_CRC1,
        STATE_CRC2,
        STATE_CRC3,
        STATE_END,
};

typedef void (*handle_frame)(uint16_t payload_len, uint8_t *payload);
typedef void (*send_byte)(uint8_t byte);
typedef void (*send_bytes)(uint8_t *bytes, uint32_t bytes_len);



class Handler {
private:
        State rx_frame_state = STATE_HEADER;
        uint8_t *rx_frame_buf  = nullptr;
        uint32_t rx_buf_offset = 0;
        uint32_t rx_buf_len    = 0;
        uint16_t rx_frame_len  = 0;
        uint32_t rx_frame_crc  = 0;
        uint32_t rx_crc        = 0;
        uint8_t rx_header_bytes_seen = 0;

        uint8_t *tx_buf = nullptr;
        uint32_t tx_buf_offset = 0;
        uint32_t tx_buf_len = 0;
        uint32_t crc = 0;
        uint8_t header_count = 0;
        uint16_t tx_frame_len = 0;
        uint32_t tx_data_len = 0;
        bool tx_frame_active = false;
        bool tx_use_buffer = false;

        handle_frame frame_handler_ = nullptr;
        send_byte send_byte_        = nullptr;
        send_bytes send_bytes_      = nullptr;

        bool tx_valid = false;
        bool rx_valid = false;

        void send_stuffed(uint8_t byte);

        void tx_buf_add_byte_stuffed(uint8_t byte);

        void tx_buf_add_byte(uint8_t byte);

        void tx_add_byte(uint8_t byte);

        void tx_add_stuffed(uint8_t byte);

        void poll_byte_nocheck(uint8_t byte);

public:
        Handler(wirelet::handle_frame frame_handler,
                wirelet::send_byte send_byte,
                wirelet::send_bytes send_bytes,
                uint8_t *rx_buf,
                uint32_t rx_buf_len,
                uint8_t *tx_buf,
                uint32_t tx_buf_len);

        // A handler owns in-flight protocol state and refers to caller-owned
        // buffers, so copying or moving it is not supported.
        Handler(const Handler &) = delete;
        Handler &operator=(const Handler &) = delete;
        Handler(Handler &&) = delete;
        Handler &operator=(Handler &&) = delete;

        bool is_valid() const noexcept { return tx_valid || rx_valid; }
        bool is_tx_valid() const noexcept { return tx_valid; }
        bool is_rx_valid() const noexcept { return rx_valid; }

        void reset();

        bool start_frame(uint16_t payload_len);

        bool add_data(const uint8_t *data, uint32_t data_len);

        bool end_frame();

        bool send_frame(uint16_t payload_len,
                        const uint8_t *payload);

        void poll_byte(uint8_t byte);

        bool poll_bytes(const uint8_t *bytes, uint32_t bytes_len);
};
}



#endif // WIRELET_HPP