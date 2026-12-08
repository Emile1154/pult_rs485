"""Carotage RS485 control panel - Modbus RTU configuration GUI (PyQt6).

Requires: pyserial, PyQt6 (see requirements.txt).
Run:  python3 gui/app.py   or   python3 -m gui.app
"""

import os
import queue
import sys
import threading
import time

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import (QAction, QColor, QFont, QFontDatabase,
                         QLinearGradient, QPainter, QPen)
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMainWindow, QMenuBar, QMessageBox, QFileDialog, QPlainTextEdit,
    QPushButton, QSizePolicy, QSpinBox, QSplitter, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

try:
    from .modbus_client import (
        ModbusRTUClient, ModbusError, ModbusExceptionResponse,
        CommandConfig, SystemSettings, default_commands,
        COMMAND_META, BAUD_TABLE, PARITY_TABLE, MAX_REQUESTS,
        DEFAULT_PANEL_ID)
    from .project import (ProjectConfig, ProjectError,
                          save_project, load_project)
    from .monitor import (PultMonitor, ModbusStreamParser, build_vfd_ack,
                          frame_hex as mon_frame_hex)
except ImportError:  # running as a plain script: python3 gui/app.py
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from modbus_client import (
        ModbusRTUClient, ModbusError, ModbusExceptionResponse,
        CommandConfig, SystemSettings, default_commands,
        COMMAND_META, BAUD_TABLE, PARITY_TABLE, MAX_REQUESTS,
        DEFAULT_PANEL_ID)
    from project import (ProjectConfig, ProjectError,
                         save_project, load_project)
    from monitor import (PultMonitor, ModbusStreamParser, build_vfd_ack,
                         frame_hex as mon_frame_hex)

APP_TITLE = "Carotage RS485 Panel Configurator"
PROJECT_FILETYPES = "Panel project (*.json);;All files (*)"

# command groups matching src/config/settings.h
FC1_INDICES = [0, 1, 2, 7]          # FC1 - REEL / Winch drive
FC2_INDICES = [3, 4, 5, 6, 8]       # FC2 - LAYER drive

TABLE_HEADERS = ["#", "Command", "Action", "Slave ID", "Func", "Reg Addr",
                 "Count", "Value 0", "Value 1", "Modbus RTU Frame (Hex)"]
EVENT_HEADERS = ["Time", "Command", "Details", "Winch", "Layer",
                 "Reel Spd", "Layer Spd", "Raw Hex", "ACK"]

WINCH_COLORS = {"UP": "#2ecc71", "STOP": "#e74c3c", "DOWN": "#3498db"}
LAYER_COLORS = {"LEFT": "#f39c12", "STOP": "#7f8c8d", "RIGHT": "#9b59b6"}
EVENT_ROW_COLORS = {
    "UP":     "#d5f5e3", "DOWN":  "#d6eaf8", "STOP": "#fadbd8",
    "LEFT":   "#fdebd0", "RIGHT": "#fdebd0", "UNKNOWN": "#fcf3cf",
    "CRC_ERROR": "#f5b7b1", "CORRUPTED": "#f5b7b1",
}

STYLE = """
QWidget, QMainWindow, QDialog, QLabel, QTableWidget, QTableWidget::item,
QLineEdit, QComboBox, QComboBox QAbstractItemView, QSpinBox, QDoubleSpinBox,
QPushButton, QCheckBox, QMenuBar, QMenu, QTabBar::tab {
    color: #1a232c; font-size: 13px;
}
QMainWindow, QDialog { background: #f4f6f8; }
QGroupBox {
    font-weight: bold; border: 1px solid #cfd8dc; border-radius: 8px;
    margin-top: 10px; padding: 6px 8px 8px 8px; background: #ffffff;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; color: #37474f; }
QPushButton {
    background: #eceff1; border: 1px solid #b0bec5; border-radius: 6px;
    padding: 5px 12px;
}
QPushButton:hover { background: #dfe7ea; }
QPushButton:pressed { background: #cfd8dc; }
QPushButton:checked { background: #b3d7f2; border-color: #2980b9; }
QPushButton[primary="true"] {
    background: #2980b9; color: #ffffff; border: none; font-weight: bold;
}
QPushButton[primary="true"]:hover { background: #3498db; }
QPushButton[danger="true"] {
    background: #e74c3c; color: #ffffff; border: none; font-weight: bold;
}
QPushButton[danger="true"]:hover { background: #c0392b; }
QTableWidget {
    gridline-color: #e0e0e0; border: 1px solid #cfd8dc; border-radius: 6px;
    background: #ffffff; alternate-background-color: #f7f9fa;
    selection-background-color: #b3d7f2; selection-color: #111111;
}
QHeaderView::section {
    background: #eceff1; border: none; border-bottom: 1px solid #b0bec5;
    padding: 4px; font-weight: bold; color: #37474f;
}
QTabWidget::pane { border: 1px solid #cfd8dc; border-radius: 6px;
                   background: #ffffff; }
QTabBar::tab {
    padding: 7px 18px; margin-right: 2px; border-radius: 5px 5px 0 0;
    background: #e0e4e7; color: #455a64;
}
QTabBar::tab:selected { background: #ffffff; font-weight: bold;
                        color: #1a232c; }
QPlainTextEdit {
    font-family: monospace; font-size: 13px;
    background: #1e242b; color: #e2e8f0;
    border: 1px solid #37474f; border-radius: 6px;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    padding: 3px 6px; border: 1px solid #b0bec5; border-radius: 4px;
    background: #ffffff;
}
QCheckBox { spacing: 6px; }
QTableWidget QComboBox {
    border: none;
    border-radius: 0px;
    padding: 0px 4px;
    margin: 0px;
    background: transparent;
}
QTableWidget QComboBox:disabled {
    color: #95a5a6;
    background: transparent;
}
QTableWidget::item {
    padding: 0px 6px;
}
"""


def parse_uint16(text: str) -> int:
    """Parse a uint16 from decimal or 0x-prefixed hex text."""
    text = text.strip()
    if not text:
        raise ValueError("empty value")
    value = int(text, 16) if text.lower().startswith("0x") else int(text, 10)
    if not 0 <= value <= 0xFFFF:
        raise ValueError(f"value {value} out of range 0..65535")
    return value


def fmt_u16(value: int) -> str:
    return f"0x{value & 0xFFFF:04X}"


def frame_hex(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in data)


_EVENT_COL_WIDTHS = (78, 160, 190, 65, 65, 75, 75, 300, 50)

EVENT_FILTER_TYPES = ["All", "Valid Commands",
                      "Errors (CRC/Corrupted)", "Unknown"]
_BROKEN_KEYS = ("CRC_ERROR", "CORRUPTED")
_UNMATCHED_KEYS = ("UNKNOWN", "CRC_ERROR", "CORRUPTED")


def _row_matches_filter(table: QTableWidget, row: int, query: str,
                        type_filter: str, hide_broken: bool = False) -> bool:
    item = table.item(row, 1)
    cmd_key = item.text() if item else ""
    if hide_broken and cmd_key in _BROKEN_KEYS:
        return False
    if type_filter == "Valid Commands" and cmd_key in _UNMATCHED_KEYS:
        return False
    if type_filter == "Errors (CRC/Corrupted)" \
            and cmd_key not in _BROKEN_KEYS:
        return False
    if type_filter == "Unknown" and cmd_key != "UNKNOWN":
        return False
    q = query.strip().lower()
    if q:
        for col in range(table.columnCount()):
            it = table.item(row, col)
            if it and q in it.text().lower():
                return True
        return False
    return True


