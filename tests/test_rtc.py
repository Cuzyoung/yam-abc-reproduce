"""Physical Intelligence RTC mask and asynchronous scheduling tests."""

from __future__ import annotations

import sys
import threading
import types
from pathlib import Path

import numpy as np
import pytest

from yam_abc_reproduce.deploy.rtc import (
    RTC_MODE,
    inpainting_condition,
    project_chunk_to_joint_speed,
    soft_mask,
)

_MOLMOACT_YAM = (
    Path(__file__).resolve().parents[1]
    / "third_party"
    / "policy"
    / "molmoact2"
    / "examples"
    / "yam"
)
if str(_MOLMOACT_YAM) not in sys.path:
    sys.path.insert(0, str(_MOLMOACT_YAM))


def test_soft_mask_matches_pi_equation_5() -> None:
    weights = soft_mask(horizon=8, executed_steps=3, delay_steps=2)

    assert weights.dtype == np.float32
    np.testing.assert_array_equal(weights[:2], np.ones(2, dtype=np.float32))
    np.testing.assert_array_equal(weights[5:], np.zeros(3, dtype=np.float32))
    expected_middle = []
    for i in range(2, 5):
        c_i = (5 - i) / (5 - 2 + 1)
        expected_middle.append(c_i * np.expm1(c_i) / np.expm1(1.0))
    np.testing.assert_allclose(weights[2:5], expected_middle, rtol=1e-6)
    assert np.all(np.diff(weights) <= 0)


@pytest.mark.parametrize(
    ("horizon", "executed", "delay"),
    [(0, 0, 0), (8, 1, 2), (8, 7, 2), (8, 9, 0), (8, 2, -1)],
)
def test_soft_mask_rejects_infeasible_schedule(horizon, executed, delay) -> None:
    with pytest.raises(ValueError):
        soft_mask(horizon, executed, delay)


def test_inpainting_condition_aligns_remaining_actions() -> None:
    chunk = np.arange(8 * 2, dtype=np.float32).reshape(8, 2)
    targets, weights = inpainting_condition(chunk, executed_steps=3, delay_steps=1)

    np.testing.assert_array_equal(targets[:5], chunk[3:])
    np.testing.assert_array_equal(targets[5:], np.zeros((3, 2), dtype=np.float32))
    assert weights[0] == 1.0
    assert np.all(weights[5:] == 0.0)


def test_controller_projection_becomes_the_rtc_trajectory() -> None:
    # Two arms laid out as [joint, gripper, joint, gripper].  Only the joints
    # are projected, and every future row is reachable from the row before it.
    raw = np.array(
        [[1.0, 0.8, -1.0, 0.2], [1.0, 0.7, -1.0, 0.3], [1.0, 0.6, -1.0, 0.4]],
        dtype=np.float32,
    )
    projected, changed_rows, correction = project_chunk_to_joint_speed(
        raw,
        state=np.zeros(4, dtype=np.float32),
        joint_indices=[0, 2],
        max_joint_step=0.1,
    )

    np.testing.assert_allclose(projected[:, 0], [0.1, 0.2, 0.3], atol=1e-6)
    np.testing.assert_allclose(projected[:, 2], [-0.1, -0.2, -0.3], atol=1e-6)
    np.testing.assert_array_equal(projected[:, [1, 3]], raw[:, [1, 3]])
    np.testing.assert_array_equal(raw[:, 0], np.ones(3, dtype=np.float32))
    assert changed_rows == 3
    assert correction == pytest.approx(0.9)


def test_controller_projection_only_rewrites_unexecuted_suffix() -> None:
    raw = np.full((4, 2), 2.0, dtype=np.float32)
    projected, _, _ = project_chunk_to_joint_speed(
        raw,
        state=np.array([0.5, 0.0], dtype=np.float32),
        joint_indices=[0],
        max_joint_step=0.1,
        start_step=2,
    )

    np.testing.assert_array_equal(projected[:2], raw[:2])
    np.testing.assert_allclose(projected[2:, 0], [0.6, 0.7], atol=1e-6)


