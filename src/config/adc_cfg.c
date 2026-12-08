#include <config/adc_cfg.h>

void init_adc(){
    // direct assignment clears stale REFS1/MUX3/ADLAR bits
    ADMUX  = (1 << REFS0) | (1 << MUX2) | (1 << MUX1) | (1 << MUX0);
    ADCSRA = (1 << ADEN) | (1 << ADPS2) | (1 << ADPS1) | (1 << ADPS0);
}

static uint32_t adc_read_raw(uint8_t channel){
    uint32_t mid_ADS = 0;
    if( channel == 0){
        ADMUX &= ~(1 << MUX0 );
    }
    else{
        ADMUX |= (1 << MUX0 );
    }
    // dummy conversion so the S&H settles after the MUX switch
    ADCSRA |= ( 1 << ADSC );
    while(ADCSRA & (1 << ADSC));
    for(uint8_t i = 0 ; i < 100; i++){
        ADCSRA |= ( 1 << ADSC );
        while(ADCSRA & (1 << ADSC));
        mid_ADS =  mid_ADS + ADC;
    }
    return mid_ADS;
}

uint16_t adc_read(uint8_t channel){
    uint32_t mid_ADS = adc_read_raw(channel);
    mid_ADS = (mid_ADS * 5) / 100;
    if( mid_ADS > 5000 ){
        mid_ADS = 5000;
    }
    return (uint16_t)(mid_ADS);
}

uint16_t adc_read_scaled(uint8_t channel, uint16_t max_speed){
    uint32_t mid_ADS = adc_read_raw(channel);
    uint32_t scaled = (mid_ADS * (uint32_t)max_speed) / 102300UL;
    if( scaled > max_speed ){
        scaled = max_speed;
    }
    return (uint16_t)scaled;
}
