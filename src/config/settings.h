#pragma once
#ifndef _SETTINGS_H_
#define _SETTINGS_H_

#include <avr/io.h>


#define DEBUG_ENABLED 1                  //software uart enable
/*=======================KEYPAD AND POTENTIOMETR SETTINGS===========================*/
#define K         0.4                    //multiply component make link with potentiometers 
#define DELTA     99                     //threashold to change value potentiometer,

#define OVERLOAD  PD4                    // INT0 interrupt connected
#define STOP      PD2                    // INT1 interrupt connected

#define RIGHT     PD6                    // layer direction right button
#define LEFT      PB1                    // layer direction left button

#define UP        PC3                    // reel direction up button
#define LED_UP    PC2                    //LED in button

#define DOWN      PC1                    //reel direction down button
#define LED_DOWN  PC0                    //LED in button

/*============================MODBUS RTU SETTINGS===================================*/
#define SPEED          9600              // baudrate               
#define INTERVAL       120               // 12ms setup in CF
#define T240           500               // wait for next send after get answer
#define MAX_TRY_COUNT  15                // max count send packet if have problem in sending
#define TIMEOUT        3000              // timeout for reading 300 ms

#define ALL            0x00              // address for all devices
#define REEL_ID        0x01              // address for reel driver
#define LAYER_ID       0x02              // address for layer driver
#define INSTRUMENT_ID  0x03              // address for instrument

//REQUESTS DECLARATION. like as request_arr[DECLARATION];  
#define STOP_ALL              0    
#define START_ALL_CW          1 
#define START_ALL_CCW         2
#define LAYER_START_MAX_CW    3
#define LAYER_START_MAX_CCW   4
#define LAYER_STOP_SET_SPEED  5
#define LAYER_SET_SPEED       6
#define REEL_SET_SPEED        7
#define LAYER_REVERSE         8

#define MAX_REQUESTS          9          //max size for request_arr;  
#define MAX_SIZE_QUEUE        64         // queue request max size

/*=======================SYSTEM CONFIGURATION SETTINGS==============================*/
#define PANEL_SYSTEM_ID       247        // 0xF7 default slave address for system commands
#define DEFAULT_MAX_SPEED     5000
#define POT_POLL_INTERVAL     2000       // 200 ms at 10 kHz tick rate
#define DEBOUNCE_TICKS        250        // 25 ms at 10 kHz tick rate
#define BROADCAST_DELAY       500        // 50 ms turnaround delay after broadcast address 0

/*=======================SYSTEM MODBUS REGISTERS====================================*/
#define SYS_REG_MAGIC_VER     0x0000     // read-only, returns 0x5001
#define SYS_REG_CMD_COUNT     0x0001     // read-only, returns MAX_REQUESTS
#define SYS_REG_ACTION        0x0002     // write-only: 1=save, 2=load, 3=reset defaults
#define SYS_REG_PANEL_ID      0x0003     // R/W, valid 1..247
#define SYS_REG_MAX_SPEED     0x0004     // R/W, valid 1..65535
#define SYS_REG_BAUD_CODE     0x0005     // R/W, 0=9600..4=115200
#define SYS_REG_PARITY_CODE   0x0006     // R/W, 0=8N1, 1=8E1, 2=8O1
#define SYS_REG_CMD_BASE      0x0100     // command i occupies base + i*8 .. +5
#define SYS_REG_CMD_STRIDE    8

#endif