def _install_fake_openpi(monkeypatch, *, rtc_mode: str | None = RTC_MODE):
    class FakeWirePolicy:
        instance = None

        def __init__(self, host, port, api_key):
            type(self).instance = self
            self.metadata = {"chunk_length": 8, "state_dim": 2}
            if rtc_mode is not None:
                self.metadata["rtc_mode"] = rtc_mode
            self.calls = []
            self.guided_started = threading.Event()
            self.release_guided = threading.Event()
            self.reset_calls = 0

        def get_server_metadata(self):
            return self.metadata

        def infer(self, obs):
            self.calls.append(obs)
            if "action_condition" in obs:
                self.guided_started.set()
                assert self.release_guided.wait(timeout=2.0)
                rows = np.arange(100, 108, dtype=np.float32)
            else:
                rows = np.arange(8, dtype=np.float32)
            return {"actions": np.repeat(rows[:, None], 2, axis=1)}

        def reset(self):
            self.reset_calls += 1

    websocket_module = types.SimpleNamespace(WebsocketClientPolicy=FakeWirePolicy)
    package = types.ModuleType("openpi_client")
    package.websocket_client_policy = websocket_module
    monkeypatch.setitem(sys.modules, "openpi_client", package)
    return FakeWirePolicy


def _obs(step: int) -> dict:
    return {
        "state": np.array([step, -step], dtype=np.float32),
        "images": {},
        "prompt": "test",
    }


def test_pi_rtc_swaps_at_actual_delay_index(monkeypatch) -> None:
    fake_type = _install_fake_openpi(monkeypatch)
    from yam_abc_reproduce.deploy.client import WebsocketPolicyClient

    client = WebsocketPolicyClient(
        "127.0.0.1",
        8300,
        rtc=True,
        rtc_min_horizon=3,
        rtc_initial_delay_steps=1,
        rtc_delay_buffer_size=4,
    )
    wire = fake_type.instance
    try:
        # Seed chunk, then consume through a3.  The observation paired with step
        # 3 starts guided inference while a3 is dispatched.
        for step in range(4):
            np.testing.assert_array_equal(client.get_action(_obs(step)), [step, step])
        assert wire.guided_started.wait(timeout=2.0)

        request = wire.calls[1]
        np.testing.assert_array_equal(request["action_condition"][:5, 0], np.arange(3, 8))
        np.testing.assert_array_equal(request["action_condition"][5:], np.zeros((3, 2)))
        np.testing.assert_allclose(
            request["action_condition_weights"], soft_mask(8, 3, 1)
        )

        # One additional old action executes during inference.  From observation
        # step 3 through the completed calls, two timesteps elapsed (a3, a4), so
        # the first action after the swap must be new_chunk[2], never new_chunk[0].
        np.testing.assert_array_equal(client.get_action(_obs(4)), [4, 4])
        wire.release_guided.set()
        with client._condition:
            assert client._condition.wait_for(lambda: client._generation == 2, timeout=2.0)
        np.testing.assert_array_equal(client.get_action(_obs(5)), [102, 102])
    finally:
        wire.release_guided.set()
        client.reset()


def test_pi_rtc_conditions_on_controller_ready_chunk(monkeypatch) -> None:
    fake_type = _install_fake_openpi(monkeypatch)
    from yam_abc_reproduce.deploy.client import WebsocketPolicyClient

    client = WebsocketPolicyClient(
        "127.0.0.1",
        8300,
        rtc=True,
        rtc_min_horizon=3,
        rtc_initial_delay_steps=1,
    )
    # One arm laid out as [joint, gripper].  The fake policy asks the joint to
    # jump 1,2,... while the observed joint deliberately stays at zero.
    client.configure_execution_safety(arm_dims=[2], max_joint_step=0.1)
    wire = fake_type.instance
    stationary = {
        "state": np.zeros(2, dtype=np.float32),
        "images": {},
        "prompt": "test",
    }
    try:
        rows = [client.get_action(stationary) for _ in range(4)]
        np.testing.assert_allclose([row[0] for row in rows], [0.0, 0.1, 0.1, 0.1])
        assert wire.guided_started.wait(timeout=2.0)

        # The condition contains the speed-feasible continuation, not the raw
        # [3,4,5,6,7] targets that the downstream clamp would have replaced.
        request = wire.calls[1]
        np.testing.assert_allclose(
            request["action_condition"][:5, 0],
            [0.1, 0.2, 0.3, 0.4, 0.5],
            atol=1e-6,
        )
        # While that request is in flight, the scheduled suffix stays frozen to
        # the exact Aprev snapshot consumed by guided inference.
        np.testing.assert_allclose(client.get_action(stationary)[0], 0.2, atol=1e-6)
    finally:
        wire.release_guided.set()
        client.reset()


