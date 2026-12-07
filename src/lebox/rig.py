"""The rig file: which arm, which cameras and which box, written down once.

A recording or test command needs a dozen facts about the hardware: three
serial ports, two calibration names, the cameras. They do not change from
one session to the next, so they live in one small file, ``~/.lebox/rig.yaml``,
and the short commands (``lebox-teleop``) read it::

    follower: {type: so101_follower, port: /dev/serial/by-id/usb-..., id: follower}
    leader:   {type: so101_leader,   port: /dev/serial/by-id/usb-..., id: leader}
    box:      {port: /dev/serial/by-id/usb-...}
    cameras:
      front: {type: opencv, index_or_path: /dev/video4, width: 640, height: 480, fps: 30}
    hub_user: fysical        # leave out to keep datasets on this computer
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .calibration import lebox_home


class RigError(Exception):
    """The rig file is missing or does not say what a command needs."""


@dataclass(frozen=True)
class Rig:
    follower: Mapping[str, Any]
    leader: Mapping[str, Any]
    box_port: str
    cameras: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    hub_user: str | None = None
    board_id: str = "box"

    @property
    def cameras_flag(self) -> str:
        """The cameras the way LeRobot's ``--robot.cameras`` flag wants them."""
        inner = ", ".join(
            f"{name}: {{{', '.join(f'{key}: {value}' for key, value in settings.items())}}}"
            for name, settings in self.cameras.items()
        )
        return "{ " + inner + " }"


def rig_path() -> Path:
    return lebox_home() / "rig.yaml"


def _arm(data: Mapping[str, Any], key: str, path: Path) -> Mapping[str, Any]:
    arm = data.get(key)
    if not isinstance(arm, Mapping) or not all(arm.get(name) for name in ("type", "port", "id")):
        raise RigError(
            f"{path}: '{key}' needs a type, a port and an id, for example {{type: so101_{key}, port: /dev/ttyACM0, id: {key}}}"
        )
    return dict(arm)


def load_rig(path: Path | str | None = None) -> Rig:
    path = Path(path) if path is not None else rig_path()
    if not path.is_file():
        raise RigError(
            f"no rig file at {path}. It lists the arm's and the box's ports once; see docs/lerobot.md for how to write it."
        )
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise RigError(f"{path} is not valid YAML: {exc}") from None
    if not isinstance(data, Mapping):
        raise RigError(f"{path} must hold a mapping with follower, leader and box")
    box = data.get("box")
    if not isinstance(box, Mapping) or not box.get("port"):
        raise RigError(f"{path}: 'box' needs the port of the LeBox servo adapter, for example {{port: /dev/ttyACM1}}")
    cameras = data.get("cameras") or {}
    if not isinstance(cameras, Mapping) or not all(isinstance(settings, Mapping) for settings in cameras.values()):
        raise RigError(f"{path}: 'cameras' must map a camera name to its settings")
    ports = [_arm(data, "follower", path)["port"], _arm(data, "leader", path)["port"], box["port"]]
    if len(set(ports)) != 3:
        raise RigError(f"{path}: the follower, the leader and the box must each have their own port")
    return Rig(
        follower=_arm(data, "follower", path),
        leader=_arm(data, "leader", path),
        box_port=str(box["port"]),
        cameras={name: dict(settings) for name, settings in cameras.items()},
        hub_user=data.get("hub_user") or None,
        board_id=str(box.get("board_id", "box")),
    )
