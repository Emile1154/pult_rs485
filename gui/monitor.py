"""Live RS485 monitor: stream parser, command matcher, state tracker and
virtual-VFD ACK generator for the carotage panel.

Pure Python, no Tk - fully unit-testable.
"""

import time
import copy
from collections import deque
from dataclasses import dataclass, field

try:
    from .modbus_client import CommandConfig, modbus_crc16, COMMAND_META, \
        MAX_REQUESTS, DEFAULT_MAX_SPEED
except ImportError:  # standalone script usage
    import sys, os
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from modbus_client import CommandConfig, modbus_crc16, COMMAND_META, \
        MAX_REQUESTS, DEFAULT_MAX_SPEED

# command indexes (must match settings.h)
STOP_ALL, START_ALL_CW, START_ALL_CCW = 0, 1, 2
LAYER_START_MAX_CW, LAYER_START_MAX_CCW = 3, 4
LAYER_STOP_SET_SPEED, LAYER_SET_SPEED = 5, 6
REEL_SET_SPEED, LAYER_REVERSE = 7, 8

# static commands match on (slave, func, addr, cnt) + the command word
# (register 0 = direction/stop code); register 1 (speed) is NOT checked
_STATIC_CMDS = {STOP_ALL, START_ALL_CW, START_ALL_CCW,
                LAYER_START_MAX_CW, LAYER_START_MAX_CCW,
                LAYER_STOP_SET_SPEED}
_DYNAMIC_CMDS = {LAYER_SET_SPEED, REEL_SET_SPEED, LAYER_REVERSE}

_KNOWN_FUNCS = (0x03, 0x06, 0x10)


@dataclass
class PultState:
    winch_state: str = "STOP"          # "STOP" | "UP" | "DOWN"
    layer_dir: str = "STOP"            # "STOP" | "LEFT" | "RIGHT"
    layer_max_override: bool = False
    reel_speed: int = 0
    layer_speed: int = 0
    max_speed: int = DEFAULT_MAX_SPEED
    last_command: str = "-"
    last_frame_hex: str = ""
    rx_count: int = 0
    ack_count: int = 0
    crc_errors: int = 0

    def reset(self, max_speed: int = None):
        ms = self.max_speed if max_speed is None else max_speed
        rx, ack, crc = self.rx_count, self.ack_count, self.crc_errors
        self.winch_state = "STOP"
        self.layer_dir = "STOP"
        self.layer_max_override = False
        self.reel_speed = 0
        self.layer_speed = 0
        self.max_speed = ms
        self.last_command = "-"
        self.last_frame_hex = ""
        self.rx_count = rx
        self.ack_count = ack
        self.crc_errors = crc


@dataclass
class DecodedEvent:
    timestamp: float
    raw_frame: bytes
    cmd_index: int
    cmd_key: str
    summary: str
    ack_sent: bool = False
    state_snapshot: PultState = None


def frame_hex(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in data)


def build_vfd_ack(frame: bytes) -> bytes:
    """Build the response a VFD/slave would send for this master frame."""
    if len(frame) < 4:
        return None
    if frame[0] == 0:          # broadcast: no response
        return None
    func = frame[1]
    if func == 0x06 and len(frame) == 8:
        return bytes(frame)    # standard echo
    if func == 0x10 and len(frame) >= 9:
        body = frame[:6]
        return bytes(body) + modbus_crc16(bytes(body))
    return None


