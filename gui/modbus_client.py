"""Modbus RTU master client for the carotage RS485 control panel.

Register map matches src/config/settings.h and src/controller/modbus_controller.h.
"""

import struct
from dataclasses import dataclass, field, asdict

# --------------------------------------------------------------------------
# Constants (must match src/config/settings.h)
# --------------------------------------------------------------------------

DEFAULT_PANEL_ID = 247

SYS_REG_MAGIC_VER   = 0x0000   # read-only, expected 0x5001
SYS_REG_CMD_COUNT   = 0x0001   # read-only, expected 9
SYS_REG_ACTION      = 0x0002   # write-only: 1=save, 2=load, 3=reset defaults
SYS_REG_PANEL_ID    = 0x0003
SYS_REG_MAX_SPEED   = 0x0004
SYS_REG_BAUD_CODE   = 0x0005
SYS_REG_PARITY_CODE = 0x0006

SYS_REG_CMD_BASE   = 0x0100
SYS_REG_CMD_STRIDE = 8

ACTION_SAVE  = 1
ACTION_LOAD  = 2
ACTION_RESET = 3

EXPECTED_MAGIC_VER = 0x5001
MAX_REQUESTS       = 9
DEFAULT_MAX_SPEED  = 5000

BAUD_TABLE   = [9600, 19200, 38400, 57600, 115200]
PARITY_TABLE = [("8N1", "N"), ("8E1", "E"), ("8O1", "O")]

FC_READ_HOLDING  = 0x03
FC_WRITE_SINGLE  = 0x06
FC_WRITE_MULTI   = 0x10

# (index, key, label, description) for the 9 panel commands
COMMAND_META = [
    (0, "STOP_ALL",             "Stop",                  "Emergency stop all drives"),
    (1, "START_ALL_CW",         "Up (CW)",               "Start all drives clockwise (reel up)"),
    (2, "START_ALL_CCW",        "Down (CCW)",            "Start all drives counter-clockwise (reel down)"),
    (3, "LAYER_START_MAX_CW",   "Right (Layer Max CW)",  "Layer traverse right at max speed"),
    (4, "LAYER_START_MAX_CCW",  "Left (Layer Max CCW)",  "Layer traverse left at max speed"),
    (5, "LAYER_STOP_SET_SPEED", "Layer Stop + Speed",    "Stop layer / set traverse speed"),
    (6, "LAYER_SET_SPEED",      "Layer Set Speed",       "Set layer speed register"),
    (7, "REEL_SET_SPEED",       "Reel Set Speed",        "Set reel speed register"),
    (8, "LAYER_REVERSE",        "Layer Reverse",         "Write direction register on release"),
]


# --------------------------------------------------------------------------
# CRC-16 (Modbus RTU, poly 0xA001) - returns wire order (low byte first)
# --------------------------------------------------------------------------

def modbus_crc16(data: bytes) -> bytes:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return bytes((crc & 0xFF, crc >> 8))


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------

class ModbusError(Exception):
    pass


class ModbusExceptionResponse(ModbusError):
    """Panel replied with a Modbus exception frame (func | 0x80)."""

    EXCEPTION_NAMES = {
        0x01: "Illegal Function",
        0x02: "Illegal Data Address",
        0x03: "Illegal Data Value",
        0x04: "Slave Device Failure",
    }

    def __init__(self, func_code: int, exc_code: int):
        self.func_code = func_code
        self.exc_code = exc_code
        name = self.EXCEPTION_NAMES.get(exc_code, "Unknown")
        super().__init__(
            f"Modbus exception 0x{exc_code:02X} ({name}) for FC 0x{func_code:02X}")


# --------------------------------------------------------------------------
# Data classes
# --------------------------------------------------------------------------

@dataclass
class CommandConfig:
    slave_id:  int = 0
    func_code: int = FC_WRITE_SINGLE
    reg_addr:  int = 0
    reg_count: int = 1
    value0:    int = 0
    value1:    int = 0

    def normalized(self) -> "CommandConfig":
        """Return a copy clamped/validated like the firmware does."""
        c = CommandConfig(self.slave_id, self.func_code, self.reg_addr,
                          self.reg_count, self.value0, self.value1)
        if c.func_code != FC_WRITE_MULTI:
            c.func_code = FC_WRITE_SINGLE
        if c.func_code == FC_WRITE_SINGLE:
            c.reg_count = 1
        else:
            c.reg_count = min(max(c.reg_count, 1), 2)
        return c

    def to_registers(self) -> list:
        return [self.slave_id, self.func_code, self.reg_addr,
                self.reg_count, self.value0, self.value1]

    @classmethod
    def from_registers(cls, regs: list) -> "CommandConfig":
        if len(regs) < 6:
            raise ValueError("need 6 registers for a CommandConfig")
        return cls(*regs[:6])

    def build_frame(self) -> bytes:
        """Build the exact Modbus RTU request frame the panel would send."""
        c = self.normalized()
        body = bytes((c.slave_id, c.func_code,
                      c.reg_addr >> 8, c.reg_addr & 0xFF))
        if c.func_code == FC_WRITE_SINGLE:
            body += bytes((c.value0 >> 8, c.value0 & 0xFF))
        else:
            body += bytes((c.reg_count >> 8, c.reg_count & 0xFF,
                           c.reg_count * 2,
                           c.value0 >> 8, c.value0 & 0xFF))
            if c.reg_count >= 2:
                body += bytes((c.value1 >> 8, c.value1 & 0xFF))
        return body + modbus_crc16(body)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "CommandConfig":
        return cls(
            slave_id=int(d["slave_id"]),
            func_code=int(d["func_code"]),
            reg_addr=int(d["reg_addr"]),
            reg_count=int(d.get("reg_count", 1)),
            value0=int(d.get("value0", 0)),
            value1=int(d.get("value1", 0)),
        )


