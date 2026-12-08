#pragma once
#ifndef MOCK_AVR_EEPROM_H
#define MOCK_AVR_EEPROM_H

#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

extern uint8_t mock_eeprom[1024];

void eeprom_read_block(void *dst, const void *src, size_t n);
void eeprom_write_block(const void *src, void *dst, size_t n);
void eeprom_update_block(const void *src, void *dst, size_t n);

#ifdef __cplusplus
}
#endif

#endif
