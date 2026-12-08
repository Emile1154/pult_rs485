#include <config/ms01.h>

volatile uint32_t t_timer = 0;

ISR(TIMER1_COMPA_vect){
    t_timer++;
}

void init_timer(void){
    TCCR1A = 0; // Set Timer1 control registers to 0
    TCCR1B = 0;
    TCNT1 = 0; // Initialize the counter value to 0
    // in CTC mode freqency_interrupt = F_CPU/(div * (OCR1A+1)) OCR1A 16bit value 0-65535 dec 
    // frequency_interrupt = 10kHz
    // OCR1A must be set before enabling the compare interrupt
    OCR1A = 199;
    TIMSK1 |= (1 << OCIE1A); //enable compare 
    TCCR1B = (1 << WGM12) | (1 << CS11); //div 8, CTC mode
    sei();
}


uint32_t get_ms(){
    uint32_t result;
    // mutex
    ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
        result = t_timer;
    }
    return result;
}
