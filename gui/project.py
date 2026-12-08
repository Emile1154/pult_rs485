"""Project file serialization for the panel configuration GUI.

A project stores the connection parameters, the system settings and all
9 command configurations in a JSON file so a user can reopen an existing
configuration and write it to a device.
"""

import json
import os
import sys
from dataclasses import dataclass, field

try:
    from .modbus_client import (
        CommandConfig, SystemSettings, default_commands,
        COMMAND_META, MAX_REQUESTS, DEFAULT_PANEL_ID, DEFAULT_MAX_SPEED)
except ImportError:  # running as a plain script: python3 gui/app.py
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from modbus_client import (
        CommandConfig, SystemSettings, default_commands,
        COMMAND_META, MAX_REQUESTS, DEFAULT_PANEL_ID, DEFAULT_MAX_SPEED)

PROJECT_VERSION = 1


class ProjectError(Exception):
    pass


@dataclass
class ProjectConfig:
    name:  str = ""
    notes: str = ""
    connection: dict = field(default_factory=lambda: {
        "port": "",
        "baudrate": 9600,
        "parity": "8O1",
        "panel_id": DEFAULT_PANEL_ID,
        "timeout": 1.0,
    })
    system_settings: dict = field(default_factory=lambda: {
        "panel_id":    DEFAULT_PANEL_ID,
        "max_speed":   DEFAULT_MAX_SPEED,
        "baud_code":   0,
        "parity_code": 2,
    })
    commands: list = field(default_factory=default_commands)

    def to_dict(self) -> dict:
        return {
            "project_version": PROJECT_VERSION,
            "name":  self.name,
            "notes": self.notes,
            "connection": {
                "port":     str(self.connection.get("port", "")),
                "baudrate": int(self.connection.get("baudrate", 9600)),
                "parity":   str(self.connection.get("parity", "8O1")),
                "panel_id": int(self.connection.get("panel_id", DEFAULT_PANEL_ID)),
                "timeout":  float(self.connection.get("timeout", 1.0)),
            },
            "system_settings": {
                "panel_id":    int(self.system_settings.get("panel_id", DEFAULT_PANEL_ID)),
                "max_speed":   int(self.system_settings.get("max_speed", DEFAULT_MAX_SPEED)),
                "baud_code":   int(self.system_settings.get("baud_code", 0)),
                "parity_code": int(self.system_settings.get("parity_code", 2)),
            },
            "commands": [
                dict(index=i, key=COMMAND_META[i][1], **cmd.to_dict())
                for i, cmd in enumerate(self.commands)
            ],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ProjectConfig":
        if not isinstance(d, dict):
            raise ProjectError("project file is not a JSON object")
        version = d.get("project_version")
        if version != PROJECT_VERSION:
            raise ProjectError(
                f"unsupported project_version {version!r} "
                f"(expected {PROJECT_VERSION})")
        cmds_raw = d.get("commands")
        if not isinstance(cmds_raw, list) or len(cmds_raw) != MAX_REQUESTS:
            raise ProjectError(
                f"project must contain exactly {MAX_REQUESTS} commands")
        commands = [CommandConfig.from_dict(c) for c in cmds_raw]
        proj = cls(
            name=str(d.get("name", "")),
            notes=str(d.get("notes", "")),
            commands=commands,
        )
        conn = d.get("connection") or {}
        proj.connection.update({k: conn[k] for k in proj.connection
                                if k in conn})
        ss = d.get("system_settings") or {}
        proj.system_settings.update({k: ss[k] for k in proj.system_settings
                                     if k in ss})
        return proj


def save_project(path: str, project: ProjectConfig):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(project.to_dict(), f, indent=2)


def load_project(path: str) -> ProjectConfig:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        raise ProjectError(f"invalid JSON: {e}") from e
    return ProjectConfig.from_dict(data)