class ModbusStreamParser:
    """Accumulates an RS485 byte stream and extracts valid CRC-checked
    Modbus RTU request frames, resynchronizing on garbage."""

    MAX_BUF = 256

    def __init__(self):
        self.buf = bytearray()
        self.crc_errors = 0

    def clear(self):
        self.buf.clear()

    def _expected_len(self) -> int:
        """Frame length for the current buffer head, -1 unknown, 0 need more."""
        if len(self.buf) < 2:
            return 0
        func = self.buf[1]
        if func in (0x03, 0x06):
            return 8
        if func == 0x10:
            if len(self.buf) < 7:
                return 0
            byte_count = self.buf[6]
            if not 1 <= byte_count <= 32:
                return -1
            return 9 + byte_count
        return -1

    def feed(self, chunk: bytes) -> list:
        return [data for kind, data in self.feed_events(chunk)
                if kind == "frame"]

    def feed_events(self, chunk: bytes) -> list:
        """Like feed() but also reports ("noise", bytes) and
        ("crc_error", frame) events for corrupted input."""
        self.buf += chunk
        if len(self.buf) > self.MAX_BUF:
            del self.buf[:len(self.buf) - self.MAX_BUF]
        events = []
        noise = bytearray()

        def flush_noise():
            if noise:
                events.append(("noise", bytes(noise)))
                noise.clear()

        while True:
            expected = self._expected_len()
            if expected == 0:
                break                       # need more bytes
            if expected < 0:                # unrecognized header
                noise.append(self.buf[0])
                del self.buf[0]
                if not self.buf:
                    break
                continue
            if len(self.buf) < expected:
                break                       # frame incomplete
            frame = bytes(self.buf[:expected])
            if modbus_crc16(frame[:-2]) == frame[-2:]:
                flush_noise()
                events.append(("frame", frame))
                del self.buf[:expected]
            else:
                flush_noise()
                self.crc_errors += 1
                events.append(("crc_error", frame))
                del self.buf[0]             # resync: drop one byte
        flush_noise()
        return events

    def flush_incomplete(self):
        """Flush leftover truncated bytes after an inter-frame silence
        gap. Returns the discarded bytes (and counts a CRC error) or
        None if the buffer was empty."""
        if not self.buf:
            return None
        data = bytes(self.buf)
        self.buf.clear()
        self.crc_errors += 1
        return data


