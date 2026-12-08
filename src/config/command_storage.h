#pragma once
#ifndef _COMMAND_STORAGE_H_
#define _COMMAND_STORAGE_H_

#include <stdint.h>
#include <avr/eeprom.h>
#include <config/settings.h>
#include <model/modbus_request.h>

#define CONFIG_MAGIC   0x5043  // 'PC'
#define CONFIG_VERSION 1

typedef struct {
    uint16_t      magic;
    uint8_t       version;
    uint8_t       panel_id;
    uint16_t      max_speed;
    uint8_t       baud_code;
    uint8_t       parity_code;
    CommandConfig cmds[MAX_REQUESTS];
    uint16_t      crc;
} SystemConfig;

inline void load_default_config(SystemConfig &cfg){
    cfg.magic       = CONFIG_MAGIC;
    cfg.version     = CONFIG_VERSION;
    cfg.panel_id    = PANEL_SYSTEM_ID;
    cfg.max_speed   = DEFAULT_MAX_SPEED;
    cfg.baud_code   = 0;   // 9600
    cfg.parity_code = 2;   // 8O1

    cfg.cmds[STOP_ALL]             = {ALL,      0x06, 0x0000, 1, 0x0000, 0x0000};
    cfg.cmds[START_ALL_CW]         = {ALL,      0x06, 0x0000, 1, 0x0001, 0x0000};
    cfg.cmds[START_ALL_CCW]        = {ALL,      0x06, 0x0000, 1, 0x0002, 0x0000};
    cfg.cmds[LAYER_START_MAX_CW]   = {LAYER_ID, 0x10, 0x0000, 2, 0x0001, 5000};
    cfg.cmds[LAYER_START_MAX_CCW]  = {LAYER_ID, 0x10, 0x0000, 2, 0x0002, 5000};
    cfg.cmds[LAYER_STOP_SET_SPEED] = {LAYER_ID, 0x10, 0x0000, 2, 0x0000, 0x0000};
    cfg.cmds[LAYER_SET_SPEED]      = {LAYER_ID, 0x06, 0x0001, 1, 0x0000, 0x0000};
    cfg.cmds[REEL_SET_SPEED]       = {REEL_ID,  0x06, 0x0001, 1, 0x0000, 0x0000};
    cfg.cmds[LAYER_REVERSE]        = {LAYER_ID, 0x06, 0x0000, 1, 0x0000, 0x0000};
    cfg.crc = 0;
}

inline uint16_t compute_config_crc(const SystemConfig &cfg){
    return modbus_crc16((const uint8_t*)&cfg, sizeof(SystemConfig) - sizeof(uint16_t));
}

inline bool load_config_from_eeprom(SystemConfig &cfg){
    eeprom_read_block(&cfg, (const void*)0, sizeof(SystemConfig));
    if (cfg.magic != CONFIG_MAGIC || cfg.version != CONFIG_VERSION ||
        cfg.crc != compute_config_crc(cfg)) {
        load_default_config(cfg);
        return false;
    }
    return true;
}

inline void save_config_to_eeprom(SystemConfig &cfg){
    cfg.magic   = CONFIG_MAGIC;
    cfg.version = CONFIG_VERSION;
    cfg.crc     = compute_config_crc(cfg);
    eeprom_update_block(&cfg, (void*)0, sizeof(SystemConfig));
}

#endif
