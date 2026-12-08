"""Unit tests for gui/modbus_client.py, gui/project.py and gui/app.py helpers.

Run:  python3 -m unittest discover -s gui -v
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import modbus_client as mc
from modbus_client import (ModbusRTUClient, ModbusError,
                           ModbusExceptionResponse, CommandConfig,
                           SystemSettings, default_commands,
                           modbus_crc16, COMMAND_META,
                           SYS_REG_MAGIC_VER, SYS_REG_CMD_COUNT,
                           SYS_REG_ACTION, SYS_REG_PANEL_ID,
                           SYS_REG_MAX_SPEED, SYS_REG_BAUD_CODE,
                           SYS_REG_PARITY_CODE, SYS_REG_CMD_BASE,
                           SYS_REG_CMD_STRIDE, MAX_REQUESTS,
                           DEFAULT_PANEL_ID, EXPECTED_MAGIC_VER)
import project as pj
from project import ProjectConfig, ProjectError, save_project, load_project


# --------------------------------------------------------------------------
# In-memory simulated panel implementing the firmware register map
# --------------------------------------------------------------------------

class SimulatedPanel:
    """Serial-like transport emulating the panel's Modbus RTU slave."""

    def __init__(self, slave_id=DEFAULT_PANEL_ID):
        self.slave_id = slave_id
        self.rx = bytearray()          # pending response bytes for read()
        self.corrupt_crc = False       # test hook: break response CRC
        self.received = []             # raw request frames seen
        self._load_defaults()
        self.eeprom = None             # saved copy of regs

    # -- register map ------------------------------------------------------

    def _load_defaults(self):
        self.panel_id = self.slave_id
        self.max_speed = 5000
        self.baud_code = 0
        self.parity_code = 2
        self.cmds = default_commands()

    def _read_reg(self, addr):
        if addr == SYS_REG_MAGIC_VER:
            return EXPECTED_MAGIC_VER
        if addr == SYS_REG_CMD_COUNT:
            return MAX_REQUESTS
        if addr == SYS_REG_ACTION:
            return 0
        if addr == SYS_REG_PANEL_ID:
            return self.panel_id
        if addr == SYS_REG_MAX_SPEED:
            return self.max_speed
        if addr == SYS_REG_BAUD_CODE:
            return self.baud_code
        if addr == SYS_REG_PARITY_CODE:
            return self.parity_code
        if SYS_REG_CMD_BASE <= addr < \
                SYS_REG_CMD_BASE + MAX_REQUESTS * SYS_REG_CMD_STRIDE:
            rel = addr - SYS_REG_CMD_BASE
            idx, off = rel // SYS_REG_CMD_STRIDE, rel % SYS_REG_CMD_STRIDE
            if off > 5:
                raise KeyError(addr)
            return self.cmds[idx].to_registers()[off]
        raise KeyError(addr)

    def _validate_write(self, addr, val):
        """returns exception code 0/2/3 (no mutation)"""
        if addr == SYS_REG_ACTION:
            return 0 if val in (1, 2, 3) else 3
        if addr == SYS_REG_PANEL_ID:
            return 0 if 1 <= val <= 247 else 3
        if addr == SYS_REG_MAX_SPEED:
            return 0 if val >= 1 else 3
        if addr == SYS_REG_BAUD_CODE:
            return 0 if val <= 4 else 3
        if addr == SYS_REG_PARITY_CODE:
            return 0 if val <= 2 else 3
        if SYS_REG_CMD_BASE <= addr < \
                SYS_REG_CMD_BASE + MAX_REQUESTS * SYS_REG_CMD_STRIDE:
            off = (addr - SYS_REG_CMD_BASE) % SYS_REG_CMD_STRIDE
            if off == 0:
                return 0 if val <= 247 else 3
            if off == 1:
                return 0 if val in (0x06, 0x10) else 3
            if off == 3:
                return 0 if 1 <= val <= 2 else 3
            if off in (2, 4, 5):
                return 0
            return 2
        return 2

    def _write_reg(self, addr, val):
        if addr == SYS_REG_ACTION:
            if val == 1:    # save
                self.eeprom = (self.panel_id, self.max_speed,
                               self.baud_code, self.parity_code,
                               [CommandConfig(**c.to_dict())
                                for c in self.cmds])
            elif val == 2:  # load
                if self.eeprom is not None:
                    (self.panel_id, self.max_speed, self.baud_code,
                     self.parity_code, self.cmds) = self.eeprom
            elif val == 3:  # reset
                self._load_defaults()
                self.eeprom = None
            return
        if addr == SYS_REG_PANEL_ID:
            self.panel_id = val
        elif addr == SYS_REG_MAX_SPEED:
            self.max_speed = val
        elif addr == SYS_REG_BAUD_CODE:
            self.baud_code = val
        elif addr == SYS_REG_PARITY_CODE:
            self.parity_code = val
        else:
            rel = addr - SYS_REG_CMD_BASE
            idx, off = rel // SYS_REG_CMD_STRIDE, rel % SYS_REG_CMD_STRIDE
            c = self.cmds[idx]
            if off == 0:
                c.slave_id = val
            elif off == 1:
                c.func_code = val
            elif off == 2:
                c.reg_addr = val
            elif off == 3:
                c.reg_count = val
            elif off == 4:
                c.value0 = val
            elif off == 5:
                c.value1 = val

    # -- serial-like interface ---------------------------------------------

    def _respond(self, body: bytes):
        crc = modbus_crc16(body)
        if self.corrupt_crc:
            crc = bytes((crc[0] ^ 0xFF, crc[1]))
        self.rx += body + crc

    def _exception(self, req_id, func, code):
        self._respond(bytes((req_id, func | 0x80, code)))

    def write(self, data: bytes):
        self.received.append(bytes(data))
        req = bytes(data)
        if len(req) < 4:
            return len(data)
        req_id = req[0]
        if modbus_crc16(req[:-2]) != req[-2:] or req_id != self.panel_id:
            return len(data)   # silently ignored
        func = req[1]
        addr = (req[2] << 8) | req[3]
        qty = (req[4] << 8) | req[5]

        if func == 0x03:
            if not 1 <= qty <= 16:
                self._exception(req_id, func, 0x03)
            else:
                try:
                    vals = [self._read_reg(addr + i) for i in range(qty)]
                except KeyError:
                    self._exception(req_id, func, 0x02)
                else:
                    body = bytearray((req_id, 0x03, qty * 2))
                    for v in vals:
                        body += bytes((v >> 8, v & 0xFF))
                    self._respond(bytes(body))
        elif func == 0x06:
            code = self._validate_write(addr, qty)
            if code:
                self._exception(req_id, func, code)
            else:
                self._write_reg(addr, qty)
                self._respond(req[:6])       # echo
        elif func == 0x10:
            byte_count = req[6]
            if not (1 <= qty <= 16) or byte_count != qty * 2 \
                    or len(req) != 9 + byte_count:
                self._exception(req_id, func, 0x03)
            else:
                vals = [(req[7 + i * 2] << 8) | req[8 + i * 2]
                        for i in range(qty)]
                codes = [self._validate_write(addr + i, v)
                         for i, v in enumerate(vals)]
                err = next((c for c in codes if c), 0)
                if err:
                    self._exception(req_id, func, err)
                else:
                    for i, v in enumerate(vals):
                        self._write_reg(addr + i, v)
                    self._respond(bytes((req_id, 0x10, req[2], req[3],
                                         req[4], req[5])))
        else:
            self._exception(req_id, func, 0x01)
        return len(data)

    def read(self, n: int) -> bytes:
        out = bytes(self.rx[:n])
        del self.rx[:n]
        return out

    def flush(self):
        pass

    def close(self):
        pass


