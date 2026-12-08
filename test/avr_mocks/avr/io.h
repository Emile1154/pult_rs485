#pragma once
#ifndef MOCK_AVR_IO_H
#define MOCK_AVR_IO_H

#include <stdint.h>

/* GPIO registers */
extern volatile uint8_t DDRB,  PORTB,  PINB;
extern volatile uint8_t DDRC,  PORTC,  PINC;
extern volatile uint8_t DDRD,  PORTD,  PIND;

/* Port B bits */
#define PB0 0
#define PB1 1
#define PB2 2
#define PB3 3
#define PB4 4
#define PB5 5
#define PB6 6
#define PB7 7
/* Port C bits */
#define PC0 0
#define PC1 1
#define PC2 2
#define PC3 3
#define PC4 4
#define PC5 5
#define PC6 6
/* Port D bits */
#define PD0 0
#define PD1 1
#define PD2 2
#define PD3 3
#define PD4 4
#define PD5 5
#define PD6 6
#define PD7 7

#define _BV(bit) (1 << (bit))

/* ADC registers */
extern volatile uint8_t  ADMUX;
extern volatile uint8_t  mock_adcsra;
extern volatile uint16_t mock_adc_value;
/* Every access to ADCSRA clears ADSC: a conversion completes instantly. */
static inline volatile uint8_t *adcsra_reg(void) {
    mock_adcsra &= (uint8_t)~(1 << 6);
    return &mock_adcsra;
}
#define ADCSRA (*adcsra_reg())
#define ADC    mock_adc_value

#define REFS0 6
#define REFS1 7
#define ADLAR 5
#define MUX0  0
#define MUX1  1
#define MUX2  2
#define MUX3  3
#define ADEN  7
#define ADSC  6
#define ADPS0 0
#define ADPS1 1
#define ADPS2 2

/* Timer1 registers */
extern volatile uint8_t  TCCR1A, TCCR1B, TIMSK1;
extern volatile uint16_t TCNT1, OCR1A;

#define WGM12  3
#define WGM13  4
#define CS10   0
#define CS11   1
#define CS12   2
#define OCIE1A 1

#endif
