#pragma once
#ifndef MOCK_AVR_INTERRUPT_H
#define MOCK_AVR_INTERRUPT_H

#define TIMER1_COMPA_vect timer1_compa_isr
#define ISR(vector) void vector(void)

static inline void sei(void) {}
static inline void cli(void) {}

#endif