# --------------------------------------------------------------------------
# CRC / CommandConfig tests
# --------------------------------------------------------------------------

class TestCRC(unittest.TestCase):
    def test_vector_06(self):
        self.assertEqual(modbus_crc16(bytes.fromhex("01 03 00 00 00 02")),
                         bytes.fromhex("C4 0B"))

    def test_vector_10(self):
        data = bytes.fromhex("02 10 00 00 00 02 04 00 01 13 88")
        self.assertEqual(modbus_crc16(data), bytes.fromhex("A0 7D"))


class TestCommandConfig(unittest.TestCase):
    def test_build_frame_06(self):
        c = CommandConfig(0x02, 0x06, 0x0001, 1, 0x1234, 0)
        frame = c.build_frame()
        self.assertEqual(frame[:6],
                         bytes.fromhex("02 06 00 01 12 34"))
        self.assertEqual(len(frame), 8)
        self.assertEqual(modbus_crc16(frame[:-2]), frame[-2:])

    def test_build_frame_10_two_regs(self):
        c = CommandConfig(0x02, 0x10, 0x0000, 2, 0x0001, 5000)
        frame = c.build_frame()
        self.assertEqual(len(frame), 13)
        self.assertEqual(frame[:7], bytes.fromhex("02 10 00 00 00 02 04"))
        self.assertEqual(frame[7:11], bytes.fromhex("00 01 13 88"))
        self.assertEqual(modbus_crc16(frame[:-2]), frame[-2:])

    def test_build_frame_10_one_reg(self):
        c = CommandConfig(0x02, 0x10, 0x0005, 1, 0x00FF, 0)
        frame = c.build_frame()
        self.assertEqual(len(frame), 11)
        self.assertEqual(frame[4:7], bytes.fromhex("00 01 02"))

    def test_registers_roundtrip(self):
        c = CommandConfig(5, 0x10, 0x2001, 2, 100, 200)
        self.assertEqual(CommandConfig.from_registers(c.to_registers()), c)

    def test_dict_roundtrip(self):
        c = CommandConfig(5, 0x10, 0x2001, 2, 100, 200)
        self.assertEqual(CommandConfig.from_dict(c.to_dict()), c)

    def test_normalized(self):
        c = CommandConfig(1, 0x99, 0, 5, 0, 0).normalized()
        self.assertEqual((c.func_code, c.reg_count), (0x06, 1))


