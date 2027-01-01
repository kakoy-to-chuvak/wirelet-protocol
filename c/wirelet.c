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

#include "wirelet_crc32.h"
#include "wirelet.h"
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>

#define HEADER_BYTE 0xAA
#define STUFF_BYTE 0x55
#define END_BYTE 0x55

bool wirelet_context_init(struct wirelet_context *context,
                      wirelet_handle_frame frame_handler,
                      wirelet_send_byte send_byte,
                      wirelet_send_bytes send_bytes,
                      uint8_t *rx_buf,
                      uint32_t rx_buf_len,
                      uint8_t *tx_buf,
                      uint32_t tx_buf_len)
{
        if (context == NULL)
                return false;
        
        bool rx_ok = (frame_handler != NULL && rx_buf != NULL && rx_buf_len != 0);
        bool tx_bytes_ok = (send_bytes != NULL && tx_buf != NULL && tx_buf_len != 0);
        bool tx_byte_ok = (send_byte != NULL);

        context->rx_valid = false;
        context->tx_valid = false;

        if (!(rx_ok || tx_byte_ok || tx_bytes_ok))
                return false;

        context->rx_valid = rx_ok;
        context->tx_valid = !(tx_buf == NULL && tx_buf_len != 0) && (tx_byte_ok || tx_bytes_ok);

        context->handle_frame = frame_handler;
        context->send_byte = send_byte;
        context->send_bytes = send_bytes;
        context->rx_frame_buf = rx_buf;
        context->rx_buf_len = rx_buf_len;
        context->tx_buf = tx_buf;
        context->tx_buf_len = tx_buf_len;
        wirelet_context_reset(context);
        return true;
}

bool wirelet_context_reset(struct wirelet_context *context)
{
        if (context == NULL)
                return false;

        context->rx_frame_state = WIRELET_STATE_HEADER;
        context->rx_frame_len   = 0;
        context->rx_frame_crc   = 0;
        context->rx_crc         = 0;
        context->rx_buf_offset  = 0;
        context->rx_header_bytes_seen = 0;

        context->tx_buf_offset = 0;
        context->crc = 0;
        context->header_count = 0;
        context->tx_frame_len = 0;
        context->tx_data_len = 0;
        context->tx_frame_active = false;
        context->tx_use_buffer = false;
        return true;
}

bool wirelet_is_rx_valid(struct wirelet_context *context) 
{
        if (context == NULL) {
                return false;
        }

        return context->rx_valid;
}

bool wirelet_is_tx_valid(struct wirelet_context *context)
{
        if (context == NULL) {
                return false;
        }
        
        return context->tx_valid;
}

bool wirelet_is_valid(struct wirelet_context *context)
{
        if (context == NULL) {
                return false;
        }
        
        return context->rx_valid || context->tx_valid;
}

static void send_stuffed(struct wirelet_context *context, uint8_t byte)
{
        context->send_byte(byte);

        // send stuff byte only if seen 2 header bytes
        if (byte == HEADER_BYTE) {
                context->header_count++;
                if (context->header_count == 2) {
                        context->send_byte(STUFF_BYTE);
                        context->header_count = 0;
                }
        } else {
                context->header_count = 0;
        }

}


static void tx_buf_add_byte(struct wirelet_context *context, uint8_t byte)
{
        context->tx_buf[context->tx_buf_offset] = byte;
        context->tx_buf_offset++;

        // send tx buf
        if (context->tx_buf_offset == context->tx_buf_len) {
                context->send_bytes(context->tx_buf, context->tx_buf_offset);
                context->tx_buf_offset = 0;
        }
}

static void tx_buf_add_byte_stuffed(struct wirelet_context *context, uint8_t byte)
{
        tx_buf_add_byte(context, byte);

        // add stuff byte only if seen 2 header bytes
        if (byte == HEADER_BYTE) {
                context->header_count++;
                if (context->header_count == 2) {
                        tx_buf_add_byte(context, STUFF_BYTE);
                        context->header_count = 0;
                }
        } else {
                context->header_count = 0;
        }
}

