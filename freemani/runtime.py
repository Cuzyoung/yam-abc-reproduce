"""Factories that wire a StationConfig into robot, teleop, and cameras."""

from __future__ import annotations

from dataclasses import dataclass

from .camera.interface import CameraDriver, CameraMode
from .camera.mock_camera import MockCamera
from .config import (
    RobotUnitConfig,
    StationConfig,
    controller_channel,
    is_passive_gello,
    robot_channel,
)
from .robot.interface import RobotInterface, TeleopAgent
from .robot.mock_robot import MockRobot, MockTeleop


@dataclass
class ArmUnit:
    """One driven teleop pair: a follower robot + its teleop agent (the agent
    holds the leader). ``name`` is the schema prefix used when recording."""

    name: str
    robot: RobotInterface
    agent: TeleopAgent


def _arm_name(robot_type: str) -> str:
    """Schema prefix from a robot type: yam_left -> left, yam_right -> right."""
    return robot_type.replace("yam_lead_", "").replace("yam_", "") or "left"


def build_arm_units(cfg: StationConfig, mock: bool = False) -> list[ArmUnit]:
    """Build one ArmUnit per configured robot (+ the controller bound to it).

    Multi-arm: every ``cfg.robot.robots`` entry becomes a driven pair. Each
    device's type maps to its CAN bus; leader->follower is an identity map (both are YAM arms). 
    """
    n = cfg.robot.num_arm_joints
    robots = cfg.robot.robots or [RobotUnitConfig()]

    if mock or cfg.robot.type == "mock":
        units = []
        for r in robots:
            robot = MockRobot(num_arm_joints=n)
            units.append(ArmUnit(_arm_name(r.type), robot, MockTeleop(robot, num_arm_joints=n)))
        return units

    # Hardware path: the single i2rt boundary.
    from .robot.yam_adapter import YamLeaderArm, YamRobot, YamTeleop

    def _build_leader(controller):
        """Build the right leader driver for the controller. A passive GELLO is a
        motorless encoder arm (PassiveGelloLeader); a yam_lead_* is a motorized YAM
        arm read through i2rt (YamLeaderArm)."""
        channel = controller_channel(controller.type)
        if is_passive_gello(controller.type):
            from .robot.passive_gello import PassiveGelloLeader

            grip = cfg.robot.leader_gripper
            # Home zero lives in each encoder's EEPROM (calibrate_gello.py zero)
            return PassiveGelloLeader(
                channel=channel,
                num_arm_joints=n,
                gripper_config=tuple(grip) if grip else (n, 0.7, 0.0),
                joint_signs=cfg.robot.leader_joint_signs,
            )
        return YamLeaderArm(
            channel=channel,
            num_arm_joints=n,
            arm_type=cfg.robot.arm_type,
            gripper_type=cfg.robot.leader_gripper_type,
            ee_mass=cfg.robot.ee_mass,
            bilateral_kp=cfg.robot.bilateral_kp,
        )

    # Build each pair, tearing down anything already opened if a later build fails
    units: list[ArmUnit] = []
    opened: list = []  # every device with a stop(), in open order
    for r in robots:
        controller = cfg.robot.controller_for(r)
        passive = is_passive_gello(controller.type)
        try:
            follower = YamRobot(
                channel=robot_channel(r.type),
                gripper_type=r.gripper,
                num_arm_joints=n,
                arm_type=cfg.robot.arm_type,
                ee_mass=cfg.robot.ee_mass,
            )
            opened.append(follower)
            leader = _build_leader(controller)
            opened.append(leader)
        except Exception as exc:
            for d in reversed(opened):
                try:
                    d.stop()
                except Exception:
                    pass
            raise RuntimeError(
                f"failed to build arm {_arm_name(r.type)!r} "
                f"(follower={r.type}->{robot_channel(r.type)}, "
                f"leader={controller.type}->{controller_channel(controller.type)}): {exc}"
            ) from exc
        # Passive GELLO has no motors: force bilateral off regardless of config.
        kp = 0.0 if passive else cfg.robot.bilateral_kp
        agent = YamTeleop(leader=leader, follower=follower, bilateral_kp=kp)
        units.append(ArmUnit(_arm_name(r.type), follower, agent))
    return units


def build_cameras_from_config(cfg: StationConfig, mock: bool = False) -> list[CameraDriver]:
    if mock or cfg.robot.type == "mock":
        cams = cfg.cameras or [
            None
        ]  # default to a single mock top camera if none configured
        out: list[CameraDriver] = []
        for i, c in enumerate(cams):
            if c is None:
                out.append(MockCamera(name="top", role="top"))
            else:
                mode = CameraMode(c.mode)
                out.append(
                    MockCamera(name=c.name, role=c.role, mode=mode, width=c.width, height=c.height)
                )
        return out

    from .camera.registry import build_cameras

    return build_cameras(cfg.cameras)