class TestDefaults(unittest.TestCase):
    def test_default_commands_match_firmware(self):
        cmds = default_commands()
        self.assertEqual(len(cmds), MAX_REQUESTS)
        self.assertEqual(cmds[0], CommandConfig(0, 0x06, 0, 1, 0, 0))
        self.assertEqual(cmds[1], CommandConfig(0, 0x06, 0, 1, 1, 0))
        self.assertEqual(cmds[3], CommandConfig(2, 0x10, 0, 2, 1, 5000))
        self.assertEqual(cmds[7], CommandConfig(1, 0x06, 1, 1, 0, 0))
        self.assertEqual([m[0] for m in COMMAND_META],
                         list(range(MAX_REQUESTS)))


# --------------------------------------------------------------------------
# Client vs simulated panel
# --------------------------------------------------------------------------

class TestClient(unittest.TestCase):
    def setUp(self):
        self.panel = SimulatedPanel()
        self.client = ModbusRTUClient(transport=self.panel)

    def test_is_connected(self):
        self.assertTrue(self.client.is_connected)
        self.client.disconnect()
        self.assertFalse(self.client.is_connected)

    def test_read_system_settings(self):
        s = self.client.read_system_settings(DEFAULT_PANEL_ID)
        self.assertEqual(s.magic_ver, EXPECTED_MAGIC_VER)
        self.assertEqual(s.cmd_count, MAX_REQUESTS)
        self.assertEqual(s.panel_id, DEFAULT_PANEL_ID)
        self.assertEqual(s.max_speed, 5000)
        self.assertEqual((s.baud_code, s.parity_code), (0, 2))

    def test_write_system_settings(self):
        self.client.write_system_settings(DEFAULT_PANEL_ID,
                                          panel_id=100, max_speed=3000,
                                          baud_code=4, parity_code=0)
        s = self.client.read_system_settings(100)
        self.assertEqual((s.panel_id, s.max_speed), (100, 3000))
        self.assertEqual((s.baud_code, s.parity_code), (4, 0))

    def test_read_all_commands(self):
        cmds = self.client.read_all_commands(DEFAULT_PANEL_ID)
        self.assertEqual(cmds, default_commands())

    def test_write_command(self):
        new = CommandConfig(0x01, 0x06, 0x2001, 1, 0x1234, 0)
        self.client.write_command(DEFAULT_PANEL_ID, 7, new)
        got = self.client.read_command(DEFAULT_PANEL_ID, 7)
        self.assertEqual(got, new)

    def test_write_all_commands(self):
        cmds = default_commands()
        cmds[7] = CommandConfig(0x01, 0x06, 0x2001, 1, 0x1234, 0)
        cmds[3].value0 = 0x0042
        self.client.write_all_commands(DEFAULT_PANEL_ID, cmds)
        self.assertEqual(self.client.read_all_commands(DEFAULT_PANEL_ID),
                         cmds)

    def test_save_load_reset_eeprom(self):
        # modify, save, modify again, load -> saved state returns
        self.client.write_command(DEFAULT_PANEL_ID, 0,
                                  CommandConfig(5, 0x06, 0x10, 1, 7, 0))
        self.client.save_to_eeprom(DEFAULT_PANEL_ID)
        self.client.write_command(DEFAULT_PANEL_ID, 0,
                                  CommandConfig(9, 0x06, 0x20, 1, 8, 0))
        self.client.load_from_eeprom(DEFAULT_PANEL_ID)
        self.assertEqual(
            self.client.read_command(DEFAULT_PANEL_ID, 0),
            CommandConfig(5, 0x06, 0x10, 1, 7, 0))
        self.client.reset_defaults(DEFAULT_PANEL_ID)
        self.assertEqual(self.client.read_all_commands(DEFAULT_PANEL_ID),
                         default_commands())

    def test_exception_illegal_function(self):
        # FC 0x05 is unsupported by the firmware
        frame = bytes((DEFAULT_PANEL_ID, 0x05, 0, 0, 0, 0))
        frame += modbus_crc16(frame)
        self.panel.write(frame)
        with self.assertRaises(ModbusExceptionResponse) as ctx:
            # manually drive _request path via a raw call
            head = self.panel.read(2)
            self.assertEqual(head[1] & 0x80, 0x80)
            raise ModbusExceptionResponse(head[1] & 0x7F,
                                          self.panel.read(3)[0])
        self.assertEqual(ctx.exception.exc_code, 0x01)

    def test_exception_illegal_address(self):
        with self.assertRaises(ModbusExceptionResponse) as ctx:
            self.client.write_single_register(DEFAULT_PANEL_ID, 0x0900, 0)
        self.assertEqual(ctx.exception.exc_code, 0x02)

    def test_exception_illegal_value(self):
        with self.assertRaises(ModbusExceptionResponse) as ctx:
            self.client.write_single_register(DEFAULT_PANEL_ID,
                                              SYS_REG_PANEL_ID, 0)
        self.assertEqual(ctx.exception.exc_code, 0x03)

    def test_bad_crc_raises_modbus_error(self):
        self.panel.corrupt_crc = True
        with self.assertRaises(ModbusError):
            self.client.read_system_settings(DEFAULT_PANEL_ID)

    def test_log_callback(self):
        events = []
        client = ModbusRTUClient(transport=self.panel,
                                 log_callback=lambda d, b: events.append(
                                     (d, bytes(b))))
        client.read_system_settings(DEFAULT_PANEL_ID)
        dirs = [d for d, _ in events]
        self.assertIn("TX", dirs)
        self.assertIn("RX", dirs)