static void tx_add_byte(struct wirelet_context *context, uint8_t byte)
{
        if (context->tx_use_buffer)
                tx_buf_add_byte(context, byte);
        else
                context->send_byte(byte);
}

static void tx_add_stuffed(struct wirelet_context *context, uint8_t byte)
{
        if (context->tx_use_buffer)
                tx_buf_add_byte_stuffed(context, byte);
        else
                send_stuffed(context, byte);
}

bool wirelet_start_frame(struct wirelet_context *context, uint16_t payload_len)
{
        if (context == NULL || !context->tx_valid || context->tx_frame_active)
                return false;

        bool use_buffer = context->send_bytes != NULL &&
                          context->tx_buf != NULL && context->tx_buf_len != 0;

        // if buffer to small try sending by byte (should be faster)
        if (use_buffer && context->tx_buf_len <= 2 && context->send_byte != NULL)
                use_buffer = false;

        if (!use_buffer && context->send_byte == NULL)
                return false;

        context->tx_use_buffer = use_buffer;
        context->tx_frame_len = payload_len;
        context->tx_data_len = 0;
        context->tx_buf_offset = 0;
        context->header_count = 0;
        wirelet_crc32_init(&context->crc);
        context->tx_frame_active = true;

        tx_add_byte(context, HEADER_BYTE);
        tx_add_byte(context, HEADER_BYTE);
        tx_add_byte(context, HEADER_BYTE);

        uint8_t length_hi = (uint8_t)(payload_len >> 8);
        uint8_t length_lo = (uint8_t)(payload_len & 0xff);
        wirelet_crc32_step(&context->crc, length_hi);
        tx_add_stuffed(context, length_hi);
        wirelet_crc32_step(&context->crc, length_lo);
        tx_add_stuffed(context, length_lo);
        return true;
}

bool wirelet_add_data(struct wirelet_context *context,
                      const uint8_t *data,
                      uint32_t data_len)
{
        if (context == NULL || !context->tx_valid || !context->tx_frame_active)
                return false;

        if (data == NULL && data_len != 0)
                return false;

        if (data_len > (uint32_t)context->tx_frame_len - context->tx_data_len)
                return false;

        if (data_len != 0)
                wirelet_crc32_step_bytes(&context->crc, data, data_len);

        for (uint32_t i = 0; i < data_len; i++)
                tx_add_stuffed(context, data[i]);

        context->tx_data_len += data_len;
        return true;
}

bool wirelet_end_frame(struct wirelet_context *context)
{
        if (context == NULL || !context->tx_valid || !context->tx_frame_active)
                return false;

        if (context->tx_data_len != context->tx_frame_len)
                return false;

        wirelet_crc32_finalize(&context->crc);
        tx_add_stuffed(context, (uint8_t)((context->crc >> 24) & 0xff));
        tx_add_stuffed(context, (uint8_t)((context->crc >> 16) & 0xff));
        tx_add_stuffed(context, (uint8_t)((context->crc >> 8) & 0xff));
        tx_add_stuffed(context, (uint8_t)((context->crc >> 0) & 0xff));

        tx_add_byte(context, END_BYTE);

        if (context->tx_use_buffer && context->tx_buf_offset != 0) {
                context->send_bytes(context->tx_buf, context->tx_buf_offset);
                context->tx_buf_offset = 0;
        }

        context->tx_frame_active = false;
        return true;
}

bool wirelet_send_frame(struct wirelet_context *context,
                    uint16_t payload_len,
                    const uint8_t *payload)
{
        if (context == NULL || !context->tx_valid || (payload == NULL && payload_len != 0))
                return false;

        if (!wirelet_start_frame(context, payload_len))
                return false;

        if (!wirelet_add_data(context, payload, payload_len))
                return false;

        return wirelet_end_frame(context);
}

