/* Host-side implementations of the AVR/Arduino mocks. */

#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <HardwareSerial.h>
#include <Arduino.h>

extern "C" volatile uint32_t t_timer;

/* GPIO registers */
volatile uint8_t DDRB, PORTB, PINB;
volatile uint8_t DDRC, PORTC, PINC;
volatile uint8_t DDRD, PORTD, PIND;

/* ADC registers */
volatile uint8_t  ADMUX, mock_adcsra;
volatile uint16_t mock_adc_value;

/* Timer1 registers */
volatile uint8_t  TCCR1A, TCCR1B, TIMSK1;
volatile uint16_t TCNT1, OCR1A;

/* EEPROM */
uint8_t mock_eeprom[1024];

extern "C" void eeprom_read_block(void *dst, const void *src, size_t n) {
    memcpy(dst, mock_eeprom + (uintptr_t)src, n);
}
extern "C" void eeprom_write_block(const void *src, void *dst, size_t n) {
    memcpy(mock_eeprom + (uintptr_t)dst, src, n);
}
extern "C" void eeprom_update_block(const void *src, void *dst, size_t n) {
    memcpy(mock_eeprom + (uintptr_t)dst, src, n);
}

/* HardwareSerial */
HardwareSerial Serial;

void HardwareSerial::begin(unsigned long baud, uint8_t config) {
    last_baud = baud;
    last_config = config;
}

int HardwareSerial::available() {
    if (auto_advance_time) t_timer += 1;
    return rx_len - rx_pos;
}

int HardwareSerial::read() {
    if (auto_advance_time) t_timer += 4;
    if (rx_pos >= rx_len) return -1;
    return rx_buf[rx_pos++];
}

size_t HardwareSerial::write(uint8_t b) {
    if (tx_len < BUF) tx_buf[tx_len++] = b;
    return 1;
}

void HardwareSerial::flush() {
    flush_count++;
}

void HardwareSerial::feed(const uint8_t *data, int n) {
    for (int i = 0; i < n && rx_len < BUF; i++) {
        rx_buf[rx_len++] = data[i];
    }
}

void init() {}
