"""Configuration dataclasses and a minimal YAML loader.

Deliberately plain: no ``_target_`` reflection magic. Configs are dataclasses;
the loader fills them from YAML dicts, ignoring unknown keys so a config file
can carry extra documentation fields without breaking.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

import yaml

# --- configurable option sets ---
CONTROLLER_TYPE_OPTIONS = [
    "yam_lead_left",
    "yam_lead_right",
    "passive_gello_left",
    "passive_gello_right",
]
ROBOT_TYPE_OPTIONS = ["yam_left", "yam_right"]
GRIPPER_OPTIONS = ["linear_4310", "linear_3507", "crank_4310", "flexible_4310"]
CAMERA_TYPE_OPTIONS = [
    {"value": "realsense", "label": "RealSense"},
    {"value": "decxin_mono", "label": "Decxin Mono"},
    {"value": "decxin_stereo", "label": "Decxin Stereo"},
]
CAMERA_ROLE_OPTIONS = ["top", "left", "right", "wrist"]
FORMAT_OPTIONS = ["default"]

# Which CAN bus each device identity maps to. The operator picks controller/robot
# *types* in the GUI; the udev channel names stay a station-setup detail derived here.
# A controller (leader/teaching arm) drives a robot (follower arm).
_CONTROLLER_CHANNELS = {
    "yam_lead_left": "can_lead_l",
    "yam_lead_right": "can_lead_r",
    # Passive GELLO leaders reuse the same leader CAN buses.
    "passive_gello_left": "can_lead_l",
    "passive_gello_right": "can_lead_r",
}
_ROBOT_CHANNELS = {"yam_left": "can_left", "yam_right": "can_right"}


def controller_channel(controller_type: str) -> str:
    return _CONTROLLER_CHANNELS.get(controller_type, "can_lead_l")


def is_passive_gello(controller_type: str) -> bool:
    """Whether a controller type is a passive-encoder GELLO (no motors) rather
    than a motorized YAM lead arm. Drives which leader driver is built."""
    return controller_type.startswith("passive_gello")


def robot_channel(robot_type: str) -> str:
    return _ROBOT_CHANNELS.get(robot_type, "can_left")


def _from_dict(cls, data: dict[str, Any]):
    """Build a dataclass from a dict, ignoring keys that aren't fields."""
    known = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class RobotUnitConfig:
    """A follower robot arm and the gripper mounted on it. Its CAN channel is
    derived from ``type`` via ``robot_channel``."""

    type: str = "yam_left"
    gripper: str = "linear_4310"


@dataclass
class ControllerConfig:
    """A teleop controller (leader / teaching arm) and the robot it controls
    (by robot ``type``). Its CAN channel is derived from ``type``."""

    type: str = "yam_lead_left"
    controls: str = "yam_left"


def _default_robots() -> list[RobotUnitConfig]:
    return [
        RobotUnitConfig("yam_left", "linear_4310"),
        RobotUnitConfig("yam_right", "linear_4310"),
    ]


def _default_controllers() -> list[ControllerConfig]:
    return [
        ControllerConfig("yam_lead_left", "yam_left"),
        ControllerConfig("yam_lead_right", "yam_right"),
    ]