def _apply_event_filter(table: QTableWidget, query: str,
                        type_filter: str, hide_broken: bool = False) -> int:
    visible = 0
    for row in range(table.rowCount()):
        match = _row_matches_filter(table, row, query, type_filter,
                                    hide_broken)
        table.setRowHidden(row, not match)
        visible += 1 if match else 0
    return visible


def _setup_event_table(table: QTableWidget):
    """Shared configuration for the Decoded Events tables."""
    table.setColumnCount(len(EVENT_HEADERS))
    table.setHorizontalHeaderLabels(EVENT_HEADERS)
    table.setAlternatingRowColors(True)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(26)
    table.setWordWrap(False)
    for col, width in enumerate(_EVENT_COL_WIDTHS):
        table.setColumnWidth(col, width)
    table.horizontalHeader().setStretchLastSection(False)
    table.horizontalHeader().setSectionResizeMode(
        7, QHeaderView.ResizeMode.Stretch)


def _append_event_row(table: QTableWidget, ev,
                      query: str = "", type_filter: str = "All",
                      hide_broken: bool = False):
    """Insert a color-coded DecodedEvent row (shared helper)."""
    snap = ev.state_snapshot
    ts = time.strftime("%H:%M:%S", time.localtime(ev.timestamp))
    row = table.rowCount()
    table.insertRow(row)
    vals = [ts, ev.cmd_key, ev.summary, snap.winch_state,
            snap.layer_dir, str(snap.reel_speed),
            str(snap.layer_speed), mon_frame_hex(ev.raw_frame),
            "Y" if ev.ack_sent else "-"]
    if ev.cmd_index is None:
        tag_key = ev.cmd_key
    else:
        tag_key = snap.layer_dir if snap.layer_dir != "STOP" \
            else snap.winch_state
    bg = QColor(EVENT_ROW_COLORS.get(tag_key, "#fcf3cf"))
    mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    for col, text in enumerate(vals):
        item = QTableWidgetItem(text)
        item.setBackground(bg)
        if col == 7:
            item.setFont(mono)
        elif col not in (1, 2):
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        table.setItem(row, col, item)
    visible = _row_matches_filter(table, row, query, type_filter,
                                  hide_broken)
    table.setRowHidden(row, not visible)
    if visible:
        table.scrollToBottom()


class DecodedEventsWindow(QDialog):
    """Resizable live window mirroring the Decoded Events table."""

    def __init__(self, app: "PanelApp"):
        super().__init__(app, Qt.WindowType.Window)
        self.app = app
        self.setWindowTitle("Decoded Events")
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(1100, 480)
        self.setStyleSheet(STYLE)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        top = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(
            "Search command, details, hex...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(
            lambda _t: self._apply_filter())
        top.addWidget(self.search_edit, 1)
        self.type_filter = QComboBox()
        self.type_filter.addItems(EVENT_FILTER_TYPES)
        self.type_filter.currentTextChanged.connect(
            lambda _t: self._apply_filter())
        top.addWidget(self.type_filter)
        self.hide_broken_cb = QCheckBox("Hide broken requests")
        self.hide_broken_cb.toggled.connect(
            lambda _c: self._apply_filter())
        top.addWidget(self.hide_broken_cb)
        self.count_lbl = QLabel("Events: 0")
        self.count_lbl.setStyleSheet("font-weight: bold;")
        top.addWidget(self.count_lbl)
        lay.addLayout(top)

        self.table = QTableWidget()
        _setup_event_table(self.table)
        lay.addWidget(self.table, 1)

    def _filter_active(self) -> bool:
        return bool(self.search_edit.text().strip()) \
            or self.type_filter.currentText() != "All" \
            or self.hide_broken_cb.isChecked()

    def _apply_filter(self):
        visible = _apply_event_filter(
            self.table, self.search_edit.text(),
            self.type_filter.currentText(),
            self.hide_broken_cb.isChecked())
        self._set_count(visible)

    def _set_count(self, visible=None):
        total = self.table.rowCount()
        if not self._filter_active():
            self.count_lbl.setText(f"Events: {total}")
            return
        if visible is None:
            visible = sum(
                not self.table.isRowHidden(r)
                for r in range(total))
        self.count_lbl.setText(f"Showing {visible} / {total}")

    def append_event(self, ev):
        _append_event_row(
            self.table, ev, query=self.search_edit.text(),
            type_filter=self.type_filter.currentText(),
            hide_broken=self.hide_broken_cb.isChecked())
        self._set_count()

    def clear_events(self):
        self.table.setRowCount(0)
        self.count_lbl.setText("Events: 0")

    def load_events(self, events):
        self.clear_events()
        for ev in events:
            _append_event_row(
                self.table, ev, query=self.search_edit.text(),
                type_filter=self.type_filter.currentText(),
                hide_broken=self.hide_broken_cb.isChecked())
        self._set_count()


def _parity_char(label) -> str:
    label = str(label).upper()
    if "N" in label:
        return "N"
    if "E" in label:
        return "E"
    return "O"


def _safe_int(text, default):
    try:
        return int(str(text).strip(), 0)
    except (ValueError, TypeError):
        return default


# --------------------------------------------------------------------------
# Connection dialog
# --------------------------------------------------------------------------

class ConnectionDialog(QDialog):
    PARITY_LABELS = ["8O1 (Odd)", "8E1 (Even)", "8N1 (None)"]
    PARITY_VALUES = ["O", "E", "N"]

    def __init__(self, app: "PanelApp"):
        super().__init__(app)
        self.app = app
        self.setWindowTitle("Connection")
        self.setModal(True)
        self.setMinimumWidth(360)

        cp = app.conn_params
        parity_idx = {"O": 0, "E": 1, "N": 2}.get(cp.get("parity", "O"), 0)

        form = QFormLayout(self)

        port_row = QHBoxLayout()
        self.port_box = QComboBox()
        self.port_box.setEditable(True)
        self.port_box.addItem(cp.get("port", ""))
        port_row.addWidget(self.port_box, 1)
        refresh = QPushButton("Refresh Ports")
        refresh.clicked.connect(self.refresh_ports)
        port_row.addWidget(refresh)
        form.addRow("Serial Port:", port_row)

        self.baud_box = QComboBox()
        self.baud_box.addItems([str(b) for b in BAUD_TABLE])
        self.baud_box.setCurrentText(str(cp.get("baudrate", 9600)))
        form.addRow("Baudrate:", self.baud_box)

        self.parity_box = QComboBox()
        self.parity_box.addItems(self.PARITY_LABELS)
        self.parity_box.setCurrentIndex(parity_idx)
        form.addRow("Parity:", self.parity_box)

        self.slave_spin = QSpinBox()
        self.slave_spin.setRange(1, 247)
        self.slave_spin.setValue(app.slave_id)
        form.addRow("Panel Slave ID:", self.slave_spin)

        self.timeout_spin = QDoubleSpinBox()
        self.timeout_spin.setRange(0.1, 10.0)
        self.timeout_spin.setSingleStep(0.1)
        self.timeout_spin.setSuffix(" s")
        self.timeout_spin.setValue(float(cp.get("timeout", 1.0)))
        form.addRow("Timeout:", self.timeout_spin)

        btns = QHBoxLayout()
        self.connect_btn = QPushButton("Connect")
        self.connect_btn.setProperty("primary", True)
        self.connect_btn.clicked.connect(self.on_connect)
        disc_btn = QPushButton("Disconnect")
        disc_btn.clicked.connect(self.app.disconnect)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.reject)
        for b in (self.connect_btn, disc_btn, close_btn):
            btns.addWidget(b)
        form.addRow(btns)

        self.status_lbl = QLabel(
            "Connected" if app.client.is_connected else "Disconnected")
        self.status_lbl.setStyleSheet("color: #607d8b;")
        form.addRow(self.status_lbl)

        self.refresh_ports()

    def refresh_ports(self):
        cur = self.port_box.currentText()
        self.port_box.clear()
        try:
            from serial.tools import list_ports
            self.port_box.addItems([p.device for p in list_ports.comports()])
        except Exception:
            pass
        if cur:
            self.port_box.setCurrentText(cur)

    def on_connect(self):
        try:
            self.app.connect(
                port=self.port_box.currentText(),
                baudrate=int(self.baud_box.currentText()),
                parity=self.PARITY_VALUES[self.parity_box.currentIndex()],
                slave_id=self.slave_spin.value(),
                timeout=self.timeout_spin.value(),
            )
            self.status_lbl.setText("Connected")
        except Exception as e:
            self.status_lbl.setText(f"Error: {e}")
            QMessageBox.critical(self, "Connection failed", str(e))


