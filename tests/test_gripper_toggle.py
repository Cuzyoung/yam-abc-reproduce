"""Teaching-handle trigger modes for YAM teleoperation."""

import numpy as np
import pytest

from yam_abc_reproduce.robot.yam_adapter import YamTeleop


class _Leader:
    def __init__(self) -> None:
        self.trigger = 1.0

    def get_state(self):
        return np.zeros(6), self.trigger, [False, False]

    def command_arm(self, arm_joints):
        pass


class _Follower:
    def __init__(self, gripper: float = 1.0) -> None:
        self.position = np.concatenate((np.zeros(6), [gripper]))
        self.commands: list[np.ndarray] = []

    def num_dofs(self):
        return 7

    def get_joint_pos(self):
        return self.position.copy()

    def command_joint_pos(self, command):
        self.position = np.asarray(command, dtype=np.float64).copy()
        self.commands.append(self.position)

    def stop(self):
        pass


def _tick(agent: YamTeleop, leader: _Leader, trigger: float) -> float:
    leader.trigger = trigger
    agent.read_inputs()
    command = agent.act({"joint_pos": np.zeros(6)})
    return float(command[-1])


def test_toggle_squeeze_closes_then_next_squeeze_opens() -> None:
    leader = _Leader()
    follower = _Follower(gripper=1.0)
    agent = YamTeleop(leader, follower, gripper_mode="toggle")
    agent.engage(steps=1, dt=0.0)

    assert _tick(agent, leader, 1.0) == 1.0
    assert _tick(agent, leader, 0.34) == 0.0
    assert _tick(agent, leader, 0.0) == 0.0
    assert _tick(agent, leader, 0.50) == 0.0
    assert _tick(agent, leader, 0.70) == 0.0
    assert _tick(agent, leader, 0.34) == 1.0


def test_toggle_engage_keeps_current_follower_gripper_and_requires_release() -> None:
    leader = _Leader()
    leader.trigger = 0.0
    follower = _Follower(gripper=0.0)
    agent = YamTeleop(leader, follower, gripper_mode="toggle")
    agent.engage(steps=1, dt=0.0)

    assert follower.commands[-1][-1] == 0.0
    assert _tick(agent, leader, 0.0) == 0.0
    assert _tick(agent, leader, 1.0) == 0.0
    assert _tick(agent, leader, 0.0) == 1.0


def test_analog_mode_still_tracks_intermediate_trigger_values() -> None:
    leader = _Leader()
    follower = _Follower()
    agent = YamTeleop(leader, follower, gripper_mode="analog")

    assert _tick(agent, leader, 0.42) == pytest.approx(0.42)


def test_toggle_close_can_ramp_without_reducing_final_hold_target() -> None:
    leader = _Leader()
    follower = _Follower(gripper=1.0)
    agent = YamTeleop(
        leader,
        follower,
        gripper_mode="toggle",
        control_hz=4.0,
        gripper_close_duration_s=1.0,
    )
    agent.engage(steps=1, dt=0.0)

    assert _tick(agent, leader, 0.34) == pytest.approx(0.75)
    assert _tick(agent, leader, 0.0) == pytest.approx(0.50)
    assert _tick(agent, leader, 0.0) == pytest.approx(0.25)
    assert _tick(agent, leader, 0.0) == pytest.approx(0.0)
    assert _tick(agent, leader, 0.70) == pytest.approx(0.0)
    assert _tick(agent, leader, 0.34) == pytest.approx(1.0)


def test_unknown_gripper_mode_is_rejected() -> None:
    with pytest.raises(ValueError, match="gripper_mode"):
        YamTeleop(_Leader(), _Follower(), gripper_mode="pulse")