@dataclass
class RobotConfig:
    type: str = "yam"  # "yam" | "mock"
    arm_name: str = "left"  # schema prefix for the single follower arm
    arm_type: str = "yam"  # i2rt ArmType: "yam" | "yam_pro" | "yam_ultra" | "big_yam"
    num_arm_joints: int = 6  # arm DOFs, excluding the gripper
    gripper_type: str = "linear_4310"  # follower's powered gripper (fallback)
    leader_gripper_type: str = "yam_teaching_handle"
    ee_mass: float | None = None  # override link_6 mass (kg) for i2rt gravity comp
    follower_channel: str = "can_left"
    leader_channel: str = "can_lead_l"
    # Bilateral force feedback: leader PD gain scale (0 = free-floating leader on
    # gravity comp; >0 commands the leader toward the follower pose for haptics).
    # Ignored for passive-GELLO leaders, which have no motors to drive.
    bilateral_kp: float = 0.0
    # Passive-GELLO leader calibration (used only when the controller type is a
    # ``passive_gello_*``). Arm encoders are device ids 0..num_arm_joints-1; the
    # gripper is a separate encoder. ``leader_joint_signs`` has length
    # num_arm_joints+1 (arm joints then gripper), applied as ``angle = sign*raw``.
    # The home zero is stored in each encoder's EEPROM (``calibrate_gello.py zero``),
    # so there is no software offset. ``leader_gripper`` is
    # ``[device_id, closed_rad, open_rad]``.
    leader_joint_signs: list[int] | None = None
    leader_gripper: list[float] | None = None
    # Operator-configurable robots + controllers (GUI Station rail). Leader->follower
    # is an identity map (both are YAM arms), so no per-joint signs/offsets are
    # needed. The runtime drives robots[0] and the controller bound to it.
    robots: list[RobotUnitConfig] = field(default_factory=_default_robots)
    controllers: list[ControllerConfig] = field(default_factory=_default_controllers)

    def active_robot(self) -> RobotUnitConfig:
        return self.robots[0] if self.robots else RobotUnitConfig()

    def controller_for(self, robot: RobotUnitConfig) -> ControllerConfig:
        """The controller that drives ``robot`` (matched by robot type), falling
        back to the first controller if the binding can't be resolved."""
        for c in self.controllers:
            if c.controls == robot.type:
                return c
        return self.controllers[0] if self.controllers else ControllerConfig()


@dataclass
class CameraConfig:
    name: str
    type: str  # "decxin_mono" | "decxin_stereo" | "realsense" | "mock"
    role: str  # "top" | "left" | "right" | "wrist"
    mode: str = "mono"  # "mono" | "stereo"
    serial: str | None = None
    width: int = 640
    height: int = 480
    fps: int = 30
    enable_depth: bool = False


@dataclass
class StationConfig:
    robot: RobotConfig = field(default_factory=RobotConfig)
    cameras: list[CameraConfig] = field(default_factory=list)
    control_hz: float = 30.0
    save_root: str = "data/episodes"
    task_name: str = "pick_and_place"
    data_format: str = "default"  # default on-disk format for new episodes


def load_yaml(path: str | Path) -> dict[str, Any]:
    with open(path) as f:
        return yaml.safe_load(f) or {}


def build_station_config(
    station_path: str | Path,
    cameras_path: str | Path | None = None,
) -> StationConfig:
    """Load a station YAML (and optional cameras YAML) into a StationConfig."""
    raw = load_yaml(station_path)

    raw_robot = raw.get("robot", {})
    robot = _from_dict(RobotConfig, raw_robot)
    if raw_robot.get("controllers"):
        robot.controllers = [_from_dict(ControllerConfig, c) for c in raw_robot["controllers"]]
    if raw_robot.get("robots"):
        robot.robots = [_from_dict(RobotUnitConfig, r) for r in raw_robot["robots"]]
    _types = [r.type for r in robot.robots]
    _dups = sorted({t for t in _types if _types.count(t) > 1})
    if _dups:
        raise ValueError(f"duplicate robot type(s) {_dups} in config; each robot needs a distinct type")

    cam_dicts = raw.get("cameras")
    if not cam_dicts:
        cpath = cameras_path or raw.get("cameras_config")
        if cpath:
            craw = load_yaml(cpath)
            cam_dicts = craw.get("cameras", craw if isinstance(craw, list) else [])
        else:
            cam_dicts = []
    cameras = [_from_dict(CameraConfig, c) for c in cam_dicts]

    station = _from_dict(StationConfig, raw)
    station.robot = robot
    station.cameras = cameras
    return station


def _mode_for_camera(cam_type: str) -> str:
    return "stereo" if cam_type == "decxin_stereo" else "mono"