static void wirelet_poll_byte_nocheck(struct wirelet_context *context, uint8_t byte)
{
        if (context->rx_header_bytes_seen == 2) {
                context->rx_header_bytes_seen = 0;
                if (byte == HEADER_BYTE) {
                        context->rx_frame_state = WIRELET_STATE_LEN0;
                        return;
                }
                // skip stuff byte if seen 2 header bytes
                if (byte == STUFF_BYTE) {
                        return;
                } else {
                        context->rx_frame_state = WIRELET_STATE_HEADER;
                        return;
                }
        }

        if (byte == HEADER_BYTE) {
                context->rx_header_bytes_seen++;
        } else {
                context->rx_header_bytes_seen = 0;
        }

        switch (context->rx_frame_state) {
        case WIRELET_STATE_HEADER:
                break;

        case WIRELET_STATE_LEN0:
                context->rx_frame_len = (uint16_t)byte << 8;
                context->rx_frame_state = WIRELET_STATE_LEN1;
                wirelet_crc32_init(&context->rx_crc);
                wirelet_crc32_step(&context->rx_crc, byte);
                break;
        case WIRELET_STATE_LEN1:
                context->rx_frame_len |= (uint16_t)byte;
                context->rx_frame_state = WIRELET_STATE_PAYLOAD;
                wirelet_crc32_step(&context->rx_crc, byte);
                if (context->rx_frame_len == 0) {
                        context->rx_frame_state = WIRELET_STATE_CRC0;
                } else if ( context->rx_frame_len > context->rx_buf_len) {
                        context->rx_frame_state = WIRELET_STATE_HEADER;
                        context->rx_header_bytes_seen = 0;
                } else {
                        context->rx_buf_offset = 0;
                }
                break;

        case WIRELET_STATE_PAYLOAD:
                context->rx_frame_buf[context->rx_buf_offset] = byte;
                context->rx_buf_offset++;
                if (context->rx_buf_offset == context->rx_frame_len) {
                        wirelet_crc32_step_bytes(&context->rx_crc,
                                                 context->rx_frame_buf,
                                                 context->rx_frame_len);
                        context->rx_frame_state = WIRELET_STATE_CRC0;
                }
                break;

        case WIRELET_STATE_CRC0:
                context->rx_frame_crc = (uint32_t)byte << 24;
                context->rx_frame_state = WIRELET_STATE_CRC1;
                break;
        case WIRELET_STATE_CRC1:
                context->rx_frame_crc |= (uint32_t)byte << 16;
                context->rx_frame_state = WIRELET_STATE_CRC2;
                break;
        case WIRELET_STATE_CRC2:
                context->rx_frame_crc |= (uint32_t)byte << 8;
                context->rx_frame_state = WIRELET_STATE_CRC3;
                break;
        case WIRELET_STATE_CRC3:
                context->rx_frame_crc |= (uint32_t)byte;
                wirelet_crc32_finalize(&context->rx_crc);
                if (context->rx_crc == context->rx_frame_crc) {
                        context->rx_frame_state = WIRELET_STATE_END;
                } else {
                        context->rx_frame_state = WIRELET_STATE_HEADER;
                        context->rx_header_bytes_seen = 0;
                }
                break;

        case WIRELET_STATE_END:
                context->rx_frame_state = WIRELET_STATE_HEADER;
                if (byte == END_BYTE && context->handle_frame != NULL)
                        context->handle_frame(context->rx_frame_len, context->rx_frame_buf);
                break;
        }
}

bool wirelet_poll_byte(struct wirelet_context *context, uint8_t byte)
{
        if (context == NULL || !context->rx_valid)
                return false;

        wirelet_poll_byte_nocheck(context, byte);
        return true;
}

bool wirelet_poll_bytes(struct wirelet_context *context, const uint8_t *bytes, uint32_t bytes_len)
{
        if (context == NULL || !context->rx_valid || (bytes == NULL && bytes_len != 0))
                return false;

        for (uint32_t i = 0; i < bytes_len; i++) {
                wirelet_poll_byte_nocheck(context,  bytes[i]);
        }

        return true;
}