# --------------------------------------------------------------------------
# Custom diagram widgets
# --------------------------------------------------------------------------

class StateDiagramWidget(QWidget):
    """Antialiased state pills + gradient speed gauges."""

    def __init__(self, monitor: PultMonitor, parent=None):
        super().__init__(parent)
        self.monitor = monitor
        self.setMinimumSize(340, 240)

    def _pill(self, p, x, y, w, h, color, text, active):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color) if active else QColor("#3a3a3a"))
        p.drawRoundedRect(x, y, w, h, 7, 7)
        p.setPen(QColor("#ffffff") if active else QColor("#7f8c8d"))
        f = p.font(); f.setBold(True); f.setPointSize(10); p.setFont(f)
        p.drawText(int(x), int(y), int(w), int(h),
                   Qt.AlignmentFlag.AlignCenter, text)

    def _gauge(self, p, x, y, w, label, value, max_speed):
        pct = min(max(value / max_speed, 0.0), 1.0) if max_speed else 0.0
        p.setPen(QColor("#4b565c"))
        p.setBrush(QColor("#111418"))
        p.drawRoundedRect(x, y, w, 16, 5, 5)
        if pct > 0:
            grad = QLinearGradient(x, 0, x + w, 0)
            grad.setColorAt(0.0, QColor("#2ecc71"))
            grad.setColorAt(0.5, QColor("#f1c40f"))
            grad.setColorAt(0.75, QColor("#e67e22"))
            grad.setColorAt(1.0, QColor("#e74c3c"))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad)
            p.setClipRect(int(x), int(y), int(w * pct) + 1, 16)
            p.drawRoundedRect(x, y, w, 16, 5, 5)
            p.setClipping(False)
        p.setPen(QColor("#dfe6e9"))
        f = p.font(); f.setPointSize(9); f.setBold(False); p.setFont(f)
        p.drawText(int(x), int(y) - 6,
                   f"{label}: {value} / {max_speed} ({pct * 100:.0f}%)")

    def paintEvent(self, _e):
        s = self.monitor.state
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#22282f"))

        p.setPen(QColor("#dfe6e9"))
        f = p.font(); f.setBold(True); f.setPointSize(10); p.setFont(f)
        p.drawText(12, 26, "Winch")
        for i, name in enumerate(("UP", "STOP", "DOWN")):
            self._pill(p, 102 + i * 76, 14, 70, 24,
                       WINCH_COLORS[name], name, s.winch_state == name)
        p.setPen(QColor("#dfe6e9"))
        p.drawText(12, 66, "Layer")
        for i, name in enumerate(("LEFT", "STOP", "RIGHT")):
            label = {"LEFT": "< LEFT", "STOP": "STOP",
                     "RIGHT": "RIGHT >"}[name]
            self._pill(p, 102 + i * 76, 54, 70, 24,
                       LAYER_COLORS[name], label, s.layer_dir == name)
        if s.layer_max_override:
            self._pill(p, 258, 84, 64, 20, "#e67e22", "MAX", True)

        self._gauge(p, 12, 152, self.width() - 24,
                    "FC1 Reel", s.reel_speed, s.max_speed)
        self._gauge(p, 12, 214, self.width() - 24,
                    "FC2 Layer", s.layer_speed, s.max_speed)
        p.end()


class TimelineDiagramWidget(QWidget):
    """Dark-slate scrolling speed timeline with state ribbons."""

    def __init__(self, monitor: PultMonitor, parent=None):
        super().__init__(parent)
        self.monitor = monitor
        self.setMinimumHeight(220)

    def paintEvent(self, _e):
        s = self.monitor.state
        ms = s.max_speed or 1
        w, h = self.width(), self.height()
        pad_l, pad_r, pad_t = 58, 10, 32
        plot_h = h - pad_t - 44
        plot_w = w - pad_l - pad_r

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#1e242b"))

        # gridlines
        dash_pen = QPen(QColor("#2c3a44")); dash_pen.setStyle(
            Qt.PenStyle.DashLine)
        f = p.font(); f.setPointSize(9); p.setFont(f)
        for frac, lbl in [(0, "0"), (0.25, "25%"), (0.5, "50%"),
                          (0.75, "75%"), (1.0, "100%")]:
            y = pad_t + plot_h * (1 - frac)
            pen = QPen(QColor("#3a4a56")) if frac in (0, 1) else dash_pen
            p.setPen(pen)
            p.drawLine(pad_l, int(y), w - pad_r, int(y))
            p.setPen(QColor("#7f8c8d"))
            p.drawText(0, int(y) - 4, pad_l - 5, 12,
                       Qt.AlignmentFlag.AlignRight, lbl)
        p.setPen(QColor("#7f8c8d"))
        p.drawText(0, 8, pad_l - 4, 12, Qt.AlignmentFlag.AlignRight,
                   f"max {ms}")

        # legend
        p.setPen(QPen(QColor("#00d2ff"), 2))
        p.drawLine(pad_l + 4, 14, pad_l + 20, 14)
        p.setPen(QColor("#00d2ff"))
        p.drawText(pad_l + 24, 18, "FC1 Reel")
        p.setPen(QPen(QColor("#ff9f43"), 2))
        p.drawLine(pad_l + 100, 14, pad_l + 116, 14)
        p.setPen(QColor("#ff9f43"))
        p.drawText(pad_l + 120, 18, "FC2 Layer")

        hist = list(self.monitor.history)
        n = len(hist)
        if n == 0:
            p.setPen(QColor("#5d6d7e"))
            f2 = p.font(); f2.setPointSize(10); p.setFont(f2)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                       "waiting for frames...")
            p.end()
            return

        step = plot_w / max(self.monitor.history.maxlen - 1, 1)
        x0 = w - pad_r - step * (n - 1)

        def xat(i):
            return x0 + step * i

        def yat(v):
            return pad_t + plot_h * (1 - min(max(v, 0), ms) / ms)

        # ribbons
        rib_l, rib_w = h - 28, h - 14
        p.setPen(Qt.PenStyle.NoPen)
        for i, (_, _, _, winch, layer) in enumerate(hist):
            x = int(xat(i))
            p.setBrush(QColor(LAYER_COLORS.get(layer, "#2c3a44")))
            p.drawRect(x, rib_l, int(step) + 1, 10)
            p.setBrush(QColor(WINCH_COLORS.get(winch, "#2c3a44")))
            p.drawRect(x, rib_w, int(step) + 1, 10)
        p.setPen(QColor("#7f8c8d"))
        p.drawText(0, rib_l - 2, pad_l - 5, 12, Qt.AlignmentFlag.AlignRight,
                   "L")
        p.drawText(0, rib_w - 2, pad_l - 5, 12, Qt.AlignmentFlag.AlignRight,
                   "W")

        # polylines
        if n >= 2:
            from PyQt6.QtGui import QPolygonF
            from PyQt6.QtCore import QPointF
            p.setPen(QPen(QColor("#00d2ff"), 2))
            p.drawPolyline(QPolygonF(
                [QPointF(xat(i), yat(hist[i][1])) for i in range(n)]))
            p.setPen(QPen(QColor("#ff9f43"), 2))
            p.drawPolyline(QPolygonF(
                [QPointF(xat(i), yat(hist[i][2])) for i in range(n)]))
        _, reel, layer, _, _ = hist[-1]
        for v, col in [(reel, "#00d2ff"), (layer, "#ff9f43")]:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(col))
            p.drawEllipse(int(xat(n - 1)) - 3, int(yat(v)) - 3, 6, 6)
        p.end()


