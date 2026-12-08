#pragma once
#ifndef _MODBUS_CONTROLLER_H_
#define _MODBUS_CONTROLLER_H_


#include <controller/panel_controller.h>
#include <stdint.h>

extern "C" {
    #include <form/indicator.h>
}

#define _CHAR_TIMEOUT_ 40

class ModbusController : public PanelController{
private:
    uint8_t counter = 0;     
    uint8_t  state = 0;
    uint32_t timer = 0;
    uint8_t bufferInput[48];

    uint8_t cur_cmd = 0;
    uint8_t try_again_cnt = 0;
        
    inline void pull(){
        uint32_t tm = get_ms();
        counter = 0;     
        while(get_ms() - tm <= _CHAR_TIMEOUT_ && counter < sizeof(bufferInput)){  
            if(Serial.available()){
                tm = get_ms();
                bufferInput[counter] = Serial.read();
                counter++;
            }
        }        
    }
    inline void clearBufferInput(){
        for (uint8_t i = 0; i < sizeof(bufferInput); i++)
        {
            bufferInput[i] = 0; 
        }
        counter = 0;
    }
    inline void init_uart(){
        static const uint32_t baud_table[5] = {9600, 19200, 38400, 57600, 115200};
        static const uint8_t  parity_table[3] = {SERIAL_8N1, SERIAL_8E1, SERIAL_8O1};
        uint32_t baud = baud_table[sys_cfg.baud_code <= 4 ? sys_cfg.baud_code : 0];
        uint8_t  conf = parity_table[sys_cfg.parity_code <= 2 ? sys_cfg.parity_code : 2];
        Serial.begin(baud, conf);
        while(! Serial);
        clearBufferInput();  //init buf
    }

    inline void apply_command_configs(){
        for(uint8_t i = 0; i < MAX_REQUESTS; i++){
            requests[i].configure(sys_cfg.cmds[i]);
        }
    }

    /*=======================SYSTEM MODBUS SLAVE HANDLER============================*/

    // returns 1 if the register exists
    uint8_t read_sys_register(uint16_t addr, uint16_t *val){
        switch(addr){
            case SYS_REG_MAGIC_VER:   *val = 0x5001;              return 1;
            case SYS_REG_CMD_COUNT:   *val = MAX_REQUESTS;        return 1;
            case SYS_REG_ACTION:      *val = 0;                   return 1;
            case SYS_REG_PANEL_ID:    *val = sys_cfg.panel_id;    return 1;
            case SYS_REG_MAX_SPEED:   *val = sys_cfg.max_speed;   return 1;
            case SYS_REG_BAUD_CODE:   *val = sys_cfg.baud_code;   return 1;
            case SYS_REG_PARITY_CODE: *val = sys_cfg.parity_code; return 1;
            default: break;
        }
        if(addr >= SYS_REG_CMD_BASE &&
           addr < SYS_REG_CMD_BASE + MAX_REQUESTS * SYS_REG_CMD_STRIDE){
            uint16_t rel = addr - SYS_REG_CMD_BASE;
            uint8_t idx = rel / SYS_REG_CMD_STRIDE;
            uint8_t off = rel % SYS_REG_CMD_STRIDE;
            const CommandConfig &c = sys_cfg.cmds[idx];
            switch(off){
                case 0: *val = c.slave_id;  return 1;
                case 1: *val = c.func_code; return 1;
                case 2: *val = c.reg_addr;  return 1;
                case 3: *val = c.reg_count; return 1;
                case 4: *val = c.value0;    return 1;
                case 5: *val = c.value1;    return 1;
                default: return 0;
            }
        }
        return 0;
    }

    // validate without mutating: 0 = OK, 2 = illegal address, 3 = illegal value
    uint8_t validate_sys_register(uint16_t addr, uint16_t val){
        switch(addr){
            case SYS_REG_ACTION:
                return (val >= 1 && val <= 3) ? 0 : 3;
            case SYS_REG_PANEL_ID:
                return (val >= 1 && val <= 247) ? 0 : 3;
            case SYS_REG_MAX_SPEED:
                return (val >= 1) ? 0 : 3;
            case SYS_REG_BAUD_CODE:
                return (val <= 4) ? 0 : 3;
            case SYS_REG_PARITY_CODE:
                return (val <= 2) ? 0 : 3;
            default: break;
        }
        if(addr >= SYS_REG_CMD_BASE &&
           addr < SYS_REG_CMD_BASE + MAX_REQUESTS * SYS_REG_CMD_STRIDE){
            switch((addr - SYS_REG_CMD_BASE) % SYS_REG_CMD_STRIDE){
                case 0: return (val <= 247) ? 0 : 3;
                case 1: return (val == 0x06 || val == 0x10) ? 0 : 3;
                case 2: return 0;
                case 3: return (val >= 1 && val <= 2) ? 0 : 3;
                case 4:
                case 5: return 0;
                default: return 2;
            }
        }
        return 2;
    }

