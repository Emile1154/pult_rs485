"""Unit tests for gui/monitor.py and the Testing tab rendering.

Run:  python3 -m unittest discover -s gui -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from modbus_client import (CommandConfig, modbus_crc16, default_commands,
                           MAX_REQUESTS)
from monitor import (PultMonitor, ModbusStreamParser, PultState,
                     DecodedEvent, build_vfd_ack, frame_hex)


def mk(body: bytes) -> bytes:
    return bytes(body) + modbus_crc16(bytes(body))


FRAME_06 = mk(bytes.fromhex("02 06 00 01 12 34"))           # write single
FRAME_10 = mk(bytes.fromhex("02 10 00 00 00 02 04 00 01 13 88"))


class TestStreamParser(unittest.TestCase):
    def setUp(self):
        self.p = ModbusStreamParser()

    def test_single_06(self):
        frames = self.p.feed(FRAME_06)
        self.assertEqual(frames, [FRAME_06])

    def test_single_10(self):
        frames = self.p.feed(FRAME_10)
        self.assertEqual(frames, [FRAME_10])

    def test_concatenated(self):
        stream = FRAME_06 + FRAME_10 + FRAME_06
        self.assertEqual(self.p.feed(stream),
                         [FRAME_06, FRAME_10, FRAME_06])

    def test_split_feed(self):
        self.assertEqual(self.p.feed(FRAME_06[:3]), [])
        self.assertEqual(self.p.feed(FRAME_06[3:]), [FRAME_06])

    def test_noise_resync(self):
        noise = bytes.fromhex("AA 55 00 11")
        frames = self.p.feed(noise + FRAME_06)
        self.assertEqual(frames, [FRAME_06])

    def test_bad_crc_resync(self):
        bad = bytearray(FRAME_06)
        bad[-1] ^= 0xFF
        frames = self.p.feed(bytes(bad) + FRAME_06)
        self.assertGreaterEqual(self.p.crc_errors, 1)
        self.assertEqual(frames, [FRAME_06])

    def test_buffer_cap(self):
        self.p.feed(b"\xAA" * 500)
        self.assertLessEqual(len(self.p.buf), ModbusStreamParser.MAX_BUF)


class TestFeedEvents(unittest.TestCase):
    def setUp(self):
        self.p = ModbusStreamParser()

    def test_frame_event(self):
        evts = self.p.feed_events(FRAME_06)
        self.assertEqual(evts, [("frame", FRAME_06)])

    def test_noise_event_batched(self):
        noise = bytes.fromhex("AA 55 00 11")
        evts = self.p.feed_events(noise + FRAME_06)
        self.assertEqual(evts, [("noise", noise), ("frame", FRAME_06)])

    def test_crc_error_event(self):
        bad = bytearray(FRAME_06)
        bad[-1] ^= 0xFF
        evts = self.p.feed_events(bytes(bad) + FRAME_06)
        kinds = [k for k, _ in evts]
        self.assertIn("crc_error", kinds)
        crc_ev = next(d for k, d in evts if k == "crc_error")
        self.assertEqual(crc_ev, bytes(bad))
        self.assertGreaterEqual(self.p.crc_errors, 1)
        # the valid trailing frame still resyncs
        self.assertEqual(evts[-1], ("frame", FRAME_06))

    def test_flush_incomplete(self):
        self.assertIsNone(self.p.flush_incomplete())
        self.p.feed(FRAME_06[:5])            # truncated, waits for more
        stale = self.p.flush_incomplete()
        self.assertEqual(stale, FRAME_06[:5])
        self.assertEqual(len(self.p.buf), 0)
        self.assertEqual(self.p.crc_errors, 1)
        self.assertIsNone(self.p.flush_incomplete())


class TestProcessCorrupted(unittest.TestCase):
    def setUp(self):
        self.cmds = default_commands()
        self.mon = PultMonitor(self.cmds, max_speed=5000)
        # give the monitor a non-default state to prove it is untouched
        self.mon.process_frame(self.cmds[1].build_frame())
        self.mon.process_frame(
            CommandConfig(1, 0x06, 0x0001, 1, 2500, 0).build_frame())

    def test_crc_error_reason(self):
        bad = bytearray(self.cmds[6].build_frame())
        bad[-1] ^= 0xFF
        raw = bytes(bad)
        ev = self.mon.process_corrupted(raw, "CRC_ERROR")
        self.assertEqual(ev.cmd_key, "CRC_ERROR")
        exp = modbus_crc16(raw[:-2])
        self.assertEqual(
            ev.summary,
            f"Bad CRC (got {frame_hex(raw[-2:])}, "
            f"exp {frame_hex(exp)})")
        self.assertIsNone(ev.cmd_index)
        self.assertEqual(ev.raw_frame, raw)
        s = ev.state_snapshot
        self.assertEqual((s.winch_state, s.layer_dir), ("UP", "RIGHT"))
        self.assertEqual(s.reel_speed, 2500)
        self.assertEqual(s.last_command, "CRC_ERROR")

    def test_corrupted_reason(self):
        raw = bytes.fromhex("AA 55 00")
        ev = self.mon.process_corrupted(raw, "CORRUPTED")
        self.assertEqual(ev.cmd_key, "CORRUPTED")
        self.assertIn("3 B", ev.summary)
        s = ev.state_snapshot
        self.assertEqual((s.winch_state, s.layer_dir), ("UP", "RIGHT"))
        self.assertEqual(s.reel_speed, 2500)

    def test_custom_reason_and_state_untouched(self):
        hist_len = len(self.mon.history)
        ev = self.mon.process_corrupted(b"\x01\x02", "CORRUPTED",
                                        "Unrecognized bytes (2 B)")
        self.assertEqual(ev.summary, "Unrecognized bytes (2 B)")
        # state fields unchanged, no history entry appended
        s = self.mon.state
        self.assertEqual((s.winch_state, s.layer_dir), ("UP", "RIGHT"))
        self.assertEqual(s.reel_speed, 2500)
        self.assertEqual(len(self.mon.history), hist_len)


class TestBuildAck(unittest.TestCase):
    def test_broadcast_no_ack(self):
        bcast = mk(bytes.fromhex("00 06 00 00 00 01"))
        self.assertIsNone(build_vfd_ack(bcast))

    def test_06_echo(self):
        self.assertEqual(build_vfd_ack(FRAME_06), FRAME_06)

    def test_10_ack(self):
        ack = build_vfd_ack(FRAME_10)
        self.assertEqual(len(ack), 8)
        self.assertEqual(ack[:6], FRAME_10[:6])
        self.assertEqual(modbus_crc16(ack[:6]), ack[6:8])

    def test_unknown_func(self):
        f = mk(bytes.fromhex("02 03 00 00 00 02"))
        self.assertIsNone(build_vfd_ack(f))


class TestPultMonitorDefaults(unittest.TestCase):
    def setUp(self):
        self.cmds = default_commands()
        self.mon = PultMonitor(self.cmds, max_speed=5000)

    def _send(self, cmd: CommandConfig):
        return self.mon.process_frame(cmd.build_frame())

    def test_full_sequence(self):
        # UP
        ev = self._send(self.cmds[1])
        s = ev.state_snapshot
        self.assertEqual((ev.cmd_index, ev.cmd_key), (1, "START_ALL_CW"))
        self.assertEqual((s.winch_state, s.layer_dir), ("UP", "RIGHT"))

        # reel speed 2500
        ev = self._send(CommandConfig(1, 0x06, 0x0001, 1, 2500, 0))
        self.assertEqual(ev.cmd_index, 7)
        self.assertEqual(ev.state_snapshot.reel_speed, 2500)
        self.assertIn("2500", ev.summary)

        # layer speed 1800
        ev = self._send(CommandConfig(2, 0x06, 0x0001, 1, 1800, 0))
        self.assertEqual(ev.cmd_index, 6)
        self.assertEqual(ev.state_snapshot.layer_speed, 1800)
        self.assertFalse(ev.state_snapshot.layer_max_override)

        # RIGHT at max speed (0x10, value0=1 dir, value1=5000)
        ev = self._send(self.cmds[3])
        self.assertEqual(ev.cmd_index, 3)
        s = ev.state_snapshot
        self.assertTrue(s.layer_max_override)
        self.assertEqual((s.layer_dir, s.layer_speed), ("RIGHT", 5000))

        # LAYER_STOP_SET_SPEED with speed 1800 in value1
        ev = self._send(CommandConfig(2, 0x10, 0x0000, 2, 0, 1800))
        self.assertEqual(ev.cmd_index, 5)
        s = ev.state_snapshot
        self.assertEqual((s.layer_dir, s.layer_speed), ("STOP", 1800))
        self.assertFalse(s.layer_max_override)

        # LAYER_REVERSE with configured CW value (1) -> RIGHT
        ev = self._send(CommandConfig(2, 0x06, 0x0000, 1,
                                      self.cmds[3].value0, 0))
        self.assertEqual(ev.cmd_index, 8)
        self.assertEqual(ev.state_snapshot.layer_dir, "RIGHT")
        self.assertIn("RIGHT", ev.summary)

        # LAYER_REVERSE with CCW value (2) -> LEFT
        ev = self._send(CommandConfig(2, 0x06, 0x0000, 1,
                                      self.cmds[4].value0, 0))
        self.assertEqual(ev.state_snapshot.layer_dir, "LEFT")

        # STOP_ALL broadcast (slave 0) resets everything
        ev = self._send(self.cmds[0])
        s = ev.state_snapshot
        self.assertEqual((s.winch_state, s.layer_dir), ("STOP", "STOP"))
        self.assertFalse(s.layer_max_override)

        # history recorded every frame
        self.assertEqual(len(self.mon.history), 8)
        self.assertEqual(self.mon.state.rx_count, 8)

    def test_down_sequence(self):
        ev = self._send(self.cmds[2])
        s = ev.state_snapshot
        self.assertEqual((s.winch_state, s.layer_dir), ("DOWN", "LEFT"))

        ev = self._send(self.cmds[4])     # LAYER_START_MAX_CCW
        s = ev.state_snapshot
        self.assertTrue(s.layer_max_override)
        self.assertEqual((s.layer_dir, s.layer_speed), ("LEFT", 5000))

    def test_unknown_frame(self):
        frame = mk(bytes.fromhex("09 06 00 00 00 01"))   # unmatched slave/addr
        ev = self.mon.process_frame(frame)
        self.assertIsNone(ev.cmd_index)
        self.assertEqual(ev.cmd_key, "UNKNOWN")
        self.assertEqual(self.mon.state.winch_state, "STOP")

    def test_static_exact_match_required(self):
        # same id/func/addr as START_ALL_CW but wrong value0 -> no static match
        frame = mk(bytes.fromhex("00 06 00 00 00 07"))
        ev = self.mon.process_frame(frame)
        self.assertIsNone(ev.cmd_index)

    def test_layer_max_ccw_matches_any_speed(self):
        frame = mk(bytes.fromhex("02 10 00 00 00 02 04 00 02 13 88"))
        ev = self.mon.process_frame(frame)
        self.assertEqual((ev.cmd_index, ev.cmd_key),
                         (4, "LAYER_START_MAX_CCW"))
        self.assertEqual(ev.state_snapshot.layer_dir, "LEFT")
        self.assertTrue(ev.state_snapshot.layer_max_override)
        self.assertEqual(ev.state_snapshot.layer_speed, 0x1388)

    def test_layer_max_cw_matches_any_speed(self):
        frame = mk(bytes.fromhex("02 10 00 00 00 02 04 00 01 00 64"))
        ev = self.mon.process_frame(frame)
        self.assertEqual((ev.cmd_index, ev.cmd_key),
                         (3, "LAYER_START_MAX_CW"))
        self.assertEqual(ev.state_snapshot.layer_dir, "RIGHT")
        self.assertEqual(ev.state_snapshot.layer_speed, 0x0064)

    def test_layer_stop_matches_any_speed(self):
        frame = mk(bytes.fromhex("02 10 00 00 00 02 04 00 00 07 D0"))
        ev = self.mon.process_frame(frame)
        self.assertEqual((ev.cmd_index, ev.cmd_key),
                         (5, "LAYER_STOP_SET_SPEED"))
        self.assertEqual(ev.state_snapshot.layer_dir, "STOP")
        self.assertEqual(ev.state_snapshot.layer_speed, 0x07D0)

    def test_unknown_command_word_is_unknown(self):
        frame = mk(bytes.fromhex("02 10 00 00 00 02 04 00 05 13 88"))
        ev = self.mon.process_frame(frame)
        self.assertIsNone(ev.cmd_index)
        self.assertEqual(ev.cmd_key, "UNKNOWN")


class TestPultMonitorCustomVFD(unittest.TestCase):
    def test_custom_mapping(self):
        cmds = default_commands()
        # Delta-style VFD: reel speed at slave 5, reg 0x2001
        cmds[7] = CommandConfig(5, 0x06, 0x2001, 1, 0, 0)
        # layer direction reg 0x2000, CW value 0x12
        cmds[3] = CommandConfig(5, 0x10, 0x2000, 2, 0x12, 4000)
        cmds[4] = CommandConfig(5, 0x10, 0x2000, 2, 0x21, 4000)
        cmds[8] = CommandConfig(5, 0x06, 0x2000, 1, 0, 0)
        mon = PultMonitor(cmds, max_speed=4000)

        ev = mon.process_frame(
            CommandConfig(5, 0x06, 0x2001, 1, 3000, 0).build_frame())
        self.assertEqual(ev.cmd_index, 7)
        self.assertEqual(ev.state_snapshot.reel_speed, 3000)

        ev = mon.process_frame(cmds[3].build_frame())
        self.assertEqual(ev.cmd_index, 3)
        s = ev.state_snapshot
        self.assertEqual((s.layer_dir, s.layer_speed), ("RIGHT", 4000))

        # old default mapping no longer matches
        ev = mon.process_frame(
            CommandConfig(1, 0x06, 0x0001, 1, 100, 0).build_frame())
        self.assertIsNone(ev.cmd_index)

        # reverse uses the custom CW value (0x12)
        ev = mon.process_frame(
            CommandConfig(5, 0x06, 0x2000, 1, 0x12, 0).build_frame())
        self.assertEqual(ev.cmd_index, 8)
        self.assertEqual(ev.state_snapshot.layer_dir, "RIGHT")

    def test_update_config(self):
        cmds = default_commands()
        mon = PultMonitor(cmds, 5000)
        cmds[7] = CommandConfig(9, 0x06, 0x3000, 1, 0, 0)
        mon.update_config(cmds, 6000)
        self.assertEqual(mon.state.max_speed, 6000)
        ev = mon.process_frame(
            CommandConfig(9, 0x06, 0x3000, 1, 1234, 0).build_frame())
        self.assertEqual((ev.cmd_index, ev.state_snapshot.reel_speed),
                         (7, 1234))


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


class TestMonitorGui(unittest.TestCase):
    def _make_app(self):
        make_qapp()
        import app
        return app.PanelApp()

    def test_render_event_populates_ui(self):
        a = self._make_app()
        cmds = default_commands()
        ev = a.monitor.process_frame(cmds[1].build_frame())   # START_ALL_CW
        a._render_event(ev)
        self.assertEqual(a.evt_table.rowCount(), 1)
        self.assertEqual(a.evt_table.item(0, 1).text(), "START_ALL_CW")
        self.assertIsNotNone(a.state_widget)
        self.assertIsNotNone(a.timeline_widget)
        a._update_mon_stats()
        self.assertIn("RX: 1", a.mon_stats.text())
        a.reset_monitor()
        # journal preserved; only live state/stats reset
        self.assertEqual(a.evt_table.rowCount(), 1)
        self.assertEqual(len(a.event_history), 1)
        self.assertEqual(a.monitor.state.winch_state, "STOP")
        self.assertIn("RX: 0", a.mon_stats.text())
        a.close()

    def test_render_corrupted_and_unknown_rows(self):
        a = self._make_app()
        # UNKNOWN row (valid CRC, unmatched command)
        unk = mk(bytes.fromhex("09 06 00 00 00 01"))
        a._render_event(a.monitor.process_frame(unk))
        # CRC_ERROR row
        ev_crc = a.monitor.process_corrupted(b"\x01\x06\x00\x00\x9A\x9B",
                                             "CRC_ERROR")
        a._render_event(ev_crc)
        # CORRUPTED (noise) row
        ev_cor = a.monitor.process_corrupted(b"\xAA\x55",
                                             "CORRUPTED",
                                             "Unrecognized bytes (2 B)")
        a._render_event(ev_cor)
        self.assertEqual(a.evt_table.rowCount(), 3)
        self.assertEqual(a.evt_table.item(0, 1).text(), "UNKNOWN")
        self.assertEqual(a.evt_table.item(1, 1).text(), "CRC_ERROR")
        self.assertEqual(a.evt_table.item(2, 1).text(), "CORRUPTED")
        unk_bg = a.evt_table.item(0, 0).background().color().name()
        crc_bg = a.evt_table.item(1, 0).background().color().name()
        cor_bg = a.evt_table.item(2, 0).background().color().name()
        self.assertEqual(unk_bg, "#fcf3cf")
        self.assertEqual(crc_bg, "#f5b7b1")
        self.assertEqual(cor_bg, "#f5b7b1")
        a.close()

    def test_events_window_live_sync(self):
        a = self._make_app()
        cmds = a.commands
        # pre-existing event before window opens
        ev0 = a.monitor.process_frame(cmds[1].build_frame())
        a._render_event(ev0)
        a.show_events_window()
        self.assertIsNotNone(a.events_window)
        self.assertEqual(a.events_window.windowTitle(), "Decoded Events")
        # pre-existing history loaded
        self.assertEqual(a.events_window.table.rowCount(), 1)
        # live event syncs to both tables
        ev1 = a.monitor.process_corrupted(b"\xAA\x55", "CORRUPTED")
        a._render_event(ev1)
        ev2 = a.monitor.process_frame(
            mk(bytes.fromhex("09 06 00 00 00 01")))
        a._render_event(ev2)
        self.assertEqual(a.evt_table.rowCount(), 3)
        self.assertEqual(a.events_window.table.rowCount(), 3)
        self.assertEqual(a.events_window.table.item(1, 1).text(),
                         "CORRUPTED")
        self.assertEqual(a.events_window.table.item(2, 1).text(),
                         "UNKNOWN")
        self.assertIn("3", a.events_window.count_lbl.text())
        # Reset State preserves the whole event journal everywhere
        a.reset_monitor()
        self.assertEqual(a.evt_table.rowCount(), 3)
        self.assertEqual(a.events_window.table.rowCount(), 3)
        self.assertEqual(len(a.event_history), 3)
        self.assertIn("3", a.events_window.count_lbl.text())
        # but live state + timeline are reset
        s = a.monitor.state
        self.assertEqual((s.winch_state, s.layer_dir,
                          s.reel_speed, s.layer_speed),
                         ("STOP", "STOP", 0, 0))
        self.assertEqual(len(a.monitor.history), 0)
        a.events_window.close()
        a.events_window = None
        a.close()

    def _fill_mixed_events(self, a):
        cmds = a.commands
        a._render_event(a.monitor.process_frame(cmds[1].build_frame()))
        a._render_event(a.monitor.process_frame(
            CommandConfig(1, 0x06, 0x0001, 1, 2500, 0).build_frame()))
        a._render_event(a.monitor.process_corrupted(
            b"\x01\x06\x00\x00\x9A\x9B", "CRC_ERROR"))
        a._render_event(a.monitor.process_frame(
            mk(bytes.fromhex("09 06 00 00 00 01"))))

    def _hidden(self, table):
        return [table.isRowHidden(r) for r in range(table.rowCount())]

    def test_tab_event_search_and_type_filter(self):
        a = self._make_app()
        self._fill_mixed_events(a)
        t = a.evt_table
        self.assertEqual(t.rowCount(), 4)

        # search by command name
        a.tab_search_edit.setText("REEL")
        self.assertEqual(self._hidden(t), [True, False, True, True])
        self.assertIn("1 / 4", a.tab_evt_count.text())
        # search by hex bytes
        a.tab_search_edit.setText("09 C4")
        self.assertEqual(self._hidden(t), [True, False, True, True])
        a.tab_search_edit.setText("")
        self.assertEqual(self._hidden(t), [False] * 4)

        # type filters
        a.tab_type_filter.setCurrentText("Errors (CRC/Corrupted)")
        self.assertEqual(self._hidden(t), [True, True, False, True])
        a.tab_type_filter.setCurrentText("Unknown")
        self.assertEqual(self._hidden(t), [True, True, True, False])
        a.tab_type_filter.setCurrentText("Valid Commands")
        self.assertEqual(self._hidden(t), [False, False, True, True])
        a.tab_type_filter.setCurrentText("All")
        self.assertEqual(self._hidden(t), [False] * 4)
        a.close()

    def test_tab_filter_applies_to_new_events(self):
        a = self._make_app()
        self._fill_mixed_events(a)
        t = a.evt_table
        a.tab_type_filter.setCurrentText("Errors (CRC/Corrupted)")
        # new matching event stays visible
        a._render_event(a.monitor.process_corrupted(
            b"\xAA\x55", "CORRUPTED"))
        self.assertFalse(t.isRowHidden(4))
        # new non-matching event is hidden
        a._render_event(a.monitor.process_frame(
            a.commands[0].build_frame()))
        self.assertTrue(t.isRowHidden(5))
        # clearing filter restores all
        a.tab_type_filter.setCurrentText("All")
        self.assertEqual(self._hidden(t), [False] * 6)
        a.close()

    def test_tab_hide_broken_checkbox(self):
        a = self._make_app()
        self._fill_mixed_events(a)
        t = a.evt_table
        a.tab_hide_broken_cb.setChecked(True)
        # CRC_ERROR row hidden; valid + UNKNOWN still visible
        self.assertEqual(self._hidden(t), [False, False, True, False])
        # newly arriving broken event hidden too
        a._render_event(a.monitor.process_corrupted(
            b"\xAA\x55", "CORRUPTED"))
        self.assertTrue(t.isRowHidden(4))
        a.tab_hide_broken_cb.setChecked(False)
        self.assertEqual(self._hidden(t), [False] * 5)
        a.close()

    def test_events_window_search_filter_and_hide_broken(self):
        a = self._make_app()
        self._fill_mixed_events(a)
        a.show_events_window()
        w = a.events_window
        t = w.table
        self.assertEqual(t.rowCount(), 4)

        w.search_edit.setText("REEL")
        self.assertEqual(self._hidden(t), [True, False, True, True])
        w.search_edit.setText("")
        w.type_filter.setCurrentText("Errors (CRC/Corrupted)")
        self.assertEqual(self._hidden(t), [True, True, False, True])
        self.assertIn("1 / 4", w.count_lbl.text())
        w.type_filter.setCurrentText("All")

        w.hide_broken_cb.setChecked(True)
        self.assertEqual(self._hidden(t), [False, False, True, False])
        a._render_event(a.monitor.process_corrupted(
            b"\xAA\x55", "CORRUPTED"))
        self.assertTrue(t.isRowHidden(4))
        w.hide_broken_cb.setChecked(False)
        self.assertEqual(self._hidden(t), [False] * 5)
        a.events_window.close()
        a.events_window = None
        a.close()

    def test_sync_monitor_config(self):
        a = self._make_app()
        a.commands[7] = CommandConfig(9, 0x06, 0x3000, 1, 0, 0)
        a._sync_monitor_config()
        self.assertEqual(a.monitor.commands[7].reg_addr, 0x3000)
        a.close()


if __name__ == "__main__":
    unittest.main()