# --------------------------------------------------------------------------
# Main window
# --------------------------------------------------------------------------

class PanelApp(QMainWindow):

    def __init__(self):
        super().__init__()
        self.client = ModbusRTUClient(log_callback=self._on_frame)
        self.commands = default_commands()
        self.settings = SystemSettings()
        self.slave_id = DEFAULT_PANEL_ID
        self.conn_params = {"port": "", "baudrate": 9600, "parity": "O",
                            "timeout": 1.0}
        self.project_path = None
        self.dirty = False

        # live-monitor state (Testing tab)
        self.parser = ModbusStreamParser()
        self.monitor = PultMonitor(self.commands, self.settings.max_speed)
        self.mon_queue = queue.Queue()
        self.monitoring = False
        self.monitor_thread = None
        self._saved_timeout = None
        self._auto_reply_enabled = True
        self.mon_timer = QTimer(self)
        self.mon_timer.setInterval(50)
        self.mon_timer.timeout.connect(self._poll_monitor_queue)

        self._sel_index = None      # currently edited command index
        self._selecting = False
        self._refreshing = False
        self.event_history = []
        self.events_window = None

        self._build_menus()
        self._build_central()
        self.setStyleSheet(STYLE)
        self.resize(1240, 640)
        self._update_title()
        self._update_conn_status()

    # ------------------------------------------------------------ building

    def _build_menus(self):
        mb = self.menuBar()
        filem = mb.addMenu("&File")
        filem.addAction(QAction("New Project", self,
                                triggered=self.new_project))
        act = QAction("Open Project...", self, shortcut="Ctrl+O",
                      triggered=self.open_project)
        filem.addAction(act)
        filem.addAction(QAction("Save Project", self, shortcut="Ctrl+S",
                                triggered=self.save_project))
        filem.addAction(QAction("Save Project As...", self,
                                shortcut="Ctrl+Shift+S",
                                triggered=self.save_project_as))
        filem.addSeparator()
        filem.addAction(QAction("Exit", self, triggered=self.close))

        devm = mb.addMenu("&Device")
        devm.addAction(QAction("Connection...", self,
                               triggered=self.show_connection_dialog))
        devm.addSeparator()
        devm.addAction(QAction("Read All from Device", self,
                               triggered=self.read_all))
        devm.addAction(QAction("Write All to Device", self,
                               triggered=self.write_all))
        devm.addSeparator()
        devm.addAction(QAction("Save to EEPROM", self,
                               triggered=self.save_eeprom))
        devm.addAction(QAction("Reset Defaults", self,
                               triggered=self.reset_defaults))

    def _build_central(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # connection status bar
        bar = QHBoxLayout()
        self.conn_badge = QLabel()
        self.conn_badge.setStyleSheet("font-weight: bold;")
        bar.addWidget(self.conn_badge, 1)
        conn_btn = QPushButton("Connection...")
        conn_btn.clicked.connect(self.show_connection_dialog)
        disc_btn = QPushButton("Disconnect")
        disc_btn.clicked.connect(self.disconnect)
        bar.addWidget(conn_btn)
        bar.addWidget(disc_btn)
        self.log_toggle_btn = QPushButton("Log")
        self.log_toggle_btn.setCheckable(True)
        self.log_toggle_btn.setChecked(False)
        self.log_toggle_btn.toggled.connect(
            lambda checked: self.log_box.setVisible(checked))
        bar.addWidget(self.log_toggle_btn)
        self.events_win_btn = QPushButton("Decoded Events")
        self.events_win_btn.clicked.connect(self.show_events_window)
        bar.addWidget(self.events_win_btn)
        root.addLayout(bar)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self._build_commands_tab()
        self._build_settings_tab()
        self._build_monitor_tab()

        # communication log (hidden until the Log button is toggled)
        self.log_box = QGroupBox("Communication Log")
        lv = QVBoxLayout(self.log_box)
        self.log_edit = QPlainTextEdit()
        self.log_edit.setReadOnly(True)
        self.log_edit.setMaximumBlockCount(500)
        self.log_edit.setFixedHeight(110)
        lv.addWidget(self.log_edit)
        clr = QPushButton("Clear Log")
        clr.clicked.connect(self.log_edit.clear)
        lv.addWidget(clr, 0, Qt.AlignmentFlag.AlignRight)
        self.log_box.setVisible(False)
        root.addWidget(self.log_box)

    def _cmd_group_table(self, parent_layout, title, indices, helper_group):
        box = QGroupBox(title)
        v = QVBoxLayout(box)
        v.setContentsMargins(6, 6, 6, 6)
        v.setSpacing(4)

        hdr = QHBoxLayout()
        hdr.addStretch(1)
        hdr.addWidget(QLabel(f"Set {helper_group} Slave ID:"))
        spin = QSpinBox()
        spin.setRange(0, 247)
        spin.setValue(2 if helper_group == "FC2" else 1)
        spin.setToolTip("0 = Broadcast")
        hdr.addWidget(spin)
        apply_btn = QPushButton(f"Apply to {helper_group}")
        apply_btn.clicked.connect(
            lambda _=False, s=spin, g=indices: self.apply_group_slave_id(
                g, s.value()))
        hdr.addWidget(apply_btn)
        v.addLayout(hdr)

        table = QTableWidget(len(indices), len(TABLE_HEADERS))
        table.setHorizontalHeaderLabels(TABLE_HEADERS)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        table.setEditTriggers(
            QTableWidget.EditTrigger.DoubleClicked |
            QTableWidget.EditTrigger.SelectedClicked |
            QTableWidget.EditTrigger.EditKeyPressed |
            QTableWidget.EditTrigger.AnyKeyPressed)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(28)
        table.verticalHeader().setMinimumSectionSize(26)
        table.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header_h = table.horizontalHeader().sizeHint().height()
        table.setFixedHeight(header_h + 28 * len(indices) + 8)
        table.setSizePolicy(QSizePolicy.Policy.Expanding,
                            QSizePolicy.Policy.Fixed)
        for col, width in enumerate((32, 188, 155, 62, 78, 76, 58,
                                     76, 76)):
            table.setColumnWidth(col, width)
        table.horizontalHeader().setStretchLastSection(True)
        table.itemSelectionChanged.connect(
            lambda t=table: self._on_table_select(t))
        table.itemChanged.connect(
            lambda item, t=table: self._on_item_changed(t, item))
        v.addWidget(table)
        parent_layout.addWidget(box)
        return table

    def _build_commands_tab(self):
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        self.fc1_table = self._cmd_group_table(
            lay, "FC1 — REEL / Winch Drive", FC1_INDICES, "FC1")
        self.fc2_table = self._cmd_group_table(
            lay, "FC2 — LAYER Drive", FC2_INDICES, "FC2")

        # ---- device action toolbar ----
        tb = QHBoxLayout()
        for text, slot, primary in [
                ("Read All from Device", self.read_all, True),
                ("Write All to Device", self.write_all, True),
                ("Write Selected to Device", self.write_selected, False),
                ("Save to EEPROM", self.save_eeprom, False),
                ("Load from EEPROM", self.load_eeprom, False)]:
            b = QPushButton(text)
            if primary:
                b.setProperty("primary", True)
            b.clicked.connect(slot)
            tb.addWidget(b)
        rst = QPushButton("Reset Defaults")
        rst.setProperty("danger", True)
        rst.clicked.connect(self.reset_defaults)
        tb.addWidget(rst)
        tb.addStretch(1)
        lay.addLayout(tb)
        lay.addStretch(1)

        self.tabs.addTab(tab, "Commands Setup")
        self._refresh_tables()

    def _build_settings_tab(self):
        tab = QWidget()
        lay = QVBoxLayout(tab)

        box = QGroupBox("Panel Settings")
        form = QFormLayout(box)
        self.set_panel_id = QSpinBox()
        self.set_panel_id.setRange(1, 247)
        self.set_panel_id.setValue(DEFAULT_PANEL_ID)
        form.addRow("Panel Slave ID:", self.set_panel_id)
        self.set_max_speed = QLineEdit("5000")
        self.set_max_speed.setFixedWidth(100)
        form.addRow("Max Potentiometer Speed (1-65535):", self.set_max_speed)
        self.set_baud = QComboBox()
        self.set_baud.addItems([str(b) for b in BAUD_TABLE])
        form.addRow("Baudrate:", self.set_baud)
        self.set_parity = QComboBox()
        self.set_parity.addItems([p[0] for p in PARITY_TABLE])
        self.set_parity.setCurrentText("8O1")
        form.addRow("Parity:", self.set_parity)
        lay.addWidget(box)

        info = QGroupBox("Device Info")
        iform = QFormLayout(info)
        self.set_magic = QLabel("-")
        self.set_cmdcount = QLabel("-")
        iform.addRow("Protocol Version:", self.set_magic)
        iform.addRow("Command Count:", self.set_cmdcount)
        lay.addWidget(info)

        btns = QHBoxLayout()
        for text, slot in [("Read Settings", self.read_settings),
                           ("Write Settings", self.write_settings),
                           ("Save to EEPROM", self.save_eeprom)]:
            b = QPushButton(text)
            b.clicked.connect(slot)
            btns.addWidget(b)
        btns.addStretch(1)
        lay.addLayout(btns)
        lay.addStretch(1)
        self.tabs.addTab(tab, "System Settings")

    def _build_monitor_tab(self):
        tab = QWidget()
        lay = QVBoxLayout(tab)

        tb = QHBoxLayout()
        self.mon_btn = QPushButton("Start Monitoring")
        self.mon_btn.setProperty("primary", True)
        self.mon_btn.clicked.connect(self.toggle_monitoring)
        tb.addWidget(self.mon_btn)
        self.auto_reply = QCheckBox("Auto-Reply (Virtual VFD ACK)")
        self.auto_reply.setChecked(True)
        self.auto_reply.toggled.connect(
            lambda v: setattr(self, "_auto_reply_enabled", bool(v)))
        tb.addWidget(self.auto_reply)
        rst = QPushButton("Reset State")
        rst.clicked.connect(self.reset_monitor)
        tb.addWidget(rst)
        tb.addStretch(1)
        self.mon_stats = QLabel("RX: 0 | ACK: 0 | CRC Err: 0 | Last: -")
        self.mon_stats.setStyleSheet("color: #37474f; font-weight: bold;")
        tb.addWidget(self.mon_stats)
        lay.addLayout(tb)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.state_widget = StateDiagramWidget(self.monitor)
        self.timeline_widget = TimelineDiagramWidget(self.monitor)
        split.addWidget(self.state_widget)
        split.addWidget(self.timeline_widget)
        split.setStretchFactor(1, 1)
        lay.addWidget(split, 1)

        evt_box = QGroupBox("Decoded Events")
        evl = QVBoxLayout(evt_box)

        fbar = QHBoxLayout()
        self.tab_search_edit = QLineEdit()
        self.tab_search_edit.setPlaceholderText(
            "Search command, details, hex...")
        self.tab_search_edit.setClearButtonEnabled(True)
        self.tab_search_edit.textChanged.connect(
            lambda _t: self._apply_tab_event_filter())
        fbar.addWidget(self.tab_search_edit, 1)
        self.tab_type_filter = QComboBox()
        self.tab_type_filter.addItems(EVENT_FILTER_TYPES)
        self.tab_type_filter.currentTextChanged.connect(
            lambda _t: self._apply_tab_event_filter())
        fbar.addWidget(self.tab_type_filter)
        self.tab_hide_broken_cb = QCheckBox("Hide broken requests")
        self.tab_hide_broken_cb.toggled.connect(
            lambda _c: self._apply_tab_event_filter())
        fbar.addWidget(self.tab_hide_broken_cb)
        self.tab_evt_count = QLabel("Events: 0")
        fbar.addWidget(self.tab_evt_count)
        evl.addLayout(fbar)

        self.evt_table = QTableWidget()
        _setup_event_table(self.evt_table)
        self.evt_table.setFixedHeight(190)
        evl.addWidget(self.evt_table)
        lay.addWidget(evt_box)

        self.tabs.addTab(tab, "Testing / Live Monitor")

    # ------------------------------------------------------------ logging

    def log(self, msg: str):
        ts = time.strftime("%H:%M:%S")
        self.log_edit.appendPlainText(f"[{ts}] {msg}")

    def _on_frame(self, direction: str, data: bytes):
        self.log(f"{direction}: {frame_hex(data)}")

    # ------------------------------------------------------- state helpers

    def _mark_dirty(self):
        self.dirty = True
        self._update_title()

    def _update_title(self):
        name = os.path.basename(self.project_path) if self.project_path \
            else "Untitled"
        star = " *" if self.dirty else ""
        self.setWindowTitle(f"{APP_TITLE} - {name}{star}")

    def _update_conn_status(self):
        if self.client.is_connected:
            p = self.conn_params
            self.conn_badge.setText(
                f"\u25CF Connected: {p['port']} @ {p['baudrate']} "
                f"8{p['parity']}1 | Panel ID {self.slave_id}")
            self.conn_badge.setStyleSheet(
                "color: #2ecc71; font-weight: bold;")
        else:
            self.conn_badge.setText("\u25CF Disconnected")
            self.conn_badge.setStyleSheet(
                "color: #95a5a6; font-weight: bold;")

    def _require_conn(self) -> bool:
        if not self.client.is_connected:
            QMessageBox.warning(self, "Not connected",
                                "Open Connection... and connect first.")
            return False
        return True

    def _run(self, description: str, fn) -> bool:
        try:
            fn()
            self.log(f"{description}: OK")
            return True
        except (ModbusError, ValueError) as e:
            self.log(f"{description}: FAILED - {e}")
            QMessageBox.critical(self, description, str(e))
            return False

    def _current_max_speed(self) -> int:
        v = _safe_int(self.set_max_speed.text(), 0)
        return v if v > 0 else self.monitor.state.max_speed

    def _sync_monitor_config(self):
        self.monitor.update_config(self.commands, self._current_max_speed())

    def _block_if_monitoring(self) -> bool:
        if self.monitoring:
            QMessageBox.warning(
                self, "Monitoring active",
                "Stop Monitoring before running master operations "
                "on the bus.")
            return True
        return False

    # ------------------------------------------------------------ connection

    def show_connection_dialog(self):
        ConnectionDialog(self).exec()

    def connect(self, port, baudrate, parity, slave_id, timeout):
        if not port:
            raise ModbusError("no serial port selected")
        self.client.connect(port, baudrate, parity, timeout)
        self.slave_id = slave_id
        self.conn_params = {"port": port, "baudrate": baudrate,
                            "parity": parity, "timeout": timeout}
        self._update_conn_status()
        self.log(f"Connected {port} @ {baudrate} 8{parity}1, "
                 f"panel id {slave_id}")

    def disconnect(self):
        self.stop_monitoring()
        self.client.disconnect()
        self._update_conn_status()
        self.log("Disconnected")

    # ------------------------------------------------------ commands table

    # columns directly editable via QTableWidgetItem text
    _EDIT_COL_FIELDS = {3: "slave_id", 5: "reg_addr",
                        7: "value0", 8: "value1"}
    _READONLY_COLS = (0, 1, 2, 4, 6, 9)

    def _fill_table(self, table: QTableWidget, indices):
        self._refreshing = True
        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        for row, idx in enumerate(indices):
            meta, cmd = COMMAND_META[idx], self.commands[idx]
            i, key, label, desc = meta
            vals = [str(i), key, label, str(cmd.slave_id),
                    "", fmt_u16(cmd.reg_addr),
                    "", fmt_u16(cmd.value0),
                    fmt_u16(cmd.value1), frame_hex(cmd.build_frame())]
            for col, text in enumerate(vals):
                item = QTableWidgetItem(text)
                if col in self._READONLY_COLS:
                    item.setFlags(item.flags()
                                  & ~Qt.ItemFlag.ItemIsEditable)
                if col == 9:
                    item.setFont(mono)
                if col not in (1, 2, 9):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                table.setItem(row, col, item)

            # func code in-cell combobox
            fcb = QComboBox()
            fcb.addItems(["0x06", "0x10"])
            fcb.setCurrentIndex(1 if cmd.func_code == 0x10 else 0)
            fcb.currentTextChanged.connect(
                lambda _t, r=row, i=idx, tb=table, cb=fcb:
                self._on_func_changed(tb, i, cb))
            table.setCellWidget(row, 4, fcb)

            # register count in-cell combobox
            ccb = QComboBox()
            ccb.addItems(["1", "2"])
            ccb.setCurrentText(str(cmd.reg_count))
            ccb.setEnabled(cmd.func_code == 0x10)
            ccb.currentTextChanged.connect(
                lambda _t, r=row, i=idx, tb=table, cb=ccb:
                self._on_count_changed(tb, i, cb))
            table.setCellWidget(row, 6, ccb)

            self._set_val1_cell(table, row, idx)
        self._refreshing = False

    def _row_of(self, table: QTableWidget, idx: int) -> int:
        for row in range(table.rowCount()):
            if table.item(row, 0) and int(table.item(row, 0).text()) == idx:
                return row
        return -1

    def _set_val1_cell(self, table: QTableWidget, row: int, idx: int):
        """Value 1 is editable only for 0x10 with reg_count >= 2."""
        cmd = self.commands[idx]
        item = table.item(row, 8)
        if item is None:
            return
        if cmd.func_code == 0x10 and cmd.reg_count >= 2:
            item.setText(fmt_u16(cmd.value1))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            item.setForeground(QColor("#1a232c"))
            item.setBackground(QColor("#ffffff"))
        else:
            item.setText("-")
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            item.setForeground(QColor("#95a5a6"))
            item.setBackground(QColor("#f0f2f4"))

    def _update_frame_cell(self, table: QTableWidget, row: int, idx: int):
        item = table.item(row, 9)
        if item is not None:
            item.setText(frame_hex(self.commands[idx].build_frame()))

    def _on_func_changed(self, table, idx, combo: QComboBox):
        if self._refreshing:
            return
        c = self.commands[idx]
        func = int(combo.currentText(), 16)
        self.commands[idx] = CommandConfig(
            c.slave_id, func, c.reg_addr, c.reg_count,
            c.value0, c.value1).normalized()
        new = self.commands[idx]
        row = self._row_of(table, idx)
        ccb = table.cellWidget(row, 6)
        self._refreshing = True
        if ccb is not None:
            ccb.setCurrentText(str(new.reg_count))
            ccb.setEnabled(new.func_code == 0x10)
        self._set_val1_cell(table, row, idx)
        self._update_frame_cell(table, row, idx)
        self._refreshing = False
        self._mark_dirty()
        self._sync_monitor_config()

    def _on_count_changed(self, table, idx, combo: QComboBox):
        if self._refreshing:
            return
        c = self.commands[idx]
        self.commands[idx] = CommandConfig(
            c.slave_id, c.func_code, c.reg_addr,
            int(combo.currentText()), c.value0, c.value1).normalized()
        new = self.commands[idx]
        row = self._row_of(table, idx)
        self._refreshing = True
        self._set_val1_cell(table, row, idx)
        self._update_frame_cell(table, row, idx)
        self._refreshing = False
        self._mark_dirty()
        self._sync_monitor_config()

    def _on_item_changed(self, table: QTableWidget,
                         item: QTableWidgetItem):
        if self._refreshing:
            return
        col = item.column()
        if col not in self._EDIT_COL_FIELDS:
            return
        row = item.row()
        idx_item = table.item(row, 0)
        if idx_item is None:
            return
        idx = int(idx_item.text())
        c = self.commands[idx]
        field = self._EDIT_COL_FIELDS[col]
        old_val = getattr(c, field)
        try:
            val = parse_uint16(item.text())
            if field == "slave_id" and not 0 <= val <= 247:
                raise ValueError("slave id must be 0..247")
        except ValueError as e:
            # revert the cell to the last valid value
            self._refreshing = True
            item.setText(str(old_val) if col == 3 else fmt_u16(old_val))
            self._refreshing = False
            self.log(f"Invalid value for {COMMAND_META[idx][1]} "
                     f"{field}: {e}")
            QMessageBox.warning(self, "Invalid value", str(e))
            return
        kwargs = dict(slave_id=c.slave_id, func_code=c.func_code,
                      reg_addr=c.reg_addr, reg_count=c.reg_count,
                      value0=c.value0, value1=c.value1)
        kwargs[field] = val
        self.commands[idx] = CommandConfig(**kwargs).normalized()
        self._refreshing = True
        item.setText(str(val) if col == 3 else fmt_u16(val))
        self._update_frame_cell(table, row, idx)
        self._refreshing = False
        self._mark_dirty()
        self._sync_monitor_config()

    def _refresh_tables(self):
        self._fill_table(self.fc1_table, FC1_INDICES)
        self._fill_table(self.fc2_table, FC2_INDICES)

    def _on_table_select(self, table: QTableWidget):
        if self._selecting:
            return
        rows = table.selectionModel().selectedRows()
        if not rows:
            return
        self._selecting = True
        other = self.fc2_table if table is self.fc1_table else self.fc1_table
        other.clearSelection()
        item = table.item(rows[0].row(), 0)
        self._sel_index = int(item.text()) if item else None
        self._selecting = False

    def _selected_index(self):
        return self._sel_index

    def apply_group_slave_id(self, indices, slave_id: int):
        for idx in indices:
            c = self.commands[idx]
            self.commands[idx] = CommandConfig(
                slave_id, c.func_code, c.reg_addr, c.reg_count,
                c.value0, c.value1)
        self._refresh_tables()
        self._sync_monitor_config()
        self._mark_dirty()
        self.log(f"Set slave id {slave_id} on commands {indices}")

    # --------------------------------------------------------- device ops

    def write_selected(self):
        if self._block_if_monitoring() or not self._require_conn():
            return
        idx = self._selected_index()
        if idx is None:
            QMessageBox.information(self, "No selection",
                                    "Select a command row first.")
            return
        self._run(f"Write {COMMAND_META[idx][1]}",
                  lambda: self.client.write_command(
                      self.slave_id, idx, self.commands[idx]))

    def read_all(self):
        if self._block_if_monitoring() or not self._require_conn():
            return
        def op():
            self.commands = self.client.read_all_commands(self.slave_id)
        if self._run("Read All", op):
            self._refresh_tables()
            self._sync_monitor_config()
            self._mark_dirty()

    def write_all(self):
        if self._block_if_monitoring() or not self._require_conn():
            return
        self._run("Write All", lambda: self.client.write_all_commands(
            self.slave_id, self.commands))

    def save_eeprom(self):
        if self._block_if_monitoring():
            return
        if self._require_conn():
            self._run("Save to EEPROM",
                      lambda: self.client.save_to_eeprom(self.slave_id))

    def load_eeprom(self):
        if self._block_if_monitoring() or not self._require_conn():
            return
        def op():
            self.client.load_from_eeprom(self.slave_id)
            self.commands = self.client.read_all_commands(self.slave_id)
        if self._run("Load from EEPROM", op):
            self._refresh_tables()
            self._sync_monitor_config()
            self._mark_dirty()

    def reset_defaults(self):
        if self._block_if_monitoring() or not self._require_conn():
            return
        if QMessageBox.question(
                self, "Reset Defaults",
                "Reset panel configuration to factory defaults "
                "and save to EEPROM?") != QMessageBox.StandardButton.Yes:
            return
        def op():
            self.client.reset_defaults(self.slave_id)
            self.commands = self.client.read_all_commands(self.slave_id)
        if self._run("Reset Defaults", op):
            self._refresh_tables()
            self._sync_monitor_config()
            self._mark_dirty()

    # -------------------------------------------------------- settings tab

    def read_settings(self):
        if self._block_if_monitoring() or not self._require_conn():
            return
        def op():
            self.settings = self.client.read_system_settings(self.slave_id)
        if self._run("Read Settings", op):
            s = self.settings
            self.set_magic.setText(fmt_u16(s.magic_ver))
            self.set_cmdcount.setText(str(s.cmd_count))
            self.set_panel_id.setValue(s.panel_id)
            self.set_max_speed.setText(str(s.max_speed))
            self.set_baud.setCurrentText(
                str(BAUD_TABLE[s.baud_code]
                    if s.baud_code < len(BAUD_TABLE) else 9600))
            self.set_parity.setCurrentText(
                PARITY_TABLE[s.parity_code][0]
                if s.parity_code < len(PARITY_TABLE) else "8O1")
            self._mark_dirty()

    def write_settings(self):
        if self._block_if_monitoring() or not self._require_conn():
            return
        try:
            panel_id = self.set_panel_id.value()
            max_speed = parse_uint16(self.set_max_speed.text())
            if max_speed < 1:
                raise ValueError("max speed must be >= 1")
            baud_code = BAUD_TABLE.index(int(self.set_baud.currentText()))
            parity_names = [p[0] for p in PARITY_TABLE]
            parity_code = parity_names.index(self.set_parity.currentText())
        except ValueError as e:
            QMessageBox.critical(self, "Invalid settings", str(e))
            return
        if self._run("Write Settings",
                     lambda: self.client.write_system_settings(
                         self.slave_id, panel_id, max_speed,
                         baud_code, parity_code)):
            # the panel now answers on the new slave id
            self.slave_id = panel_id
            self.settings = SystemSettings(
                panel_id=panel_id, max_speed=max_speed,
                baud_code=baud_code, parity_code=parity_code)
            self._update_conn_status()
            self._sync_monitor_config()

    # --------------------------------------------------------- monitor tab

    def closeEvent(self, e):
        self.stop_monitoring()
        if self.events_window is not None:
            self.events_window.close()
            self.events_window = None
        super().closeEvent(e)

    def toggle_monitoring(self):
        if self.monitoring:
            self.stop_monitoring()
        else:
            self.start_monitoring()

    def start_monitoring(self):
        if not self._require_conn():
            return
        ser = self.client._serial
        try:
            self._saved_timeout = ser.timeout
            ser.timeout = 0.05
        except Exception:
            self._saved_timeout = None
        self.parser.clear()
        self.monitoring = True
        self.mon_btn.setText("Stop Monitoring")
        self.mon_btn.setProperty("danger", True)
        self.mon_btn.style().unpolish(self.mon_btn)
        self.mon_btn.style().polish(self.mon_btn)
        self.monitor_thread = threading.Thread(
            target=self._monitor_loop, daemon=True)
        self.monitor_thread.start()
        self.mon_timer.start()
        self.log("Monitoring started")

    def stop_monitoring(self):
        if not self.monitoring:
            return
        self.monitoring = False
        self.mon_timer.stop()
        if self.monitor_thread is not None:
            self.monitor_thread.join(timeout=0.5)
            self.monitor_thread = None
        if self._saved_timeout is not None and self.client._serial is not None:
            try:
                self.client._serial.timeout = self._saved_timeout
            except Exception:
                pass
            self._saved_timeout = None
        self.mon_btn.setText("Start Monitoring")
        self.mon_btn.setProperty("danger", False)
        self.mon_btn.style().unpolish(self.mon_btn)
        self.mon_btn.style().polish(self.mon_btn)
        self.log("Monitoring stopped")

    def _monitor_loop(self):
        ser = self.client._serial
        while self.monitoring and ser is not None:
            try:
                chunk = ser.read(64)
            except Exception:
                break
            if not chunk:
                # inter-frame silence: flush truncated leftovers
                stale = self.parser.flush_incomplete()
                if stale:
                    self.mon_queue.put(
                        ("rx", f"(ERR) {mon_frame_hex(stale)}"))
                    self.mon_queue.put(
                        ("corrupted",
                         (stale, "CORRUPTED",
                          f"Truncated / noise ({len(stale)} B)")))
                continue
            for kind, data in self.parser.feed_events(chunk):
                if kind == "frame":
                    acked = False
                    ack = build_vfd_ack(data)
                    if self._auto_reply_enabled and ack is not None:
                        try:
                            ser.write(ack)
                            if hasattr(ser, "flush"):
                                ser.flush()
                            acked = True
                            self.mon_queue.put(
                                ("tx", mon_frame_hex(ack)))
                        except Exception:
                            pass
                    self.mon_queue.put(("rx", mon_frame_hex(data)))
                    self.mon_queue.put(("frame", (data, acked)))
                elif kind == "crc_error":
                    self.mon_queue.put(
                        ("rx", f"(BAD CRC) {mon_frame_hex(data)}"))
                    self.mon_queue.put(
                        ("corrupted", (data, "CRC_ERROR", "")))
                else:  # noise
                    self.mon_queue.put(
                        ("rx", f"(NOISE) {mon_frame_hex(data)}"))
                    self.mon_queue.put(
                        ("corrupted",
                         (data, "CORRUPTED",
                          f"Unrecognized bytes ({len(data)} B)")))

    def _poll_monitor_queue(self):
        if not self.monitoring:
            return
        try:
            while True:
                kind, payload = self.mon_queue.get_nowait()
                if kind == "frame":
                    frame, acked = payload
                    # monitor state is only touched on the main thread
                    ev = self.monitor.process_frame(frame)
                    ev.ack_sent = acked
                    if acked:
                        self.monitor.state.ack_count += 1
                    self._render_event(ev)
                elif kind == "corrupted":
                    raw, err_key, reason = payload
                    ev = self.monitor.process_corrupted(
                        raw, err_key, reason)
                    self._render_event(ev)
                else:
                    self.log(f"{kind.upper()}: {payload}")
        except queue.Empty:
            pass
        self._update_mon_stats()

    def reset_monitor(self):
        self.monitor.state.reset(self._current_max_speed())
        self.monitor.state.rx_count = 0
        self.monitor.state.ack_count = 0
        self.parser.crc_errors = 0
        self.monitor.history.clear()
        self.parser.clear()
        self.state_widget.update()
        self.timeline_widget.update()
        self._update_mon_stats()

    def _update_mon_stats(self):
        s = self.monitor.state
        self.mon_stats.setText(
            f"RX: {s.rx_count} | ACK: {s.ack_count} | "
            f"CRC Err: {self.parser.crc_errors} | Last: {s.last_command}")

    def show_events_window(self):
        if self.events_window is None:
            self.events_window = DecodedEventsWindow(self)
            self.events_window.load_events(list(self.event_history))
            self.events_window.destroyed.connect(
                lambda *_: setattr(self, "events_window", None))
        self.events_window.show()
        self.events_window.raise_()
        self.events_window.activateWindow()

    def _tab_filter_active(self) -> bool:
        return bool(self.tab_search_edit.text().strip()) \
            or self.tab_type_filter.currentText() != "All" \
            or self.tab_hide_broken_cb.isChecked()

    def _apply_tab_event_filter(self):
        visible = _apply_event_filter(
            self.evt_table, self.tab_search_edit.text(),
            self.tab_type_filter.currentText(),
            self.tab_hide_broken_cb.isChecked())
        self._set_tab_evt_count(visible)

    def _set_tab_evt_count(self, visible=None):
        total = self.evt_table.rowCount()
        if not self._tab_filter_active():
            self.tab_evt_count.setText(f"Events: {total}")
            return
        if visible is None:
            visible = sum(
                not self.evt_table.isRowHidden(r)
                for r in range(total))
        self.tab_evt_count.setText(f"Showing {visible} / {total}")

    def _render_event(self, ev):
        """Insert a DecodedEvent into the table(s) and refresh diagrams."""
        self.event_history.append(ev)
        _append_event_row(
            self.evt_table, ev, query=self.tab_search_edit.text(),
            type_filter=self.tab_type_filter.currentText(),
            hide_broken=self.tab_hide_broken_cb.isChecked())
        self._set_tab_evt_count()
        if self.events_window is not None:
            self.events_window.append_event(ev)
        self.state_widget.update()
        self.timeline_widget.update()

    # ------------------------------------------------------------ projects

    def _collect_project(self) -> ProjectConfig:
        conn = {
            "port":     self.conn_params["port"],
            "baudrate": self.conn_params["baudrate"],
            "parity":   f"8{self.conn_params['parity']}1",
            "panel_id": self.slave_id,
            "timeout":  self.conn_params["timeout"],
        }
        ss = {
            "panel_id":    self.set_panel_id.value(),
            "max_speed":   _safe_int(self.set_max_speed.text(),
                                     self.settings.max_speed),
            "baud_code":   (BAUD_TABLE.index(int(self.set_baud.currentText()))
                            if self.set_baud.currentText().isdigit()
                            and int(self.set_baud.currentText()) in BAUD_TABLE
                            else self.settings.baud_code),
            "parity_code": ([p[0] for p in PARITY_TABLE]
                            .index(self.set_parity.currentText())
                            if self.set_parity.currentText()
                            in [p[0] for p in PARITY_TABLE]
                            else self.settings.parity_code),
        }
        proj = ProjectConfig(commands=list(self.commands))
        proj.connection = conn
        proj.system_settings = ss
        return proj

    def _load_project_file(self, path: str):
        try:
            proj = load_project(path)
        except (ProjectError, OSError) as e:
            QMessageBox.critical(self, "Open project failed", str(e))
            return
        self.commands = [c.normalized() for c in proj.commands]
        conn = proj.connection
        self.conn_params = {
            "port":     conn.get("port", ""),
            "baudrate": int(conn.get("baudrate", 9600)),
            "parity":   _parity_char(conn.get("parity", "8O1")),
            "timeout":  float(conn.get("timeout", 1.0)),
        }
        self.slave_id = int(conn.get("panel_id", DEFAULT_PANEL_ID))
        ss = proj.system_settings
        self.set_panel_id.setValue(int(ss.get("panel_id", DEFAULT_PANEL_ID)))
        self.set_max_speed.setText(str(ss.get("max_speed", 5000)))
        bc = int(ss.get("baud_code", 0))
        self.set_baud.setCurrentText(
            str(BAUD_TABLE[bc] if bc < len(BAUD_TABLE) else 9600))
        pc = int(ss.get("parity_code", 2))
        self.set_parity.setCurrentText(
            PARITY_TABLE[pc][0] if pc < len(PARITY_TABLE) else "8O1")
        self.project_path = path
        self.dirty = False
        self._refresh_tables()
        self._sync_monitor_config()
        self._update_title()
        self._update_conn_status()
        self.log(f"Opened project {path}")

    def new_project(self):
        if self.dirty and QMessageBox.question(
                self, "New Project",
                "Discard unsaved changes?") != QMessageBox.StandardButton.Yes:
            return
        self.commands = default_commands()
        self.settings = SystemSettings()
        self.set_panel_id.setValue(DEFAULT_PANEL_ID)
        self.set_max_speed.setText("5000")
        self.set_baud.setCurrentText("9600")
        self.set_parity.setCurrentText("8O1")
        self.project_path = None
        self.dirty = False
        self._refresh_tables()
        self._sync_monitor_config()
        self._update_title()
        self.log("New project (factory defaults)")

    def open_project(self):
        if self.dirty and QMessageBox.question(
                self, "Open Project",
                "Discard unsaved changes?") != QMessageBox.StandardButton.Yes:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Open project", "", PROJECT_FILETYPES)
        if path:
            self._load_project_file(path)

    def save_project(self):
        if self.project_path is None:
            return self.save_project_as()
        try:
            save_project(self.project_path, self._collect_project())
            self.dirty = False
            self._update_title()
            self.log(f"Saved project {self.project_path}")
        except Exception as e:
            QMessageBox.critical(self, "Save failed", str(e))

    def save_project_as(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save project as", "", PROJECT_FILETYPES)
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        self.project_path = path
        self.save_project()

    # --------------------------------------------------------- JSON preset

    def export_json(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export command preset", "", PROJECT_FILETYPES)
        if not path:
            return
        try:
            save_project(path, self._collect_project())
            self.log(f"Exported preset to {path}")
        except Exception as e:
            QMessageBox.critical(self, "Export failed", str(e))

    def import_json(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import command preset", "", PROJECT_FILETYPES)
        if path:
            self._load_project_file(path)


MainWindow = PanelApp


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    win = PanelApp()
    win.resize(1100, 780)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
