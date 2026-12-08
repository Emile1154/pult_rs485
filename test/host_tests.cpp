/* Host unit tests for pult_rs485 firmware.
 * Compiles the real firmware headers/sources against test/avr_mocks. */

#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <initializer_list>

extern "C" {
    #include <config/ms01.h>
    #include <config/adc_cfg.h>
    #include <model/queue.h>
    #include <form/indicator.h>
}

#include <controller/panel_controller.h>
#include <controller/modbus_controller.h>

extern "C" volatile uint32_t t_timer;
extern volatile uint8_t PINB, PINC, PIND, PORTC;
extern volatile uint16_t mock_adc_value;
extern uint8_t mock_eeprom[1024];

static int checks = 0, fails = 0;
#define CHECK(cond) do { \
    checks++; \
    if(!(cond)){ fails++; printf("FAIL %d: %s\n", __LINE__, #cond); } \
} while(0)

class TestPanel : public ModbusController {
public:
    using PanelController::sys_cfg;
    using PanelController::requests;
};

static void set_ms(uint32_t v) { t_timer = v; }
static void advance_ms(uint32_t v) { t_timer += v; }

static void keys_idle() {
    PINB = 0xFF;               // LEFT (PB1) released
    PINC = 0xFF;               // UP/DOWN released
    PIND = 0xFF & ~(1 << PD2); // STOP released (active high), OVERLOAD released
}

/* build a modbus RTU frame: body + crc */
static int mk_frame(uint8_t *out, const uint8_t *body, int n) {
    memcpy(out, body, n);
    uint16_t crc = modbus_crc16(out, n);
    out[n]     = (uint8_t)(crc >> 8);
    out[n + 1] = (uint8_t)(crc & 0xFF);
    return n + 2;
}

static int mk_frame(uint8_t *out, std::initializer_list<uint8_t> body) {
    int i = 0;
    for (uint8_t b : body) out[i++] = b;
    uint16_t crc = modbus_crc16(out, i);
    out[i]     = (uint8_t)(crc >> 8);
    out[i + 1] = (uint8_t)(crc & 0xFF);
    return i + 2;
}

/* feed a system request and run one automate pass; returns reply len */
static int run_sys(TestPanel &p, const uint8_t *req, int len) {
    Serial.tx_clear();
    Serial.feed(req, len);
    p.modbus_automate();
    return Serial.tx_len;
}

static bool tx_crc_ok() {
    int n = Serial.tx_len;
    if (n < 4) return false;
    uint16_t crc = ((uint16_t)Serial.tx_buf[n-2] << 8) | Serial.tx_buf[n-1];
    return crc == modbus_crc16(Serial.tx_buf, n - 2);
}

/* ------------------------------------------------------------------ */

static void test_crc16() {
    const uint8_t v1[] = {0x01, 0x03, 0x00, 0x00, 0x00, 0x02};
    CHECK(modbus_crc16(v1, 6) == 0xC40B);
    const uint8_t v2[] = {0x02, 0x10, 0x00, 0x00, 0x00, 0x02, 0x04, 0x00, 0x01, 0x13, 0x88};
    CHECK(modbus_crc16(v2, 11) == 0xA07D);
    printf("test_crc16 done\n");
}

static void test_queue() {
    queue_clear();
    CHECK(isempty());
    for (int i = 0; i < MAX_SIZE_QUEUE; i++) push((uint8_t)i);
    CHECK(isfull());
    push(0xEE);  // dropped
    for (int i = 0; i < MAX_SIZE_QUEUE; i++) CHECK(pop() == i);
    CHECK(isempty());
    CHECK(pop() == 255);
    push(1); push(2); push(3);
    queue_clear();
    CHECK(isempty());
    // wrap-around sanity
    for (int i = 0; i < MAX_SIZE_QUEUE + 5; i++) {
        if (isfull()) CHECK(pop() != 255);
        push((uint8_t)i);
    }
    queue_clear();
    printf("test_queue done\n");
}

static void test_command_pack() {
    ModbusCommandPack pk;
    CommandConfig c = {0x02, 0x06, 0x0001, 1, 0x1234, 0x0000};
    pk.configure(c);
    Serial.tx_clear();
    pk.send();
    const uint8_t exp[] = {0x02, 0x06, 0x00, 0x01, 0x12, 0x34};
    CHECK(Serial.tx_len == 8);
    CHECK(memcmp(Serial.tx_buf, exp, 6) == 0);
    CHECK(tx_crc_ok());

    // valid 0x06 echo
    uint8_t ans[16];
    int al = mk_frame(ans, exp, 6);
    CHECK(pk.handle(ans, al) == 0);
    CHECK(pk.handle(ans, 7) == 1);            // bad len
    ans[0] = 0x03; mk_frame(ans, ans, 6);     // rebuild crc with wrong id
    {
        uint8_t a2[8]; memcpy(a2, exp, 6); a2[0] = 0x03;
        int l2 = mk_frame(a2, a2, 6);
        CHECK(pk.handle(a2, l2) == 1);        // slave mismatch
    }
    {
        uint8_t a2[8]; memcpy(a2, exp, 6); a2[6] ^= 0xFF; a2[7] = 0;
        int l2 = mk_frame(ans, a2, 6); (void)l2;
        uint8_t bad[8]; memcpy(bad, a2, 6);
        uint16_t crc = modbus_crc16(bad, 6);
        bad[6] = (crc >> 8) ^ 0xFF; bad[7] = crc & 0xFF;
        CHECK(pk.handle(bad, 8) == 2);        // CRC error
    }
    {
        uint8_t a2[8] = {0x02, 0x86, 0x00, 0x01, 0x00, 0x00, 0, 0}; // exception frame
        int l2 = mk_frame(a2, a2, 6);
        CHECK(pk.handle(a2, l2) == 3);        // exception rejected
    }

    // 0x10 framing, 2 registers
    CommandConfig g = {0x02, 0x10, 0x0000, 2, 0x0001, 5000};
    pk.configure(g);
    Serial.tx_clear();
    pk.send();
    CHECK(Serial.tx_len == 13);
    CHECK(Serial.tx_buf[6] == 4);
    CHECK(Serial.tx_buf[7] == 0x00 && Serial.tx_buf[8] == 0x01);
    CHECK(Serial.tx_buf[9] == 0x13 && Serial.tx_buf[10] == 0x88);
    CHECK(tx_crc_ok());

    uint8_t hdr[6] = {0x02, 0x10, 0x00, 0x00, 0x00, 0x02};
    al = mk_frame(ans, hdr, 6);
    CHECK(pk.handle(ans, al) == 0);
    ans[5] = 0x01; // wrong count low byte (byte 5 check)
    int al2 = mk_frame(ans, ans, 6);
    CHECK(pk.handle(ans, al2) == 3);

    // set_value bounds
    pk.set_value(0xABCD, 1);
    CHECK(pk.frame[9] == 0xAB && pk.frame[10] == 0xCD);
    uint8_t f5 = pk.frame[5];
    pk.set_value(0x9999, 2);            // out of range: ignored
    CHECK(pk.frame[9] == 0xAB && pk.frame[10] == 0xCD);
    CHECK(pk.frame[5] == f5);
    pk.set_value(0x2222, 0);
    CHECK(pk.frame[7] == 0x22 && pk.frame[8] == 0x22);

    // set_value reg 1 ignored on 0x06
    pk.configure(c);
    pk.set_value(0x7777, 1);
    CHECK(pk.cfg.value1 == 0x0000);
    printf("test_command_pack done\n");
}

static void test_eeprom() {
    memset(mock_eeprom, 0xFF, sizeof(mock_eeprom) - 512);
    // actually wipe the config region
    memset(mock_eeprom, 0xFF, 256);

    SystemConfig cfg;
    CHECK(load_config_from_eeprom(cfg) == false);   // corrupt -> defaults
    CHECK(cfg.panel_id == PANEL_SYSTEM_ID);
    CHECK(cfg.max_speed == DEFAULT_MAX_SPEED);
    CHECK(cfg.cmds[LAYER_START_MAX_CW].func_code == 0x10);
    CHECK(cfg.cmds[LAYER_START_MAX_CW].value1 == 5000);

    cfg.panel_id = 42;
    cfg.cmds[REEL_SET_SPEED].reg_addr = 0x2001;
    save_config_to_eeprom(cfg);

    SystemConfig back;
    CHECK(load_config_from_eeprom(back) == true);
    CHECK(back.panel_id == 42);
    CHECK(back.cmds[REEL_SET_SPEED].reg_addr == 0x2001);

    mock_eeprom[5] ^= 0xFF;   // corrupt
    CHECK(load_config_from_eeprom(back) == false);
    CHECK(back.panel_id == PANEL_SYSTEM_ID);
    printf("test_eeprom done\n");
}

static void test_system_commands() {
    memset(mock_eeprom, 0xFF, 256);
    TestPanel p;
    p.init_modbus();
    queue_clear();
    set_ms(10000);
    uint8_t req[64];

    /* 0x03 read magic/version */
    int len = mk_frame(req, {PANEL_SYSTEM_ID, 0x03, 0x00, 0x00, 0x00, 0x01});
    CHECK(run_sys(p, req, len) == 7);
    CHECK(Serial.tx_buf[0] == PANEL_SYSTEM_ID && Serial.tx_buf[1] == 0x03);
    CHECK(Serial.tx_buf[3] == 0x50 && Serial.tx_buf[4] == 0x01);
    CHECK(tx_crc_ok());

    /* 0x03 read command count */
    len = mk_frame(req, {PANEL_SYSTEM_ID, 0x03, 0x00, 0x01, 0x00, 0x01});
    CHECK(run_sys(p, req, len) == 7);
    CHECK(Serial.tx_buf[4] == MAX_REQUESTS);

    /* 0x03 read command slot 0x0100 (STOP_ALL: id 0, fc 6, addr 0, cnt 1, v0 0, v1 0) */
    len = mk_frame(req, {PANEL_SYSTEM_ID, 0x03, 0x01, 0x00, 0x00, 0x06});
    CHECK(run_sys(p, req, len) == 17);
    CHECK(Serial.tx_buf[2] == 12);
    CHECK(Serial.tx_buf[4] == 0x00);          // slave_id ALL
    CHECK(Serial.tx_buf[6] == 0x06);          // func 0x06
    CHECK(tx_crc_ok());

    /* 0x06 modify START_ALL_CW value0 -> 0x0011 (idx1, offset4 => 0x010C) */
    len = mk_frame(req, {PANEL_SYSTEM_ID, 0x06, 0x01, 0x0C, 0x00, 0x11});
    CHECK(run_sys(p, req, len) == 8);         // echo
    CHECK(memcmp(Serial.tx_buf, req, 8) == 0);
    CHECK(p.sys_cfg.cmds[START_ALL_CW].value0 == 0x0011);

    /* push START_ALL_CW and verify the outgoing frame uses new value */
    queue_clear();
    Serial.tx_clear();
    push(START_ALL_CW);
    advance_ms(1000);
    p.modbus_automate();
    CHECK(Serial.tx_len == 8);
    CHECK(Serial.tx_buf[0] == 0x00 && Serial.tx_buf[1] == 0x06);
    CHECK(Serial.tx_buf[4] == 0x00 && Serial.tx_buf[5] == 0x11);
    CHECK(tx_crc_ok());

    /* broadcast: wait for turnaround then drain retry state */
    advance_ms(1000);
    p.modbus_automate();

    /* 0x10 write full REEL_SET_SPEED block: slave 1, fc 06, reg 0x2001, cnt 1, v0 */
    uint8_t body[] = {PANEL_SYSTEM_ID, 0x10, 0x01, 0x38, 0x00, 0x06, 0x0C,
                      0x00, 0x01, 0x00, 0x06, 0x20, 0x01, 0x00, 0x01,
                      0x12, 0x34, 0x56, 0x78};
    len = mk_frame(req, body, 19);
    CHECK(run_sys(p, req, len) == 8);
    CHECK(Serial.tx_buf[1] == 0x10 && tx_crc_ok());
    CHECK(p.sys_cfg.cmds[REEL_SET_SPEED].slave_id == 1);
    CHECK(p.sys_cfg.cmds[REEL_SET_SPEED].func_code == 0x06);
    CHECK(p.sys_cfg.cmds[REEL_SET_SPEED].reg_addr == 0x2001);
    CHECK(p.sys_cfg.cmds[REEL_SET_SPEED].value0 == 0x1234);

    /* verify outgoing REEL_SET_SPEED frame */
    queue_clear();
    Serial.tx_clear();
    push(REEL_SET_SPEED);
    advance_ms(2000);
    p.modbus_automate();
    CHECK(Serial.tx_len == 8);
    CHECK(Serial.tx_buf[0] == 0x01 && Serial.tx_buf[1] == 0x06);
    CHECK(Serial.tx_buf[2] == 0x20 && Serial.tx_buf[3] == 0x01);
    CHECK(Serial.tx_buf[4] == 0x12 && Serial.tx_buf[5] == 0x34);
    CHECK(tx_crc_ok());
    /* let it time out so state returns to 0 (SET_SPEED not retried) */
    advance_ms(TIMEOUT + 1);
    p.modbus_automate();

    /* change panel id via 0x06, then ACTION = 1: save to EEPROM */
    len = mk_frame(req, {PANEL_SYSTEM_ID, 0x06, 0x00, 0x03, 0x00, 0x4D});
    CHECK(run_sys(p, req, len) == 8);
    CHECK(p.sys_cfg.panel_id == 77);
    len = mk_frame(req, {0x4D, 0x06, 0x00, 0x02, 0x00, 0x01});
    CHECK(run_sys(p, req, len) == 8);

    /* re-instantiate: persisted config must load back */
    {
        TestPanel p2;
        p2.init_modbus();
        CHECK(p2.sys_cfg.panel_id == 77);
        CHECK(p2.sys_cfg.cmds[REEL_SET_SPEED].reg_addr == 0x2001);
        CHECK(p2.requests[REEL_SET_SPEED].get_config().reg_addr == 0x2001);
    }

    /* ACTION = 3: reset defaults (panel id is still 77 until reset) */
    len = mk_frame(req, {0x4D, 0x06, 0x00, 0x02, 0x00, 0x03});
    CHECK(run_sys(p, req, len) == 8);
    CHECK(p.sys_cfg.panel_id == PANEL_SYSTEM_ID);
    CHECK(p.sys_cfg.cmds[REEL_SET_SPEED].slave_id == REEL_ID);
    {
        TestPanel p3;
        p3.init_modbus();
        CHECK(p3.sys_cfg.panel_id == PANEL_SYSTEM_ID);
    }

    /* exception: illegal function */
    len = mk_frame(req, {PANEL_SYSTEM_ID, 0x05, 0x00, 0x00, 0x00, 0x00});
    CHECK(run_sys(p, req, len) == 5);
    CHECK(Serial.tx_buf[1] == 0x85 && Serial.tx_buf[2] == 0x01);

    /* exception: illegal address */
    len = mk_frame(req, {PANEL_SYSTEM_ID, 0x06, 0x09, 0x00, 0x00, 0x00});
    CHECK(run_sys(p, req, len) == 5);
    CHECK(Serial.tx_buf[1] == 0x86 && Serial.tx_buf[2] == 0x02);

    /* exception: illegal value */
    len = mk_frame(req, {PANEL_SYSTEM_ID, 0x06, 0x00, 0x03, 0x00, 0x00});
    CHECK(run_sys(p, req, len) == 5);
    CHECK(Serial.tx_buf[1] == 0x86 && Serial.tx_buf[2] == 0x03);

    /* bad CRC: silently ignored */
    len = mk_frame(req, {PANEL_SYSTEM_ID, 0x03, 0x00, 0x00, 0x00, 0x01});
    req[len - 1] ^= 0xFF;
    CHECK(run_sys(p, req, len) == 0);

    /* wrong slave id: silently ignored */
    len = mk_frame(req, {0x10, 0x03, 0x00, 0x00, 0x00, 0x01});
    CHECK(run_sys(p, req, len) == 0);
    printf("test_system_commands done\n");
}

static void test_range_read_and_atomic_write() {
    memset(mock_eeprom, 0xFF, 256);
    TestPanel p;
    p.init_modbus();
    queue_clear();
    set_ms(20000);
    uint8_t req[64];

    /* contiguous 0x03 read of 0x0000..0x0006 (7 registers) */
    int len = mk_frame(req, {PANEL_SYSTEM_ID, 0x03, 0x00, 0x00, 0x00, 0x07});
    CHECK(run_sys(p, req, len) == 19);
    CHECK(Serial.tx_buf[2] == 14);
    CHECK(Serial.tx_buf[3] == 0x50 && Serial.tx_buf[4] == 0x01);   // MAGIC_VER
    CHECK(Serial.tx_buf[5] == 0x00 && Serial.tx_buf[6] == MAX_REQUESTS);
    /* 0x0002 ACTION reads back 0 */
    CHECK(Serial.tx_buf[7] == 0x00 && Serial.tx_buf[8] == 0x00);
    CHECK(Serial.tx_buf[9] == 0x00 && Serial.tx_buf[10] == PANEL_SYSTEM_ID);
    CHECK(Serial.tx_buf[11] == 0x13 && Serial.tx_buf[12] == 0x88); // max_speed 5000
    CHECK(tx_crc_ok());

    /* atomic 0x10: reg 0x0003 valid (panel 100), reg 0x0004 invalid (speed 0)
     * -> exception 0x03 and panel_id unchanged */
    uint8_t before = p.sys_cfg.panel_id;
    uint8_t body[] = {PANEL_SYSTEM_ID, 0x10, 0x00, 0x03, 0x00, 0x02, 0x04,
                      0x00, 0x64, 0x00, 0x00};
    len = mk_frame(req, body, 11);
    CHECK(run_sys(p, req, len) == 5);
    CHECK(Serial.tx_buf[1] == 0x90 && Serial.tx_buf[2] == 0x03);
    CHECK(p.sys_cfg.panel_id == before);            // no partial mutation
    printf("test_range_read_and_atomic_write done\n");
}

static void drain(TestPanel &p, uint8_t *out, int maxn) {
    int n = 0;
    while (!isempty() && n < maxn) out[n++] = pop();
    (void)p;
}

static void test_panel_stop_once() {
    memset(mock_eeprom, 0xFF, 256);
    TestPanel p;
    p.init_modbus();
    queue_clear();
    keys_idle();
    set_ms(1000);

    p.read_keypad();                       // settle key_timer
    push(LAYER_SET_SPEED);
    push(REEL_SET_SPEED);

    PIND |= (1 << PD2);                    // STOP pressed (active high)
    advance_ms(DEBOUNCE_TICKS + 10);
    p.read_keypad();
    uint8_t seq[8];
    drain(p, seq, 8);
    CHECK(seq[0] == STOP_ALL);             // pending flushed, one STOP_ALL
    CHECK(isempty());

    PIND &= ~(1 << PC3);                   // UP pressed while STOP held
    PINC = 0xFF & ~(1 << PC3);
    advance_ms(DEBOUNCE_TICKS + 10);
    p.read_keypad();
    CHECK(isempty());                      // still held: no repeats, keys ignored

    keys_idle();
    advance_ms(DEBOUNCE_TICKS + 10);
    p.read_keypad();
    CHECK(isempty());
    printf("test_panel_stop_once done\n");
}

static void test_layer_release_stopped() {
    memset(mock_eeprom, 0xFF, 256);
    TestPanel p;
    p.init_modbus();
    queue_clear();
    keys_idle();
    set_ms(5000);
    p.read_keypad();

    PINB &= ~(1 << PB1);                   // LEFT pressed (active low)
    advance_ms(DEBOUNCE_TICKS + 10);
    p.read_keypad();
    CHECK(pop() == LAYER_START_MAX_CCW);

    PINB |= (1 << PB1);                    // released while winch STOPPED
    advance_ms(DEBOUNCE_TICKS + 10);
    p.read_keypad();
    CHECK(pop() == LAYER_STOP_SET_SPEED);  // layer stopped
    CHECK(isempty());
    printf("test_layer_release_stopped done\n");
}

static void test_layer_reverse_values() {
    memset(mock_eeprom, 0xFF, 256);
    TestPanel p;
    p.init_modbus();
    queue_clear();
    keys_idle();
    set_ms(5000);
    p.read_keypad();

    PINC &= ~(1 << PC3);                   // UP pressed -> winch UP
    advance_ms(DEBOUNCE_TICKS + 10);
    p.read_keypad();
    CHECK(pop() == START_ALL_CW);

    PINC |= (1 << PC3);                    // UP released
    advance_ms(DEBOUNCE_TICKS + 10);
    p.read_keypad();
    CHECK(isempty());

    PINB &= ~(1 << PB1);                   // LEFT pressed
    advance_ms(DEBOUNCE_TICKS + 10);
    p.read_keypad();
    CHECK(pop() == LAYER_START_MAX_CCW);

    PINB |= (1 << PB1);                    // LEFT released while winch UP
    advance_ms(DEBOUNCE_TICKS + 10);
    p.read_keypad();
    CHECK(pop() == LAYER_STOP_SET_SPEED);
    CHECK(pop() == LAYER_REVERSE);
    /* LAYER_REVERSE must carry LAYER_START_MAX_CW.value0 (dir cw = 1) */
    CHECK(p.requests[LAYER_REVERSE].get_config().value0 ==
          p.requests[LAYER_START_MAX_CW].get_config().value0);
    CHECK(p.requests[LAYER_REVERSE].frame[4] == 0x00 &&
          p.requests[LAYER_REVERSE].frame[5] == 0x01);
    CHECK(isempty());

    /* stop the winch first */
    PIND |= (1 << PD2);                    // STOP pressed
    advance_ms(DEBOUNCE_TICKS + 10);
    p.read_keypad();
    CHECK(pop() == STOP_ALL);
    PIND &= ~(1 << PD2);                   // STOP released
    advance_ms(DEBOUNCE_TICKS + 10);
    p.read_keypad();

    /* DOWN + RIGHT release uses CCW value (=2) */
    PINC &= ~(1 << PC1);                   // DOWN pressed
    advance_ms(DEBOUNCE_TICKS + 10);
    p.read_keypad();
    CHECK(pop() == START_ALL_CCW);
    PINC |= (1 << PC1);
    advance_ms(DEBOUNCE_TICKS + 10);
    p.read_keypad();
    PIND &= ~(1 << PD6);                   // RIGHT pressed
    advance_ms(DEBOUNCE_TICKS + 10);
    p.read_keypad();
    CHECK(pop() == LAYER_START_MAX_CW);
    PIND |= (1 << PD6);                    // RIGHT released while winch DOWN
    advance_ms(DEBOUNCE_TICKS + 10);
    p.read_keypad();
    CHECK(pop() == LAYER_STOP_SET_SPEED);
    CHECK(pop() == LAYER_REVERSE);
    CHECK(p.requests[LAYER_REVERSE].get_config().value0 ==
          p.requests[LAYER_START_MAX_CCW].get_config().value0);
    CHECK(p.requests[LAYER_REVERSE].frame[5] == 0x02);
    printf("test_layer_reverse_values done\n");
}

static void test_broadcast_delay() {
    memset(mock_eeprom, 0xFF, 256);
    TestPanel p;
    p.init_modbus();
    queue_clear();
    keys_idle();
    set_ms(5000);

    push(STOP_ALL);                        // broadcast (id ALL = 0)
    push(REEL_SET_SPEED);
    Serial.tx_clear();
    p.modbus_automate();
    CHECK(Serial.tx_len == 8);             // STOP_ALL broadcast frame sent
    CHECK(Serial.tx_buf[0] == 0x00);

    advance_ms(BROADCAST_DELAY + 100);     // past turnaround
    p.modbus_automate();                   // state 2 -> 0
    advance_ms(T240 + 100);
    p.modbus_automate();                   // next command goes out
    CHECK(Serial.tx_len == 16);            // REEL_SET_SPEED frame appended
    CHECK(Serial.tx_buf[8] == REEL_ID && Serial.tx_buf[9] == 0x06);
    printf("test_broadcast_delay done\n");
}

static void test_potentiometer() {
    memset(mock_eeprom, 0xFF, 256);
    TestPanel p;
    p.init_modbus();
    queue_clear();
    keys_idle();
    set_ms(5000);
    p.read_keypad();

    mock_adc_value = 512;
    advance_ms(POT_POLL_INTERVAL + 10);
    p.read_potentiometer();
    uint16_t expect = (uint16_t)(((uint32_t)512 * 5000) / 1023); // 2502
    CHECK(p.requests[REEL_SET_SPEED].get_config().value0 == expect);
    CHECK(pop() == REEL_SET_SPEED);
    CHECK(pop() == LAYER_SET_SPEED);
    /* layer = scaled + K*reel = 2502 + 0.4*2502 = 3502 */
    CHECK(p.requests[LAYER_SET_SPEED].get_config().value0 ==
          (uint16_t)(expect + (uint16_t)(K * expect)));
    printf("test_potentiometer done\n");
}

int main() {
    Serial.auto_advance_time = true;
    test_crc16();
    test_queue();
    test_command_pack();
    test_eeprom();
    test_system_commands();
    test_range_read_and_atomic_write();
    test_panel_stop_once();
    test_layer_release_stopped();
    test_layer_reverse_values();
    test_broadcast_delay();
    test_potentiometer();
    printf("----\n%d checks, %d failures\n", checks, fails);
    return fails ? 1 : 0;
}