@dataclass
class SystemSettings:
    magic_ver:   int = EXPECTED_MAGIC_VER
    cmd_count:   int = MAX_REQUESTS
    panel_id:    int = DEFAULT_PANEL_ID
    max_speed:   int = DEFAULT_MAX_SPEED
    baud_code:   int = 0
    parity_code: int = 2


def default_commands() -> list:
    """Factory defaults matching load_default_config() in command_storage.h."""
    ALL, REEL_ID, LAYER_ID = 0x00, 0x01, 0x02
    return [
        CommandConfig(ALL,      0x06, 0x0000, 1, 0x0000, 0x0000),   # STOP_ALL
        CommandConfig(ALL,      0x06, 0x0000, 1, 0x0001, 0x0000),   # START_ALL_CW
        CommandConfig(ALL,      0x06, 0x0000, 1, 0x0002, 0x0000),   # START_ALL_CCW
        CommandConfig(LAYER_ID, 0x10, 0x0000, 2, 0x0001, 5000),     # LAYER_START_MAX_CW
        CommandConfig(LAYER_ID, 0x10, 0x0000, 2, 0x0002, 5000),     # LAYER_START_MAX_CCW
        CommandConfig(LAYER_ID, 0x10, 0x0000, 2, 0x0000, 0x0000),   # LAYER_STOP_SET_SPEED
        CommandConfig(LAYER_ID, 0x06, 0x0001, 1, 0x0000, 0x0000),   # LAYER_SET_SPEED
        CommandConfig(REEL_ID,  0x06, 0x0001, 1, 0x0000, 0x0000),   # REEL_SET_SPEED
        CommandConfig(LAYER_ID, 0x06, 0x0000, 1, 0x0000, 0x0000),   # LAYER_REVERSE
    ]


# --------------------------------------------------------------------------
# Modbus RTU client
# --------------------------------------------------------------------------