    // 0 = OK, 2 = illegal address, 3 = illegal value
    uint8_t write_sys_register(uint16_t addr, uint16_t val){
        switch(addr){
            case SYS_REG_ACTION:
                if(val == 1){
                    save_config_to_eeprom(sys_cfg);
                }else if(val == 2){
                    load_config_from_eeprom(sys_cfg);
                    apply_command_configs();
                }else if(val == 3){
                    load_default_config(sys_cfg);
                    save_config_to_eeprom(sys_cfg);
                    apply_command_configs();
                }else{
                    return 3;
                }
                return 0;
            case SYS_REG_PANEL_ID:
                if(val < 1 || val > 247) return 3;
                sys_cfg.panel_id = (uint8_t)val;
                return 0;
            case SYS_REG_MAX_SPEED:
                if(val < 1) return 3;
                sys_cfg.max_speed = val;
                return 0;
            case SYS_REG_BAUD_CODE:
                if(val > 4) return 3;
                // takes effect on next boot; do not re-init UART mid-response
                sys_cfg.baud_code = (uint8_t)val;
                return 0;
            case SYS_REG_PARITY_CODE:
                if(val > 2) return 3;
                sys_cfg.parity_code = (uint8_t)val;
                return 0;
            default: break;
        }
        if(addr >= SYS_REG_CMD_BASE &&
           addr < SYS_REG_CMD_BASE + MAX_REQUESTS * SYS_REG_CMD_STRIDE){
            uint16_t rel = addr - SYS_REG_CMD_BASE;
            uint8_t idx = rel / SYS_REG_CMD_STRIDE;
            uint8_t off = rel % SYS_REG_CMD_STRIDE;
            CommandConfig &c = sys_cfg.cmds[idx];
            switch(off){
                case 0:
                    if(val > 247) return 3;
                    c.slave_id = (uint8_t)val;
                    break;
                case 1:
                    if(val != 0x06 && val != 0x10) return 3;
                    c.func_code = (uint8_t)val;
                    break;
                case 2:
                    c.reg_addr = val;
                    break;
                case 3:
                    if(val < 1 || val > 2) return 3;
                    c.reg_count = val;
                    break;
                case 4:
                    c.value0 = val;
                    break;
                case 5:
                    c.value1 = val;
                    break;
                default:
                    return 2;
            }
            requests[idx].configure(sys_cfg.cmds[idx]);
            return 0;
        }
        return 2;
    }

    void sys_send(const uint8_t *body, uint8_t len){
        uint16_t crc = modbus_crc16(body, len);
        for(uint8_t i = 0; i < len; i++){
            Serial.write(body[i]);
        }
        Serial.write((uint8_t)(crc >> 8));
        Serial.write((uint8_t)(crc & 0xFF));
        Serial.flush();
    }

    void sys_exception(uint8_t id, uint8_t func, uint8_t code){
        uint8_t body[3] = {id, (uint8_t)(func | 0x80), code};
        sys_send(body, 3);
    }

