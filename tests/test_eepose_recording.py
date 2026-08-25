"""Optional EE pose recording and representation conventions."""

from __future__ import annotations

import json
from pathlib import Path

import mujoco
import numpy as np

from yam_abc_reproduce.data.recorder import EpisodeRecorder
from yam_abc_reproduce.data.schema import EpisodeMeta


def _empty_frames(cameras):
    return {camera.name: camera.read() for camera in cameras}


def test_recorder_saves_state_and_action_eepose(mock_station, mock_devices):
    units, cameras = mock_devices
    recorder = EpisodeRecorder(
        mock_station.save_root,
        mock_station,
        cameras,
        arm_names=[units[0].name],
    )
    recorder.start("pose", include_eepose=True)
    actions = {"left": np.array([0.1, -0.2, 0.3, 0.1, 0.2, -0.1, 0.7])}
    obs = {
        "left": {
            "joint_pos": np.array([0.0, -0.1, 0.2, 0.3, -0.2, 0.1]),
            "gripper_pos": np.array([0.8]),
        }
    }
    recorder.tick(actions, obs, _empty_frames(cameras))
    episode = Path(recorder.stop())

    for prefix in ("left", "action-left"):
        assert np.load(episode / f"{prefix}-ee_pos.npy").shape == (1, 3)
        rotm = np.load(episode / f"{prefix}-ee_rotm.npy").reshape(3, 3)
        quat_xyzw = np.load(episode / f"{prefix}-ee_quat.npy")[0]
        assert np.load(episode / f"{prefix}-ee_euler_xyz.npy").shape == (1, 3)
        transform = np.load(episode / f"{prefix}-ee_transform.npy")[0]
        assert np.allclose(rotm.T @ rotm, np.eye(3), atol=1e-9)
        assert np.isclose(np.linalg.det(rotm), 1.0, atol=1e-9)
        quat_wxyz = quat_xyzw[[3, 0, 1, 2]]
        quat_rotm = np.empty(9)
        mujoco.mju_quat2Mat(quat_rotm, quat_wxyz)
        assert np.allclose(quat_rotm.reshape(3, 3), rotm, atol=1e-9)
        assert np.allclose(transform[:3, :3], rotm)

    meta = EpisodeMeta.from_json(episode / "metadata.json")
    assert meta.extra["eepose"]["fields"]["*-ee_quat"]["order"] == "xyzw"
    raw_meta = json.loads((episode / "metadata.json").read_text())
    assert "each arm's own" in raw_meta["extra"]["eepose"]["reference_frame"]


def test_recorder_can_leave_eepose_disabled(mock_station, mock_devices):
    units, cameras = mock_devices
    recorder = EpisodeRecorder(
        mock_station.save_root,
        mock_station,
        cameras,
        arm_names=[units[0].name],
    )
    recorder.start("joints_only", include_eepose=False)
    recorder.tick(
        {"left": np.zeros(7)},
        {"left": {"joint_pos": np.zeros(6), "gripper_pos": np.ones(1)}},
        _empty_frames(cameras),
    )
    episode = Path(recorder.stop())
    assert not list(episode.glob("*-ee_*.npy"))
    meta = EpisodeMeta.from_json(episode / "metadata.json")
    assert meta.extra["controller_tracking"]["controller_joint"] == "controller-<arm>-joint"


def test_eepose_failure_keeps_raw_episode_complete(mock_station, mock_devices, monkeypatch):
    """FK is derived data: its failure must never discard joint/video collection."""
    units, cameras = mock_devices
    recorder = EpisodeRecorder(
        mock_station.save_root,
        mock_station,
        cameras,
        arm_names=[units[0].name],
    )
    recorder.start("fk_failure", include_eepose=True)
    recorder.tick(
        {"left": np.zeros(7)},
        {"left": {"joint_pos": np.zeros(6), "gripper_pos": np.ones(1)}},
        _empty_frames(cameras),
    )

    def fail(*_args, **_kwargs):
        raise RuntimeError("synthetic FK failure")

    monkeypatch.setattr("yam_abc_reproduce.data.eepose.add_eepose_buffers", fail)
    episode = Path(recorder.stop())
    assert (episode / "write_complete.flag").exists()
    assert np.load(episode / "left-joint_pos.npy").shape == (1, 6)
    meta = EpisodeMeta.from_json(episode / "metadata.json")
    assert meta.extra["eepose"]["saved"] is False
    assert "synthetic FK failure" in meta.extra["eepose"]["error"]
    assert recorder.is_saving is False