def test_pi_rtc_rejects_server_without_guidance(monkeypatch) -> None:
    _install_fake_openpi(monkeypatch, rtc_mode=None)
    from yam_abc_reproduce.deploy.client import WebsocketPolicyClient

    with pytest.raises(ValueError, match="does not advertise"):
        WebsocketPolicyClient("127.0.0.1", 8000, rtc=True)


def test_abc_server_forwards_pi_guidance_fields() -> None:
    from yam_abc_reproduce.deploy.servers.abc_server import build_infer

    class FakePolicy:
        kwargs = None

        def infer(self, obs, **kwargs):
            self.kwargs = kwargs
            return np.zeros((8, 2), dtype=np.float32)

    policy = FakePolicy()
    condition = np.arange(16, dtype=np.float32).reshape(8, 2)
    weights = soft_mask(8, 3, 1)
    result = build_infer(policy, ())(
        {
            "state": np.zeros(2, dtype=np.float32),
            "images": {},
            "prompt": "test",
            "action_condition": condition,
            "action_condition_weights": weights,
            "rtc_beta": 5.0,
        }
    )

    assert result["actions"].shape == (8, 2)
    np.testing.assert_array_equal(policy.kwargs["action_condition"], condition)
    np.testing.assert_array_equal(policy.kwargs["condition_weights"], weights)
    assert policy.kwargs["rtc_beta"] == 5.0


def test_molmoact_guided_flow_moves_to_weighted_target() -> None:
    torch = pytest.importorskip("torch")
    from molmoact_rtc import _RTCCondition, guided_action_flow_loop

    class FakeExpert:
        def forward_with_context(self, trajectory, conditioning, **kwargs):
            return torch.zeros_like(trajectory)

    class FakeFlowModel:
        config = types.SimpleNamespace(mask_action_dim_padding=False)

        def _require_action_expert(self):
            return FakeExpert()

        @staticmethod
        def _mask_action_dim_tensor(tensor, **kwargs):
            return tensor

    inputs = types.SimpleNamespace(
        trajectory=torch.zeros((1, 4, 2), dtype=torch.float32),
        modulations=[types.SimpleNamespace(conditioning=None)],
        context=None,
        action_dim_is_pad=None,
    )
    condition = _RTCCondition(
        target=np.ones((4, 2), dtype=np.float32),
        weights=np.array([1.0, 1.0, 0.0, 0.0], dtype=np.float32),
        beta=1.0,
    )

    result = guided_action_flow_loop(FakeFlowModel(), inputs, 1, condition)

    np.testing.assert_allclose(result[0, :2].numpy(), 1.0)
    np.testing.assert_allclose(result[0, 2:].numpy(), 0.0)


def test_molmoact_server_forwards_pi_guidance_fields() -> None:
    from yam_abc_reproduce.deploy.servers.molmoact_server import build_infer

    class FakePolicy:
        kwargs = None

        def predict(self, **kwargs):
            self.kwargs = kwargs
            return np.zeros((30, 14), dtype=np.float32)

    policy = FakePolicy()
    condition = np.zeros((30, 14), dtype=np.float32)
    weights = soft_mask(30, 15, 4)
    result = build_infer(policy, 10)(
        {
            "state": np.zeros(14, dtype=np.float32),
            "images": {
                "top": np.zeros((2, 2, 3), dtype=np.uint8),
                "left": np.zeros((2, 2, 3), dtype=np.uint8),
                "right": np.zeros((2, 2, 3), dtype=np.uint8),
            },
            "prompt": "put the red ball in the basket",
            "action_condition": condition,
            "action_condition_weights": weights,
            "rtc_beta": 5.0,
        }
    )

    assert result["actions"].shape == (30, 14)
    np.testing.assert_array_equal(policy.kwargs["action_condition"], condition)
    np.testing.assert_array_equal(policy.kwargs["condition_weights"], weights)
    assert policy.kwargs["rtc_beta"] == 5.0
