#pragma once
#ifndef _PANEL_CONTROLLER_H_
#define _PANEL_CONTROLLER_H_


#include <stdint.h>

#include <config/settings.h>
#include <model/modbus_request.h>
#include <config/command_storage.h>


#if DEBUG_ENABLED
    #include <config/debug_cfg.h>
#endif
extern "C" {
    #include <config/ms01.h>
    #include <config/adc_cfg.h>
    #include <model/queue.h>
}

#define STOP_STATE  0
/*REEL STATES*/
#define UP_STATE    1
#define DOWN_STATE  2

/*LAYER STATES*/
#define LEFT_STATE  1
#define RIGHT_STATE 2

static inline uint16_t abs_diff(uint16_t a, uint16_t b) {
    return a > b ? a - b : b - a;
}

class PanelController {

private:
    uint8_t winch_running = STOP_STATE;
    uint8_t layer_dir =     STOP_STATE;
    uint8_t clicked = 0;
    uint8_t stop_active = 0;

    uint32_t timer = 0;
    uint32_t key_timer = 0;

    volatile uint16_t reel_pot_prev  = 0;
    volatile uint16_t layer_pot_prev = 0;

    void init_port(){
        DDRC &= ~(1 << UP);             // Set UP pin as input
        PORTC |= (1 << UP);             // Enable pull-up resistor for UP pin

        DDRC &= ~(1 << DOWN);           // Set DOWN pin as input
        PORTC |= (1 << DOWN);           // Enable pull-up resistor for DOWN pin

        DDRB &= ~(1 << LEFT);           // Set LEFT pin as input
        PORTB |= (1 << LEFT);           // Enable pull-up resistor for LEFT pin

        DDRD &= ~(1 << RIGHT);          // Set RIGHT pin as input
        PORTD |= (1 << RIGHT);          // Enable pull-up resistor for RIGHT pin

        DDRD &= ~(1 << STOP);           // Set STOP pin as input

        DDRD &= ~(1 << OVERLOAD);       // Set OVERLOAD pin as input
    }



protected: 
    ModbusCommandPack requests[MAX_REQUESTS];
    SystemConfig sys_cfg;
public:
    inline void init_panel(){
        init_port();
        init_adc();
        init_timer();
#if DEBUG_ENABLED
        run_debug();
        println("start");
#endif
    }

