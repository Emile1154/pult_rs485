#pragma once
#ifndef MOCK_SOFTWARE_SERIAL_H
#define MOCK_SOFTWARE_SERIAL_H

#include <stdint.h>

class SoftwareSerial {
public:
    SoftwareSerial(int rx, int tx) { (void)rx; (void)tx; }
    void begin(unsigned long baud) { (void)baud; }
    void print(const char *s) { (void)s; }
    void print(uint32_t v) { (void)v; }
    void println(const char *s) { (void)s; }
    void println(uint32_t v) { (void)v; }
};

#endif
