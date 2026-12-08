#pragma once
#ifndef _DEBUG_CONTROLLER_H_
#define _DEBUG_CONTROLLER_H_



#include <SoftwareSerial.h>
inline SoftwareSerial &debug_serial() {
    static SoftwareSerial debug(8, 10);
    return debug;
}

inline void run_debug() {
    debug_serial().begin(9600);   //SERIAL 8 1 NONE 
}

inline void println(const char * str) {
    debug_serial().println(str);
}

inline void print(const char * str) {
    debug_serial().print(str);
}

inline void print(uint32_t val) {
    debug_serial().print(val);
}

inline void println(uint32_t val) {
    debug_serial().println(val);
}

#endif