    void handle_system_request(const uint8_t *req, uint8_t len){
        if(len < 8){
            return;
        }
        // CRC check: silently ignore bad frames (standard Modbus RTU behavior)
        uint16_t crc = ((uint16_t)req[len - 2] << 8) | req[len - 1];
        if(crc != modbus_crc16(req, len - 2)){
            return;
        }
        uint8_t req_id = req[0];
        uint8_t func = req[1];
        uint16_t addr = ((uint16_t)req[2] << 8) | req[3];
        uint16_t qty  = ((uint16_t)req[4] << 8) | req[5];

        if(func == 0x03){
            // Read Holding Registers
            if(qty < 1 || qty > 16){
                sys_exception(req_id, func, 0x03);
                return;
            }
            uint8_t resp[3 + 2 * 16];
            resp[0] = req_id;
            resp[1] = 0x03;
            resp[2] = (uint8_t)(qty * 2);
            for(uint16_t i = 0; i < qty; i++){
                uint16_t val;
                if(!read_sys_register(addr + i, &val)){
                    sys_exception(req_id, func, 0x02);
                    return;
                }
                resp[3 + i * 2] = (uint8_t)(val >> 8);
                resp[4 + i * 2] = (uint8_t)(val & 0xFF);
            }
            sys_send(resp, (uint8_t)(3 + qty * 2));
            return;
        }
        if(func == 0x06){
            // Write Single Register
            uint8_t res = write_sys_register(addr, qty);
            if(res == 2){ sys_exception(req_id, func, 0x02); return; }
            if(res == 3){ sys_exception(req_id, func, 0x03); return; }
            sys_send(req, 6);  // echo request
            return;
        }
        if(func == 0x10){
            // Write Multiple Registers
            if(len < 9) return;
            uint8_t byte_count = req[6];
            if(qty < 1 || qty > 16 || byte_count != qty * 2 ||
               len != (uint8_t)(9 + byte_count)){
                sys_exception(req_id, func, 0x03);
                return;
            }
            // validate all addresses and values first (atomic write)
            for(uint16_t i = 0; i < qty; i++){
                uint16_t val = ((uint16_t)req[7 + i * 2] << 8) | req[8 + i * 2];
                uint8_t res = validate_sys_register(addr + i, val);
                if(res == 2){ sys_exception(req_id, func, 0x02); return; }
                if(res == 3){ sys_exception(req_id, func, 0x03); return; }
            }
            for(uint16_t i = 0; i < qty; i++){
                uint16_t val = ((uint16_t)req[7 + i * 2] << 8) | req[8 + i * 2];
                write_sys_register(addr + i, val);
            }
            uint8_t resp[6] = {req_id, 0x10, req[2], req[3], req[4], req[5]};
            sys_send(resp, 6);
            return;
        }
        sys_exception(req_id, func, 0x01);  // Illegal Function
    }

public:
    inline void init_modbus(){
        load_config_from_eeprom(sys_cfg);
        apply_command_configs();
        init_uart();
        init_indicator();
    }          

    void modbus_automate(){
        if(state == 0){
            if(Serial.available()){
                pull();
                if(counter >= 4 && bufferInput[0] == sys_cfg.panel_id){
                    handle_system_request(bufferInput, counter);
                }
                clearBufferInput();
            }
            if(!isempty() && get_ms() - timer >= T240){ //send command t240 interval
                cur_cmd = pop();
                if(cur_cmd < MAX_REQUESTS){
                    requests[cur_cmd].send();
                    timer = get_ms();   // only restart the interval on a real send
#if DEBUG_ENABLED  
                    print(cur_cmd);
                    println("cure");
#endif                    
                    if(requests[cur_cmd].get_id() == ALL){
                        // broadcast: no response expected, LED feedback now
                        if(cur_cmd == START_ALL_CW){
                            up_btn_led_on();
                        }
                        if(cur_cmd == START_ALL_CCW){
                            down_btn_led_on();
                        }
                        if(cur_cmd == STOP_ALL){
                            led_off();
                        }
                        state = 2;  // broadcast turnaround wait
                    }else{
                        state = 1;  // wait for slave response
                    }
                }
            }
        }
        else if(state == 1){
            if(Serial.available()){
                pull();// read answer
            }
            if((get_ms() - timer >= TIMEOUT) || (counter > 0)){
                uint8_t status = (counter > 0) ?
                    requests[cur_cmd].handle(bufferInput, counter) : 4;
                clearBufferInput();

                if(status == 0){
                    try_again_cnt = 0;
                    //LED CONTROL
                    if(cur_cmd == START_ALL_CW){
                        up_btn_led_on();
                    }
                    if(cur_cmd == START_ALL_CCW){
                        down_btn_led_on();
                    }
                    if(cur_cmd == STOP_ALL){
                        led_off();
                    }
#if DEBUG_ENABLED
                    println("success");
#endif
                }else if(cur_cmd != LAYER_SET_SPEED && cur_cmd != REEL_SET_SPEED){
                    // TRY SEND AGAIN 
                    if(try_again_cnt < MAX_TRY_COUNT){
                        push(cur_cmd);
                        try_again_cnt++;
                    }else{
                        error_view();   // LED UP AND LED DOWN ENABLE
                        try_again_cnt = 0;
                    }
#if DEBUG_ENABLED
                    if(status == 1){
                        println("trash");
                    }
                    if(status == 2){
                       println("crc err");
                    }
                    if(status == 3){
                        println("noise");
                    }
                    if(status == 4){
                        println("timeout");
                    }
#endif
                }
                state = 0;
                timer = get_ms();
            }
        }
        else if(state == 2){
            // broadcast turnaround delay
            if(get_ms() - timer >= BROADCAST_DELAY){
                state = 0;
                timer = get_ms();
            }
        }
    }

};
#endif      
