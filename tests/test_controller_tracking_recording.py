"""MIT controller-input versus follower-achieved diagnostic recording."""

from __future__ import annotations

import numpy as np

from yam_abc_reproduce.data.formats import get_reader
from yam_abc_reproduce.data.schema import (
    action_joint_key,
    controller_joint_key,
    controller_timestamp_key,
    feedback_timestamp_key,
    joint_pos_key,
)
from yam_abc_reproduce.teleop.loop import ControlLoop


def test_episode_keeps_action_and_adds_controller_tracking(mock_station, mock_devices):
    units, cameras = mock_devices
    loop = ControlLoop(units, cameras, control_hz=mock_station.control_hz)
    path = loop.run_for(
        seconds=0.1,
        record_task="controller_gap",
        save_root=mock_station.save_root,
        station=mock_station,
    )

    meta, buffers = get_reader("default").read_episode(path)
    n = meta.num_frames
    assert buffers[action_joint_key("left")].shape == (n, 6)
    assert buffers[controller_joint_key("left")].shape == (n, 6)
    assert buffers[joint_pos_key("left")].shape == (n, 6)
    assert buffers[controller_timestamp_key("left")].shape == (n,)
    assert buffers[feedback_timestamp_key("left")].shape == (n,)
    assert np.issubdtype(buffers[controller_timestamp_key("left")].dtype, np.integer)
    assert np.issubdtype(buffers[feedback_timestamp_key("left")].dtype, np.integer)
    assert np.all(np.diff(buffers[controller_timestamp_key("left")]) >= 0)
    assert np.all(np.diff(buffers[feedback_timestamp_key("left")]) >= 0)
    assert meta.extra["controller_tracking"]["achieved_joint"] == "<arm>-joint_pos"