# --------------------------------------------------------------------------
# Project save / load
# --------------------------------------------------------------------------

class TestProject(unittest.TestCase):
    def test_roundtrip(self):
        proj = ProjectConfig(name="rig A", notes="test notes")
        proj.connection = {"port": "COM4", "baudrate": 38400,
                           "parity": "8E1", "panel_id": 42, "timeout": 2.5}
        proj.system_settings = {"panel_id": 42, "max_speed": 3000,
                                "baud_code": 2, "parity_code": 1}
        cmds = default_commands()
        cmds[7] = CommandConfig(1, 0x06, 0x2001, 1, 0x1234, 0)
        proj.commands = cmds

        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "proj.json")
            save_project(path, proj)
            back = load_project(path)

        self.assertEqual(back.name, "rig A")
        self.assertEqual(back.notes, "test notes")
        self.assertEqual(back.connection["port"], "COM4")
        self.assertEqual(back.connection["baudrate"], 38400)
        self.assertEqual(back.connection["panel_id"], 42)
        self.assertEqual(back.connection["timeout"], 2.5)
        self.assertEqual(back.system_settings["max_speed"], 3000)
        self.assertEqual(back.system_settings["parity_code"], 1)
        self.assertEqual(back.commands, cmds)
        # index/key preserved
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "p.json")
            save_project(path, proj)
            with open(path) as f:
                raw = json.load(f)
        self.assertEqual(raw["commands"][7]["index"], 7)
        self.assertEqual(raw["commands"][7]["key"], "REEL_SET_SPEED")

    def test_bad_version(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "bad.json")
            with open(path, "w") as f:
                json.dump({"project_version": 99, "commands": []}, f)
            with self.assertRaises(ProjectError):
                load_project(path)

    def test_wrong_command_count(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "bad.json")
            with open(path, "w") as f:
                json.dump({"project_version": 1, "commands": []}, f)
            with self.assertRaises(ProjectError):
                load_project(path)

    def test_invalid_json(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "bad.json")
            with open(path, "w") as f:
                f.write("{not json")
            with self.assertRaises(ProjectError):
                load_project(path)