class PultMonitor:
    """Decodes panel master frames into pult state transitions."""

    def __init__(self, commands: list, max_speed: int = DEFAULT_MAX_SPEED):
        self.state = PultState(max_speed=max_speed)
        self.history = deque(maxlen=120)
        self.update_config(commands, max_speed)

    def update_config(self, commands: list, max_speed: int):
        self.commands = [c.normalized() for c in commands]
        self.state.max_speed = max_speed

    # ------------------------------------------------------------ decoding

    @staticmethod
    def _parse(frame: bytes):
        """-> (slave_id, func, reg_addr, reg_count, value0, value1) or None"""
        if len(frame) < 8:
            return None
        slave, func = frame[0], frame[1]
        addr = (frame[2] << 8) | frame[3]
        if func == 0x06:
            return (slave, func, addr, 1,
                    (frame[4] << 8) | frame[5], 0)
        if func == 0x10 and len(frame) >= 9:
            cnt = (frame[4] << 8) | frame[5]
            v0 = (frame[7] << 8) | frame[8] if len(frame) >= 9 else 0
            v1 = (frame[9] << 8) | frame[10] if len(frame) >= 11 else 0
            return (slave, func, addr, cnt, v0, v1)
        if func == 0x03:
            return (slave, func, addr,
                    (frame[4] << 8) | frame[5], 0, 0)
        return None

    def _match(self, slave, func, addr, cnt, v0, v1):
        """Return matching command index or None."""
        for idx, cfg in enumerate(self.commands):
            if not (cfg.slave_id == slave and cfg.func_code == func
                    and cfg.reg_addr == addr and cfg.reg_count == cnt):
                continue
            if idx in _STATIC_CMDS and cfg.value0 != v0:
                continue
            return idx
        return None

    # ------------------------------------------------------------ events

    def _summary(self, idx, v0, v1) -> str:
        ms = self.state.max_speed
        if idx == STOP_ALL:
            return "Emergency STOP all"
        if idx == START_ALL_CW:
            return "Winch UP (CW)"
        if idx == START_ALL_CCW:
            return "Winch DOWN (CCW)"
        if idx == LAYER_START_MAX_CW:
            spd = v1 if v1 else ms
            return f"Layer RIGHT (Max {spd})"
        if idx == LAYER_START_MAX_CCW:
            spd = v1 if v1 else ms
            return f"Layer LEFT (Max {spd})"
        if idx == LAYER_STOP_SET_SPEED:
            return f"Layer STOP + Speed {v1}"
        if idx == LAYER_SET_SPEED:
            return f"Layer Speed = {v0}"
        if idx == REEL_SET_SPEED:
            return f"Reel Speed = {v0}"
        if idx == LAYER_REVERSE:
            return f"Layer Reverse -> {self.state.layer_dir}"
        return "UNKNOWN"

    def _apply(self, idx, func, cnt, v0, v1):
        s = self.state
        if idx == STOP_ALL:
            s.winch_state = "STOP"
            s.layer_dir = "STOP"
            s.layer_max_override = False
        elif idx == START_ALL_CW:
            s.winch_state = "UP"
            s.layer_dir = "RIGHT"
        elif idx == START_ALL_CCW:
            s.winch_state = "DOWN"
            s.layer_dir = "LEFT"
        elif idx == LAYER_START_MAX_CW:
            s.layer_dir = "RIGHT"
            s.layer_max_override = True
            s.layer_speed = v1 if (func == 0x10 and cnt >= 2) else s.max_speed
        elif idx == LAYER_START_MAX_CCW:
            s.layer_dir = "LEFT"
            s.layer_max_override = True
            s.layer_speed = v1 if (func == 0x10 and cnt >= 2) else s.max_speed
        elif idx == LAYER_STOP_SET_SPEED:
            s.layer_dir = "STOP"
            s.layer_max_override = False
            if func == 0x10 and cnt >= 2:
                s.layer_speed = v1
        elif idx == LAYER_SET_SPEED:
            s.layer_speed = v0
            s.layer_max_override = False
        elif idx == REEL_SET_SPEED:
            s.reel_speed = v0
        elif idx == LAYER_REVERSE:
            s.layer_max_override = False
            if v0 == self.commands[LAYER_START_MAX_CW].value0:
                s.layer_dir = "RIGHT"
            elif v0 == self.commands[LAYER_START_MAX_CCW].value0:
                s.layer_dir = "LEFT"
            else:
                s.layer_dir = "STOP"

    def process_frame(self, frame: bytes, now: float = None) -> DecodedEvent:
        if now is None:
            now = time.time()
        s = self.state
        s.rx_count += 1
        s.last_frame_hex = frame_hex(frame)

        parsed = self._parse(frame)
        idx = self._match(*parsed) if parsed else None

        if idx is not None:
            self._apply(idx, parsed[1], parsed[3], parsed[4], parsed[5])
            key = COMMAND_META[idx][1]
            summary = self._summary(idx, parsed[4], parsed[5])
        else:
            key = "UNKNOWN"
            if parsed is not None:
                slave, func, addr, cnt, v0, v1 = parsed
                summary = (f"Unknown FC 0x{func:02X} id={slave} "
                           f"addr=0x{addr:04X} val=0x{v0:04X}")
            else:
                summary = f"Unmatched frame {frame_hex(frame[:6])}"

        s.last_command = key
        self.history.append((now, s.reel_speed, s.layer_speed,
                             s.winch_state, s.layer_dir))
        return DecodedEvent(
            timestamp=now, raw_frame=bytes(frame), cmd_index=idx,
            cmd_key=key, summary=summary,
            state_snapshot=copy.copy(s))

    def process_corrupted(self, raw: bytes, kind: str = "CORRUPTED",
                          reason: str = "", now: float = None
                          ) -> DecodedEvent:
        """Record a corrupted / bad-CRC / noise blob as an event WITHOUT
        touching winch/layer state, speeds, or history."""
        if now is None:
            now = time.time()
        if kind == "CRC_ERROR" and not reason and len(raw) >= 4:
            exp = modbus_crc16(raw[:-2])
            reason = (f"Bad CRC (got {frame_hex(raw[-2:])}, "
                      f"exp {frame_hex(exp)})")
        if not reason:
            reason = f"Corrupted / truncated ({len(raw)} B)"
        s = self.state
        s.rx_count += 1
        s.last_frame_hex = frame_hex(raw)
        s.last_command = kind
        return DecodedEvent(
            timestamp=now, raw_frame=bytes(raw), cmd_index=None,
            cmd_key=kind, summary=reason, ack_sent=False,
            state_snapshot=copy.copy(s))