class ModbusRTUClient:
    """Small synchronous Modbus RTU master.

    `transport` may be a serial-like object (write(bytes), read(n)) for
    testing; otherwise serial.Serial is opened in connect().
    `log_callback(direction, data)` receives "TX"/"RX" hex frame events.
    """

    def __init__(self, transport=None, log_callback=None):
        self._serial = transport
        self.log_callback = log_callback

    # -- connection ------------------------------------------------------

    def connect(self, port: str, baudrate: int = 9600, parity: str = "O",
                timeout: float = 1.0):
        import serial  # pyserial, imported lazily for headless testing
        self._serial = serial.Serial(
            port=port, baudrate=baudrate, bytesize=8,
            parity=parity, stopbits=1, timeout=timeout)
        return self

    def disconnect(self):
        if self._serial is not None:
            try:
                self._serial.close()
            except Exception:
                pass
            self._serial = None

    @property
    def is_connected(self) -> bool:
        return self._serial is not None

    def set_transport(self, transport):
        self._serial = transport

    # -- low-level framing -------------------------------------------------

    def _log(self, direction: str, data: bytes):
        if self.log_callback:
            self.log_callback(direction, bytes(data))

    def _read_exact(self, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = self._serial.read(n - len(buf))
            if not chunk:
                break
            buf += chunk
        return bytes(buf)

    def _request(self, slave_id: int, pdu: bytes,
                 expected_len: int) -> bytes:
        """Send a PDU, read the response PDU (without CRC), verify CRC."""
        if self._serial is None:
            raise ModbusError("not connected")
        frame = bytes((slave_id,)) + pdu
        frame += modbus_crc16(frame)
        self._log("TX", frame)
        self._serial.write(frame)
        if hasattr(self._serial, "flush"):
            self._serial.flush()

        head = self._read_exact(2)
        if len(head) < 2:
            raise ModbusError("timeout: no response from slave")
        if head[0] != slave_id:
            raise ModbusError(
                f"response id mismatch: got 0x{head[0]:02X}, "
                f"expected 0x{slave_id:02X}")

        if head[1] & 0x80:
            # exception frame: id, func|0x80, exc_code, crc_lo, crc_hi
            rest = self._read_exact(3)
            full = head + rest
            if len(full) < 5:
                raise ModbusError("truncated exception frame")
            if modbus_crc16(full[:3]) != full[3:5]:
                self._log("RX", full)
                raise ModbusError("bad CRC in exception frame")
            self._log("RX", full)
            raise ModbusExceptionResponse(head[1] & 0x7F, full[2])

        rest = self._read_exact(expected_len - 2)
        full = head + rest
        self._log("RX", full)
        if len(full) < expected_len:
            raise ModbusError(
                f"short frame: got {len(full)} bytes, "
                f"expected {expected_len}")
        if modbus_crc16(full[:-2]) != full[-2:]:
            raise ModbusError("bad CRC in response")
        return full[1:-2]  # PDU without slave id and CRC

    # -- Modbus functions ---------------------------------------------------

    def read_holding_registers(self, slave_id: int, start_addr: int,
                               count: int) -> list:
        if not 1 <= count <= 16:
            raise ValueError("count must be 1..16")
        pdu = struct.pack(">BHH", FC_READ_HOLDING, start_addr, count)
        resp = self._request(slave_id, pdu, 3 + count * 2 + 2)
        if resp[0] != FC_READ_HOLDING or resp[1] != count * 2:
            raise ModbusError("malformed 0x03 response")
        return list(struct.unpack(f">{count}H", resp[2:2 + count * 2]))

    def write_single_register(self, slave_id: int, addr: int, value: int):
        pdu = struct.pack(">BHH", FC_WRITE_SINGLE, addr, value & 0xFFFF)
        resp = self._request(slave_id, pdu, 8)
        if resp != pdu:
            raise ModbusError("0x06 echo mismatch")

    def write_multiple_registers(self, slave_id: int, start_addr: int,
                                 values: list):
        count = len(values)
        if not 1 <= count <= 16:
            raise ValueError("must write 1..16 registers")
        pdu = struct.pack(">BHHB", FC_WRITE_MULTI, start_addr, count,
                          count * 2)
        pdu += b"".join(struct.pack(">H", v & 0xFFFF) for v in values)
        resp = self._request(slave_id, pdu, 8)
        if resp != struct.pack(">BHH", FC_WRITE_MULTI, start_addr, count):
            raise ModbusError("0x10 response mismatch")

    # -- high-level helpers -------------------------------------------------

    def read_system_settings(self, slave_id: int) -> SystemSettings:
        regs = self.read_holding_registers(slave_id, SYS_REG_MAGIC_VER, 7)
        return SystemSettings(magic_ver=regs[0], cmd_count=regs[1],
                              panel_id=regs[3], max_speed=regs[4],
                              baud_code=regs[5], parity_code=regs[6])

    def write_system_settings(self, slave_id: int, panel_id: int,
                              max_speed: int, baud_code: int,
                              parity_code: int):
        self.write_multiple_registers(
            slave_id, SYS_REG_PANEL_ID,
            [panel_id, max_speed, baud_code, parity_code])

    def _cmd_base(self, cmd_index: int) -> int:
        if not 0 <= cmd_index < MAX_REQUESTS:
            raise ValueError(f"cmd_index must be 0..{MAX_REQUESTS - 1}")
        return SYS_REG_CMD_BASE + cmd_index * SYS_REG_CMD_STRIDE

    def read_command(self, slave_id: int, cmd_index: int) -> CommandConfig:
        regs = self.read_holding_registers(slave_id,
                                           self._cmd_base(cmd_index), 6)
        return CommandConfig.from_registers(regs)

    def write_command(self, slave_id: int, cmd_index: int,
                      cmd: CommandConfig):
        self.write_multiple_registers(slave_id, self._cmd_base(cmd_index),
                                      cmd.to_registers())

    def read_all_commands(self, slave_id: int) -> list:
        return [self.read_command(slave_id, i) for i in range(MAX_REQUESTS)]

    def write_all_commands(self, slave_id: int, cmds: list):
        if len(cmds) != MAX_REQUESTS:
            raise ValueError(f"expected {MAX_REQUESTS} commands")
        for i, c in enumerate(cmds):
            self.write_command(slave_id, i, c)

    def save_to_eeprom(self, slave_id: int):
        self.write_single_register(slave_id, SYS_REG_ACTION, ACTION_SAVE)

    def load_from_eeprom(self, slave_id: int):
        self.write_single_register(slave_id, SYS_REG_ACTION, ACTION_LOAD)

    def reset_defaults(self, slave_id: int):
        self.write_single_register(slave_id, SYS_REG_ACTION, ACTION_RESET)
