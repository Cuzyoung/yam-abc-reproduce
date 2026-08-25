"""Per-episode output destination can change without rebuilding teleop."""

from pathlib import Path

import numpy as np
import pytest

from yam_abc_reproduce.config import RobotConfig, StationConfig, apply_station_form
from yam_abc_reproduce.data.recorder import EpisodeRecorder
from yam_abc_reproduce.gui.session import CollectSession


def test_live_session_recording_uses_new_save_root(tmp_path):
    old_root = tmp_path / "old"
    new_root = tmp_path / "new"
    cfg = StationConfig(
        robot=RobotConfig(type="mock", num_arm_joints=6),
        cameras=[],
        save_root=str(old_root),
        data_format="default",
    )
    session = CollectSession(cfg, mock=True)
    session.recorder = EpisodeRecorder(old_root, cfg, cameras=[], arm_names=["left"])

    episode = Path(
        session.start_recording(
            "new_root_task",
            include_eepose=False,
            save_root=str(new_root),
            data_format="default",
        )
    )
    session.recorder.tick(
        {"left": np.zeros(7)},
        {"left": {"joint_pos": np.zeros(6), "gripper_pos": np.ones(1)}},
        {},
    )
    stopped = session.stop_recording()

    assert new_root.resolve() in episode.parents
    assert Path(stopped["path"]) == episode
    assert (episode / "write_complete.flag").exists()
    assert not old_root.exists()
    assert session.cfg.save_root == str(new_root)
    assert session.list_episodes() == [str(episode)]


def test_physical_button_uses_options_synced_after_go_live(tmp_path):
    """The teaching-handle button has no browser payload, so it must use the
    latest options already synchronized into the live session."""
    old_root = tmp_path / "old"
    new_root = tmp_path / "new"
    cfg = StationConfig(
        robot=RobotConfig(type="mock", num_arm_joints=6),
        cameras=[],
        save_root=str(old_root),
        data_format="default",
        task_name="button_task",
    )
    session = CollectSession(cfg, mock=True)
    session.recorder = EpisodeRecorder(old_root, cfg, cameras=[], arm_names=["left"])

    # Mirrors POST /api/collect/recording-options, which the browser now sends
    # while the user types rather than only after the field loses focus.
    session.cfg.save_root = str(new_root)
    session.recorder.save_root = new_root
    session.record_eepose = False
    session.toggle_record()
    session.recorder.tick(
        {"left": np.zeros(7)},
        {"left": {"joint_pos": np.zeros(6), "gripper_pos": np.ones(1)}},
        {},
    )
    session.toggle_record()
    assert session.wait_for_episode_save(timeout=5)

    assert session.last_episode_path is not None
    episode = Path(session.last_episode_path)
    assert new_root.resolve() in episode.parents
    assert (episode / "write_complete.flag").exists()
    assert not old_root.exists()


@pytest.mark.parametrize("task_name", ["", " ", "unknown", "UNKNOWN", "unknow"])
def test_physical_button_refuses_unset_task_and_requests_gui_prompt(tmp_path, task_name):
    cfg = StationConfig(
        robot=RobotConfig(type="mock", num_arm_joints=6),
        cameras=[],
        save_root=str(tmp_path),
        data_format="default",
        task_name=task_name,
    )
    session = CollectSession(cfg, mock=True)
    session.recorder = EpisodeRecorder(tmp_path, cfg, cameras=[], arm_names=["left"])

    session.toggle_record()

    assert not session.recorder.is_recording
    assert session.record_task_required is True
    assert session.record_task_request_id == 1
    status = session.status()
    assert status["record_task_required"] is True
    assert status["record_task_request_id"] == 1


@pytest.mark.parametrize("task_name", ["", "unknown", "unknow"])
def test_start_recording_rejects_unset_task_placeholders(tmp_path, task_name):
    cfg = StationConfig(
        robot=RobotConfig(type="mock", num_arm_joints=6),
        cameras=[],
        save_root=str(tmp_path),
        data_format="default",
    )
    session = CollectSession(cfg, mock=True)
    session.recorder = EpisodeRecorder(tmp_path, cfg, cameras=[], arm_names=["left"])

    with pytest.raises(ValueError, match="set a Task name"):
        session.start_recording(task_name)

    assert not session.recorder.is_recording


def test_blank_station_form_clears_stale_task_name():
    cfg = StationConfig(
        robot=RobotConfig(type="mock", num_arm_joints=6),
        cameras=[],
        task_name="previous_task",
    )

    updated = apply_station_form(cfg, {"task_name": "   "})

    assert updated.task_name == ""
