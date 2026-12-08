#pragma once
#ifndef _MODBUS_REQUEST_H_
#define _MODBUS_REQUEST_H_

#include <stdint.h>
#include <HardwareSerial.h>

// Standard Modbus RTU CRC16. Returns the value already swapped so that
// the high byte of the return value is transmitted first, matching the
// existing wire order (e.g. "01 03 00 00 00 02" -> wire "C4 0B" -> 0xC40B).
inline uint16_t modbus_crc16(const uint8_t *buffer, uint16_t len){
    uint16_t crc = 0xFFFF;
    for (uint16_t i = 0; i < len; i++) {
        crc ^= buffer[i];
        for (uint8_t j = 0; j < 8; j++) {
            if (crc & 0x0001) {
                crc = (crc >> 1) ^ 0xA001;
            } else {
                crc >>= 1;
            }
        }
    }
    return (uint16_t)((crc << 8) | (crc >> 8));
}

typedef struct {
    uint8_t  slave_id;
    uint8_t  func_code;  // 0x06 or 0x10
    uint16_t reg_addr;
    uint16_t reg_count;  // 1 for 0x06; 1..2 for 0x10
    uint16_t value0;
    uint16_t value1;
} CommandConfig;

// Unified, zero-heap-allocation Modbus write command (0x06 / 0x10).
// Max frame: 0x10 with 2 registers = 7 + 4 + 2 = 13 bytes.
class ModbusCommandPack {
public:
    CommandConfig cfg;
    uint8_t frame[13];
    uint8_t frame_len = 0;

    void configure(const CommandConfig &c){
        cfg = c;
        if (cfg.func_code != 0x10) {
            cfg.func_code = 0x06;
        }
        if (cfg.func_code == 0x06) {
            cfg.reg_count = 1;
        } else {
            if (cfg.reg_count < 1) cfg.reg_count = 1;
            if (cfg.reg_count > 2) cfg.reg_count = 2;
        }
        rebuild();
    }

    const CommandConfig &get_config() const {
        return cfg;
    }

    uint8_t get_id() const {
        return cfg.slave_id;
    }

    void set_value(uint16_t value, uint8_t reg){
        if (reg == 0) {
            cfg.value0 = value;
        } else if (reg == 1 && cfg.func_code == 0x10 && cfg.reg_count >= 2) {
            cfg.value1 = value;
        } else {
            return;
        }
        rebuild();
    }

    void send(){
        for (uint8_t i = 0; i < frame_len; i++) {
            Serial.write(frame[i]);
        }
        Serial.flush();
    }

    // 0 = OK, 1 = bad length / slave mismatch, 2 = CRC error,
    // 3 = header / exception mismatch
    uint8_t handle(const uint8_t *answer, uint8_t len){
        if (len != 8) {
            return 1;
        }
        if (answer[0] != cfg.slave_id) {
            return 1;
        }
        uint16_t crc = ((uint16_t)answer[6] << 8) | answer[7];
        if (crc != modbus_crc16(answer, 6)) {
            return 2;
        }
        if (answer[1] != cfg.func_code) {
            return 3;
        }
        if (answer[2] != (uint8_t)(cfg.reg_addr >> 8) ||
            answer[3] != (uint8_t)(cfg.reg_addr & 0xFF)) {
            return 3;
        }
        if (cfg.func_code == 0x10) {
            if (answer[4] != (uint8_t)(cfg.reg_count >> 8) ||
                answer[5] != (uint8_t)(cfg.reg_count & 0xFF)) {
                return 3;
            }
        }
        return 0;
    }

private:
    void rebuild(){
        frame[0] = cfg.slave_id;
        frame[1] = cfg.func_code;
        frame[2] = (uint8_t)(cfg.reg_addr >> 8);
        frame[3] = (uint8_t)(cfg.reg_addr & 0xFF);
        uint8_t body;
        if (cfg.func_code == 0x06) {
            frame[4] = (uint8_t)(cfg.value0 >> 8);
            frame[5] = (uint8_t)(cfg.value0 & 0xFF);
            body = 6;
        } else {
            frame[4] = (uint8_t)(cfg.reg_count >> 8);
            frame[5] = (uint8_t)(cfg.reg_count & 0xFF);
            frame[6] = (uint8_t)(cfg.reg_count * 2);
            frame[7] = (uint8_t)(cfg.value0 >> 8);
            frame[8] = (uint8_t)(cfg.value0 & 0xFF);
            body = 9;
            if (cfg.reg_count >= 2) {
                frame[9]  = (uint8_t)(cfg.value1 >> 8);
                frame[10] = (uint8_t)(cfg.value1 & 0xFF);
                body = 11;
            }
        }
        uint16_t crc = modbus_crc16(frame, body);
        frame[body]     = (uint8_t)(crc >> 8);
        frame[body + 1] = (uint8_t)(crc & 0xFF);
        frame_len = body + 2;
    }
};

#endif