def apply_station_form(base: StationConfig, form: dict[str, Any]) -> StationConfig:
    """Overlay the operator-editable fields from the GUI Station rail onto a base
    config, preserving station calibration (joint signs/offsets, arm_type,
    num_arm_joints, control_hz, camera serials/resolution) that the rail doesn't expose.

    Editable: robots (type + gripper), controllers (type + controlled robot),
    camera list (name/role/type), output format, save_root, task name.
    """
    import copy

    cfg = copy.deepcopy(base)

    robots = form.get("robots") or []
    if robots:
        cfg.robot.robots = [
            RobotUnitConfig(
                type=r.get("type", "yam_left"), gripper=r.get("gripper", "linear_4310")
            )
            for r in robots
        ]

    controllers = form.get("controllers") or []
    if controllers:
        cfg.robot.controllers = [
            ControllerConfig(
                type=c.get("type", "yam_lead_left"),
                controls=c.get("controls", "yam_left"),
            )
            for c in controllers
        ]

    cams = form.get("cameras")
    if cams is not None:
        by_name = {c.name: c for c in base.cameras}
        new_cams = []
        for c in cams:
            name = c.get("name", "cam")
            prev = by_name.get(name)
            cam_type = c.get("type", "realsense")
            # A serial identifies a device within one family (decxin: ID_SERIAL_SHORT;
            # realsense: S/N), so a base serial is only meaningful if the type is
            # unchanged. When the rail switches a camera to a different type, carrying
            # the old serial would point the new driver at a non-existent device (a
            # masked open failure); drop it so the driver falls back to discovery.
            keep = prev if (prev and prev.type == cam_type) else None
            # The rail now exposes the serial (picked from live hardware via
            # /api/cameras/detect), so a form-supplied serial wins over the base's.
            form_serial = (c.get("serial") or "").strip() or None
            new_cams.append(
                CameraConfig(
                    name=name,
                    role=(c.get("role") or (prev.role if prev else None) or name),
                    type=cam_type,
                    mode=_mode_for_camera(cam_type),
                    serial=(form_serial if form_serial else (keep.serial if keep else None)),
                    width=(keep.width if keep else 640),
                    height=(keep.height if keep else 480),
                    fps=(keep.fps if keep else 30),
                    enable_depth=(keep.enable_depth if keep else False),
                )
            )
        cfg.cameras = new_cams

    if form.get("data_format"):
        cfg.data_format = form["data_format"]
    if form.get("save_root"):
        cfg.save_root = form["save_root"]
    if form.get("task_name") is not None:
        cfg.task_name = form["task_name"] or cfg.task_name
    return cfg


_CAMERAS_YAML_HEADER = """\
# Camera roster for a YAM-ABC-Reproduce station.
#
# type:    decxin_mono | decxin_stereo | realsense | mock
# role:    top | left | right | wrist   (logical placement; drives schema keys)
# mode:    mono | stereo
# serial:  device serial for stable selection (decxin: ID_SERIAL_SHORT; realsense: S/N)
#
# Managed by the GUI Station rail: Preview detects live serials and saves them here.
# `yam_abc_reproduce cameras` also lists connected devices with their serials.
"""


def _camera_to_dict(cam: CameraConfig) -> dict[str, Any]:
    """One cameras.yaml entry, fields ordered for readability; ``enable_depth`` is
    RealSense-only so it's omitted for other types."""
    d: dict[str, Any] = {
        "name": cam.name,
        "type": cam.type,
        "role": cam.role,
        "mode": cam.mode,
        "serial": cam.serial,
        "width": cam.width,
        "height": cam.height,
        "fps": cam.fps,
    }
    if cam.type == "realsense":
        d["enable_depth"] = cam.enable_depth
    return d


def dump_cameras_yaml(cameras: list[CameraConfig]) -> str:
    """Serialize a camera roster to cameras.yaml text (header + ``cameras:`` list)."""
    body = yaml.safe_dump(
        {"cameras": [_camera_to_dict(c) for c in cameras]},
        sort_keys=False,
        default_flow_style=False,
        allow_unicode=True,
    )
    return _CAMERAS_YAML_HEADER + "\n" + body


def save_cameras_yaml(path: str | Path, cameras: list[CameraConfig]) -> bool:
    """Write the roster to ``path`` iff it differs from what's already there (so a
    repeated Preview click doesn't churn the file). Returns True if written."""
    text = dump_cameras_yaml(cameras)
    p = Path(path)
    try:
        if p.exists() and p.read_text() == text:
            return False
    except OSError:
        pass
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return True