# --------------------------------------------------------------------------
# GUI smoke tests (no display needed)
# --------------------------------------------------------------------------

_QAPP = None


def make_qapp():
    global _QAPP
    if not os.environ.get("DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication
    if QApplication.instance() is None:
        _QAPP = QApplication([])   # keep a reference alive
        _QAPP.setStyle("Fusion")
        import app as _appmod
        _QAPP.setStyleSheet(_appmod.STYLE)
    return QApplication.instance()


def make_panel_app():
    make_qapp()
    import app
    return app.PanelApp()


class TestAppSmoke(unittest.TestCase):
    def test_app_imports(self):
        import app
        self.assertTrue(hasattr(app, "main"))
        self.assertTrue(hasattr(app, "PanelApp"))
        self.assertTrue(hasattr(app, "ConnectionDialog"))
        self.assertEqual(app.FC1_INDICES, [0, 1, 2, 7])
        self.assertEqual(app.FC2_INDICES, [3, 4, 5, 6, 8])

    def test_parse_uint16(self):
        import app
        self.assertEqual(app.parse_uint16("0x2000"), 0x2000)
        self.assertEqual(app.parse_uint16("0XAB"), 0xAB)
        self.assertEqual(app.parse_uint16("5000"), 5000)
        self.assertEqual(app.parse_uint16(" 42 "), 42)
        with self.assertRaises(ValueError):
            app.parse_uint16("65536")
        with self.assertRaises(ValueError):
            app.parse_uint16("")
        with self.assertRaises(ValueError):
            app.parse_uint16("xyz")

    def test_panel_app_grouped_tables(self):
        import app as appmod
        a = make_panel_app()
        self.assertEqual(a.fc1_table.rowCount(), len(appmod.FC1_INDICES))
        self.assertEqual(a.fc2_table.rowCount(), len(appmod.FC2_INDICES))
        # FC1 table contains REEL commands
        keys = [a.fc1_table.item(r, 1).text()
                for r in range(a.fc1_table.rowCount())]
        self.assertEqual(keys, ["STOP_ALL", "START_ALL_CW",
                                "START_ALL_CCW", "REEL_SET_SPEED"])
        keys2 = [a.fc2_table.item(r, 1).text()
                 for r in range(a.fc2_table.rowCount())]
        self.assertEqual(keys2, ["LAYER_START_MAX_CW", "LAYER_START_MAX_CCW",
                                 "LAYER_STOP_SET_SPEED", "LAYER_SET_SPEED",
                                 "LAYER_REVERSE"])
        a.close()

    def test_in_cell_edit_value0(self):
        a = make_panel_app()
        # REEL_SET_SPEED (row 3 in FC1) -> Value 0 column (7)
        old_frame = a.fc1_table.item(3, 9).text()
        a.fc1_table.item(3, 7).setText("0x0BB8")   # 3000
        self.assertEqual(a.commands[7].value0, 3000)
        self.assertEqual(a.fc1_table.item(3, 7).text(), "0x0BB8")
        self.assertNotEqual(a.fc1_table.item(3, 9).text(), old_frame)
        a.close()

    def test_in_cell_edit_reg_addr_and_slave(self):
        a = make_panel_app()
        a.fc1_table.item(3, 5).setText("0x2001")
        self.assertEqual(a.commands[7].reg_addr, 0x2001)
        a.fc1_table.item(3, 3).setText("5")
        self.assertEqual(a.commands[7].slave_id, 5)
        a.close()

    def test_in_cell_func_and_count_combos(self):
        a = make_panel_app()
        fcb = a.fc1_table.cellWidget(3, 4)
        ccb = a.fc1_table.cellWidget(3, 6)
        self.assertIsNotNone(fcb)
        # default is 0x06 -> count locked to "1" and disabled
        self.assertFalse(ccb.isEnabled())
        self.assertEqual(ccb.currentText(), "1")
        fcb.setCurrentText("0x10")
        self.assertEqual(a.commands[7].func_code, 0x10)
        self.assertTrue(ccb.isEnabled())
        # value1 cell becomes editable only after count=2
        self.assertEqual(a.fc1_table.item(3, 8).text(), "-")
        ccb.setCurrentText("2")
        self.assertEqual(a.commands[7].reg_count, 2)
        self.assertNotEqual(a.fc1_table.item(3, 8).text(), "-")
        # now edit value 1
        a.fc1_table.item(3, 8).setText("0x0100")
        self.assertEqual(a.commands[7].value1, 0x0100)
        # frame shows 0x10 write of 2 registers
        self.assertIn("10", a.fc1_table.item(3, 9).text())
        # switch back to 0x06 locks count and mutes value1
        fcb.setCurrentText("0x06")
        self.assertEqual(a.commands[7].reg_count, 1)
        self.assertFalse(ccb.isEnabled())
        self.assertEqual(a.fc1_table.item(3, 8).text(), "-")
        a.close()

    def test_in_cell_invalid_value_reverts(self):
        from unittest.mock import patch
        a = make_panel_app()
        old = a.commands[7].reg_addr
        with patch("app.QMessageBox.warning"):
            a.fc1_table.item(3, 5).setText("not_hex")
        self.assertEqual(a.commands[7].reg_addr, old)
        self.assertEqual(a.fc1_table.item(3, 5).text(),
                         f"0x{old:04X}")
        a.close()

    def test_in_cell_slave_out_of_range_reverts(self):
        from unittest.mock import patch
        a = make_panel_app()
        old = a.commands[7].slave_id
        with patch("app.QMessageBox.warning"):
            a.fc1_table.item(3, 3).setText("300")
        self.assertEqual(a.commands[7].slave_id, old)
        self.assertEqual(a.fc1_table.item(3, 3).text(), str(old))
        a.close()

    def test_log_toggle(self):
        a = make_panel_app()
        self.assertFalse(a.log_box.isVisibleTo(a))
        a.log_toggle_btn.setChecked(True)
        self.assertTrue(a.log_box.isVisibleTo(a))
        a.log_toggle_btn.setChecked(False)
        self.assertFalse(a.log_box.isVisibleTo(a))
        a.close()

    def test_apply_group_slave_id_fc2(self):
        a = make_panel_app()
        a.apply_group_slave_id([3, 4, 5, 6, 8], 9)
        for i in (3, 4, 5, 6, 8):
            self.assertEqual(a.commands[i].slave_id, 9)
        # FC1 untouched
        self.assertEqual(a.commands[7].slave_id, 1)
        a.close()


if __name__ == "__main__":
    unittest.main()