    inline void read_keypad(){
        // non-blocking debounce: sample keys every DEBOUNCE_TICKS
        if(get_ms() - key_timer < DEBOUNCE_TICKS){
            return;
        }
        key_timer = get_ms();

        uint8_t stop_now = (PIND & (1 << STOP)) || ! (PIND & (1 << OVERLOAD));
        if(stop_now && !stop_active){
            // rising edge of STOP/OVERLOAD: flush pending commands, stop once
            queue_clear();
            push(STOP_ALL);
            stop_active = 1;
#if DEBUG_ENABLED 
            println("STOP pressed");
#endif
            winch_running = STOP_STATE;
            layer_dir = STOP_STATE;
            clicked = 0;
        }
        if(!stop_now){
            stop_active = 0;
        }
        if(stop_active){
            // while STOP/OVERLOAD is active ignore all other keys
            return;
        }

        //if button UP is pressed
        if( ! (PINC & (1 << UP)) &&  winch_running == STOP_STATE ){
            push(START_ALL_CW);
#if DEBUG_ENABLED 
            println("UP pressed");
#endif
            winch_running = UP_STATE;
        }
        //if button DOWN is pressed
        if( ! (PINC & (1 << DOWN)) && winch_running == STOP_STATE ){
            push(START_ALL_CCW);
#if DEBUG_ENABLED
            println("DOWN pressed");
#endif
            winch_running = DOWN_STATE;
        }

        if( ! (PINB & (1 << LEFT)) && layer_dir == STOP_STATE ){
            push(LAYER_START_MAX_CCW);
#if DEBUG_ENABLED
            println("LEFT pressed");
#endif

            layer_dir = LEFT_STATE;
            clicked = 1;

        }
        if( ! (PIND & (1 << RIGHT)) && layer_dir == STOP_STATE ){
            push(LAYER_START_MAX_CW);
#if DEBUG_ENABLED
            println("RIGHT pressed");
#endif
            layer_dir = RIGHT_STATE;
            clicked = 1;
        }

        //if btn LEFT and RIGHT released
        if( (PINB & (1 << LEFT)) && (PIND & (1 << RIGHT)) && layer_dir && clicked){
            if(winch_running == UP_STATE){
                if(layer_dir == RIGHT_STATE){
                    //only set speed cmd
                    requests[LAYER_SET_SPEED].set_value(layer_pot_prev, 0);
                    push(LAYER_SET_SPEED);
                }else{
                    // set speed cmd and reverse cmd
                    if(requests[LAYER_STOP_SET_SPEED].get_config().func_code == 0x10 &&
                       requests[LAYER_STOP_SET_SPEED].get_config().reg_count >= 2){
                        requests[LAYER_STOP_SET_SPEED].set_value(layer_pot_prev, 1);
                        push(LAYER_STOP_SET_SPEED);
                    }else{
                        push(LAYER_STOP_SET_SPEED);
                        requests[LAYER_SET_SPEED].set_value(layer_pot_prev, 0);
                        push(LAYER_SET_SPEED);
                    }
                    requests[LAYER_REVERSE].set_value(
                        requests[LAYER_START_MAX_CW].get_config().value0, 0);
                    push(LAYER_REVERSE);
                    //layer_dir = RIGHT_STATE;
                }
                
#if DEBUG_ENABLED
                println("LEFT/RIGHT released & winch is run");
#endif                 
            }
            if(winch_running == DOWN_STATE){
                if(layer_dir == LEFT_STATE){
                    // only set speed cmd
                    requests[LAYER_SET_SPEED].set_value(layer_pot_prev, 0);
                    push(LAYER_SET_SPEED);
                }else{
                    //set speed cmd and reverse cmd
                    if(requests[LAYER_STOP_SET_SPEED].get_config().func_code == 0x10 &&
                       requests[LAYER_STOP_SET_SPEED].get_config().reg_count >= 2){
                        requests[LAYER_STOP_SET_SPEED].set_value(layer_pot_prev, 1);
                        push(LAYER_STOP_SET_SPEED);
                    }else{
                        push(LAYER_STOP_SET_SPEED);
                        requests[LAYER_SET_SPEED].set_value(layer_pot_prev, 0);
                        push(LAYER_SET_SPEED);
                    }
                    requests[LAYER_REVERSE].set_value(
                        requests[LAYER_START_MAX_CCW].get_config().value0, 0);
                    push(LAYER_REVERSE);
                    //layer_dir = LEFT_STATE;
                }
#if DEBUG_ENABLED
                println("LEFT/RIGHT released & winch is run");
#endif       
            }
            if(winch_running == STOP_STATE){
                // winch stopped while traversing: stop the layer too
                if(requests[LAYER_STOP_SET_SPEED].get_config().func_code == 0x10 &&
                   requests[LAYER_STOP_SET_SPEED].get_config().reg_count >= 2){
                    requests[LAYER_STOP_SET_SPEED].set_value(layer_pot_prev, 1);
                }
                push(LAYER_STOP_SET_SPEED);
#if DEBUG_ENABLED
                println(("LEFT/RIGHT released"));
#endif      
                
            }
            layer_dir = STOP_STATE;
           clicked = 0;
        }
    }

    inline void read_potentiometer(){
        if( get_ms() - timer >= POT_POLL_INTERVAL){
            uint16_t reel_value = adc_read_scaled(0, sys_cfg.max_speed);
            uint32_t layer_sum = (uint32_t)adc_read_scaled(1, sys_cfg.max_speed) +
                                 (uint32_t)(K * reel_value);
            uint16_t layer_value = layer_sum > sys_cfg.max_speed ?
                                   sys_cfg.max_speed : (uint16_t)layer_sum;
            if(abs_diff(reel_value, reel_pot_prev) > DELTA){  // if values from potentiometr reel changed refresh freqency on slave devices
                requests[REEL_SET_SPEED].set_value( reel_value, 0 );
                push(REEL_SET_SPEED);
                reel_pot_prev = reel_value;
#if DEBUG_ENABLED
            print(("reel " ));
            println((reel_value));
#endif                
            } 
            if(abs_diff(layer_value, layer_pot_prev) > DELTA){  // if values from potentiometr layer changed refresh freqency on slave devices
                if(layer_dir != STOP_STATE){
                    // user is holding LEFT/RIGHT at max speed: keep track of the
                    // pot value without clobbering the max-speed override
                    layer_pot_prev = layer_value;
                }else{
                    requests[LAYER_SET_SPEED].set_value( layer_value, 0 );
                    push(LAYER_SET_SPEED);
                    layer_pot_prev = layer_value;
#if DEBUG_ENABLED
            print(("Layer " ));
            println((layer_value));
#endif
                }                
            }
            timer = get_ms();
        }
    }
};
#endif
