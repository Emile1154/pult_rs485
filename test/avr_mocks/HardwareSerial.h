#pragma once
#ifndef MOCK_HARDWARE_SERIAL_H
#define MOCK_HARDWARE_SERIAL_H

#include <stdint.h>
#include <stddef.h>

#define SERIAL_8N1 0x06
#define SERIAL_8E1 0x26
#define SERIAL_8O1 0x36

class HardwareSerial {
public:
    void begin(unsigned long baud, uint8_t config = SERIAL_8N1);
    int available();
    int read();
    size_t write(uint8_t b);
    void flush();
    operator bool() const { return true; }

    /* ----- test interface ----- */
    static const int BUF = 512;
    uint8_t rx_buf[BUF];
    int rx_len = 0;
    int rx_pos = 0;
    uint8_t tx_buf[BUF];
    int tx_len = 0;
    unsigned long last_baud = 0;
    uint8_t last_config = 0;
    int flush_count = 0;
    /* when true, read()/available() advance the firmware tick counter so
     * pull()'s inter-character timeout loop terminates */
    bool auto_advance_time = false;

    void feed(const uint8_t *data, int n);
    void tx_clear() { tx_len = 0; }
};

extern HardwareSerial Serial;

#endif
