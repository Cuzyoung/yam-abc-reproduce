"""Client that talks to a policy server over the openpi websocket protocol.

Thin wrapper over ``openpi_client.WebsocketClientPolicy`` that adds:

  * open-loop action chunking -- query the server only every
    ``open_loop_horizon`` control steps and replay the cached chunk in
    between, so a slow VLA (100-300 ms/chunk) still drives a 30 Hz loop.
  * optional client-side image resize -- shrink frames before send to cut
    bandwidth/latency (off by default; the server also resizes to whatever the
    model wants, so leaving this off never loses information).

``openpi_client`` is the lightweight client package
(``third_party/policy/openpi/packages/openpi-client``); it pulls in only
``websockets``/``msgpack``/``numpy`` -- no torch or jax -- so this stays
installable in the YAM-ABC-Reproduce robot-host env.
"""

from __future__ import annotations

import os
import threading
from collections import deque
from typing import Any, Protocol, runtime_checkable

import numpy as np

from .rtc import RTC_MODE, inpainting_condition, project_chunk_to_joint_speed


def _bypass_proxy_for(host: str) -> None:
    """Exempt the policy server from any proxy set in the environment.

    websockets >= 14 proxies by default and urllib does not exempt loopback, so
    ``ws://127.0.0.1`` is routed at the proxy and fails as if the server were down. A
    policy server is always reached directly. Both spellings: either can win urllib's scan.
    """
    for var in ("no_proxy", "NO_PROXY"):
        hosts = [h.strip() for h in os.environ.get(var, "").split(",") if h.strip()]
        if host not in hosts:
            os.environ[var] = ",".join([*hosts, host])


@runtime_checkable
class PolicyClient(Protocol):
    def get_action(self, obs: dict[str, Any]) -> np.ndarray:
        """Return one ``(S,)`` action row for this control step."""
        ...

    def reset(self) -> None:
        """Drop any cached chunk so the next call re-queries the server."""
        ...


class WebsocketPolicyClient:
    """Open-loop-chunked websocket policy client.

    Args:
        host/port: policy server address.
        open_loop_horizon: how many rows to execute from a chunk before
            re-querying. Default 15 to match ABC's execute_chunk_dim; smaller =
            more reactive + more server load, larger = smoother + more lag.
        resize: optional ``(H, W)`` to resize every image to before sending
            (uses openpi_client.image_tools.resize_with_pad). ``None`` sends
            full resolution and lets the server resize.
        api_key: optional bearer key if the server requires auth.
    """

    def __init__(
        self,
        host: str,
        port: int,
        open_loop_horizon: int = 15,
        resize: tuple[int, int] | None = None,
        api_key: str | None = None,
        rtc: bool = False,
        rtc_min_horizon: int | None = None,
        rtc_initial_delay_steps: int | None = None,
        rtc_delay_buffer_size: int = 10,
        rtc_beta: float = 5.0,
        smooth: int = 4,
    ) -> None:
        from openpi_client import websocket_client_policy

        _bypass_proxy_for(host)  # WebsocketClientPolicy passes no proxy=None of its own
        self._client = websocket_client_policy.WebsocketClientPolicy(host, port, api_key)
        self.metadata: dict = self._client.get_server_metadata()
        self.open_loop_horizon = int(open_loop_horizon)
        self._resize = resize
        # Physical Intelligence RTC (arXiv:2506.07339): start a new inference
        # while the current chunk is executing and inpaint it against the aligned,
        # unexecuted part of that chunk.  This requires a server that can apply
        # gradient guidance inside flow denoising; silently treating the extra
        # fields as a normal inference would create unsafe chunk discontinuities.
        self.rtc = bool(rtc)
        self.rtc_horizon = int(self.metadata.get("chunk_length", 0) or 0)
        if self.rtc:
            server_mode = self.metadata.get("rtc_mode")
            if server_mode != RTC_MODE:
                raise ValueError(
                    f"server does not advertise {RTC_MODE!r} RTC support "
                    f"(got {server_mode!r}); use an RTC-capable flow server "
                    "(ABC or MolmoAct2) or disable RTC"
                )
            if self.rtc_horizon <= 1:
                raise ValueError("RTC requires server metadata.chunk_length > 1")
        self.rtc_min_horizon = int(
            rtc_min_horizon if rtc_min_horizon is not None else max(1, self.rtc_horizon // 2)
        )
        # A real RTC deployment must benchmark its inference delay before choosing
        # d.  Servers may advertise that measured station default; 4 preserves the
        # old generic fallback for servers that do not.
        delay_default = self.metadata.get("rtc_initial_delay_steps", 4)
        self.rtc_initial_delay_steps = int(
            delay_default if rtc_initial_delay_steps is None else rtc_initial_delay_steps
        )
        self.rtc_delay_buffer_size = int(rtc_delay_buffer_size)
        self.rtc_beta = float(rtc_beta)
        if self.rtc:
            max_delay = min(self.rtc_min_horizon, self.rtc_horizon - self.rtc_min_horizon)
            if not 1 <= self.rtc_min_horizon < self.rtc_horizon:
                raise ValueError(
                    f"rtc_min_horizon must be in [1, {self.rtc_horizon - 1}], "
                    f"got {self.rtc_min_horizon}"
                )
            if not 0 <= self.rtc_initial_delay_steps <= max_delay:
                raise ValueError(
                    "rtc_initial_delay_steps must satisfy the initial RTC feasibility "
                    f"constraint d <= min(s, H-s)={max_delay}, got "
                    f"{self.rtc_initial_delay_steps}"
                )
            if self.rtc_delay_buffer_size <= 0:
                raise ValueError("rtc_delay_buffer_size must be positive")
            if not np.isfinite(self.rtc_beta) or self.rtc_beta <= 0:
                raise ValueError("rtc_beta must be finite and positive")
        # Cross-chunk smoothing: linearly blend the first ``smooth`` rows of a new
        # chunk with the previous chunk's un-executed continuation, so re-query
        # boundaries don't snap. 0 disables. (matches the reference deployment.)
        self.smooth = int(smooth)
        self._chunk: np.ndarray | None = None
        self._idx = 0
        # The background inference loop and controller share only this small state.
        # `_idx` is the logical controller timestep within the current chunk; an
        # underrun fails closed instead of replaying the final target indefinitely.
        self._lock = threading.Lock()
        self._condition = threading.Condition(self._lock)
        self._latest_obs: tuple[int, dict[str, Any]] | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._generation = 0
        self._rtc_error: Exception | None = None
        self._rtc_inference_active = False
        # Populated by DeployLoop once the actual embodiment and control rate are
        # known.  With RTC enabled, the controller's dynamic safety projection is
        # applied to Acur itself rather than hidden downstream from the scheduler.
        self._rtc_joint_indices = np.empty(0, dtype=np.intp)
        self._rtc_max_joint_step = 0.0
        self._rtc_projection_rows = 0
        self._rtc_projection_max_correction = 0.0
        self._delay_steps: deque[int] = deque(
            [self.rtc_initial_delay_steps], maxlen=self.rtc_delay_buffer_size
        )

    def configure_execution_safety(
        self,
        *,
        arm_dims: list[int],
        max_joint_step: float,
    ) -> None:
        """Tell RTC which action channels the real controller speed-limits.

        Each YAM arm action is ``[joints..., gripper]``.  The gripper channel is
        excluded, exactly matching :class:`DeployLoop`'s final safety check.
        """
        dims = [int(dim) for dim in arm_dims]
        if any(dim < 2 for dim in dims):
            raise ValueError(f"every arm action must contain joints + gripper, got {dims}")
        action_dim = int(sum(dims))
        advertised = int(self.metadata.get("action_dim", 0) or 0)
        if advertised and advertised != action_dim:
            raise ValueError(
                f"server action_dim={advertised} but robot arms require {action_dim} ({dims})"
            )
        indices: list[int] = []
        offset = 0
        for dim in dims:
            indices.extend(range(offset, offset + dim - 1))
            offset += dim
        self._rtc_joint_indices = np.asarray(indices, dtype=np.intp)
        self._rtc_max_joint_step = float(max_joint_step)

    @property
    def rtc_diagnostics(self) -> dict[str, Any]:
        """Small read-only snapshot useful in logs/tests without touching hardware."""
        with self._lock:
            return {
                "generation": self._generation,
                "chunk_index": self._idx,
                "delay_steps": list(self._delay_steps),
                "inference_active": self._rtc_inference_active,
                "projected_rows": self._rtc_projection_rows,
                "max_projection_correction": self._rtc_projection_max_correction,
                "error": None if self._rtc_error is None else str(self._rtc_error),
            }

    def _maybe_resize(self, obs: dict[str, Any]) -> dict[str, Any]:
        if self._resize is None:
            return obs
        from openpi_client import image_tools

        h, w = self._resize
        images = {
            role: image_tools.resize_with_pad(np.asarray(img), h, w)
            for role, img in obs["images"].items()
        }
        return {**obs, "images": images}

    def infer(self, obs: dict[str, Any]) -> dict[str, Any]:
        """Raw one-shot inference: send obs, return the server's full response
        dict (``{"actions": (H, S), ...}``). Bypasses chunk caching."""
        return self._client.infer(self._maybe_resize(obs))

    def get_action(self, obs: dict[str, Any]) -> np.ndarray:
        """Return one action row, re-querying the server at chunk boundaries."""
        if self.rtc:
            return self._get_action_rtc(obs)
        if self._chunk is None or self._idx >= min(self.open_loop_horizon, len(self._chunk)):
            resp = self.infer(obs)
            actions = np.array(resp["actions"], dtype=np.float32)  # copy: msgpack arrays are read-only
            if actions.ndim == 1:  # server returned a single row
                actions = actions[None, :]
            # Blend the new chunk's start with the old chunk's un-executed tail so
            # the arm doesn't snap at the re-query boundary.
            if self.smooth > 0 and self._chunk is not None:
                m = min(self.smooth, len(actions), max(0, len(self._chunk) - self._idx))
                if m > 0:
                    w = np.linspace(1.0 / m, 1.0, m).reshape(-1, 1)
                    cont = self._chunk[self._idx : self._idx + m]
                    actions[:m] = w * actions[:m] + (1.0 - w) * cont
            self._chunk = actions
            self._idx = 0
        row = self._chunk[self._idx]
        self._idx += 1
        return row

    @staticmethod
    def _snapshot_obs(obs: dict[str, Any]) -> dict[str, Any]:
        """Copy array leaves before a camera worker can recycle their buffers."""
        return {
            **obs,
            "state": np.array(obs["state"], copy=True),
            "images": {name: np.array(image, copy=True) for name, image in obs["images"].items()},
        }

    @staticmethod
    def _actions(response: dict[str, Any]) -> np.ndarray:
        actions = np.array(response["actions"], dtype=np.float32)
        if actions.ndim == 1:
            actions = actions[None, :]
        if actions.ndim != 2 or len(actions) == 0:
            raise ValueError(f"policy returned invalid action chunk shape {actions.shape}")
        return actions

    def _get_action_rtc(self, obs: dict[str, Any]) -> np.ndarray:
        """Return one action using Algorithm 1 from the Pi RTC paper.

        Only the initial chunk is synchronous.  Subsequent inference runs in the
        background.  A completed chunk is installed immediately at its *actual*
        elapsed-delay index, so actions whose timestamps passed during inference
        are never replayed.
        """
        if self._thread is None:
            first = self._actions(self.infer(obs))
            if len(first) != self.rtc_horizon:
                raise ValueError(
                    f"RTC expected a {self.rtc_horizon}-row chunk from server metadata, "
                    f"got {len(first)}"
                )
            with self._condition:
                self._chunk, self._idx = first, 0
                self._generation += 1
                self._rtc_error = None
                self._delay_steps.clear()
                self._delay_steps.append(self.rtc_initial_delay_steps)
            self._stop.clear()
            self._thread = threading.Thread(target=self._rtc_loop, daemon=True)
            self._thread.start()
        with self._condition:
            if self._rtc_error is not None:
                raise RuntimeError(f"RTC background inference failed: {self._rtc_error}")
            assert self._chunk is not None
            if self._idx >= len(self._chunk):
                raise RuntimeError(
                    f"RTC exhausted its {len(self._chunk)}-step chunk before a replacement "
                    "arrived; refusing to keep replaying the last target"
                )
            # Once guided inference snapshots Aprev, keep that scheduled suffix
            # immutable until the result arrives.  Otherwise a later measured-state
            # projection would again make the consumed actions differ from the
            # condition already being used by the denoiser.
            if (
                not self._rtc_inference_active
                and self._rtc_max_joint_step > 0
                and len(self._rtc_joint_indices)
            ):
                projected, changed_rows, correction = project_chunk_to_joint_speed(
                    self._chunk,
                    state=np.asarray(obs["state"], dtype=np.float32),
                    joint_indices=self._rtc_joint_indices,
                    max_joint_step=self._rtc_max_joint_step,
                    start_step=self._idx,
                )
                self._chunk = projected
                self._rtc_projection_rows += changed_rows
                self._rtc_projection_max_correction = max(
                    self._rtc_projection_max_correction, correction
                )
            # The observation is o_t, captured after `_idx` prior actions were
            # consumed.  Pairing it with that exact index avoids an off-by-one in
            # the overlap target while the current action is being dispatched.
            self._latest_obs = (self._idx, obs)
            row = np.array(self._chunk[self._idx], dtype=np.float32)
            self._idx += 1
            self._condition.notify_all()
        return row

    def _rtc_loop(self) -> None:
        """Forecast delay, launch guided inference, then atomically swap chunks."""
        while True:
            with self._condition:
                self._condition.wait_for(self._rtc_should_start)
                if self._stop.is_set():
                    return
                assert self._chunk is not None and self._latest_obs is not None
                observed_step, obs = self._latest_obs
                delay_estimate = max(self._delay_steps)
                start_step = max(self.rtc_min_horizon, delay_estimate)
                if observed_step < start_step:
                    continue
                generation = self._generation
                executed = observed_step
                try:
                    targets, weights = inpainting_condition(
                        self._chunk,
                        executed_steps=executed,
                        delay_steps=delay_estimate,
                    )
                except ValueError as exc:
                    self._rtc_error = exc
                    continue
                request_obs = self._snapshot_obs(obs)
                request_obs.update(
                    {
                        "action_condition": targets,
                        "action_condition_weights": weights,
                        "rtc_beta": self.rtc_beta,
                    }
                )
                self._rtc_inference_active = True
                # Consume this observation once.  A new one belongs either to the
                # still-executing old chunk or, after the swap, to the next cycle.
                self._latest_obs = None

            try:
                new_chunk = self._actions(self.infer(request_obs))
                if len(new_chunk) != self.rtc_horizon:
                    raise ValueError(
                        f"RTC expected {self.rtc_horizon} actions, got {len(new_chunk)}"
                    )
            except Exception as exc:  # surface on the controller thread; never fail silently
                with self._condition:
                    if not self._stop.is_set() and generation == self._generation:
                        self._rtc_inference_active = False
                        self._rtc_error = exc
                        self._condition.notify_all()
                return

            with self._condition:
                if self._stop.is_set():
                    return
                if generation != self._generation:
                    continue
                self._rtc_inference_active = False
                actual_delay = self._idx - executed
                if actual_delay >= self.rtc_horizon:
                    self._rtc_error = RuntimeError(
                        f"inference took {actual_delay} controller steps, exhausting the "
                        f"{self.rtc_horizon}-step prediction horizon; stopped before replaying "
                        "a stale final target"
                    )
                    self._condition.notify_all()
                    return
                next_start = max(self.rtc_min_horizon, actual_delay)
                if not actual_delay <= next_start <= self.rtc_horizon - actual_delay:
                    self._rtc_error = RuntimeError(
                        f"observed RTC delay d={actual_delay} is infeasible for "
                        f"H={self.rtc_horizon}, s_min={self.rtc_min_horizon}; require "
                        "d <= s <= H-d. Reduce inference latency/control rate or use "
                        "a policy with a longer action horizon"
                    )
                    self._condition.notify_all()
                    return
                self._chunk = new_chunk
                self._idx = max(0, actual_delay)
                self._delay_steps.append(max(0, actual_delay))
                self._generation += 1
                self._latest_obs = None
                self._condition.notify_all()

    def _rtc_should_start(self) -> bool:
        if self._stop.is_set():
            return True
        if self._chunk is None or self._latest_obs is None or self._rtc_error is not None:
            return False
        observed_step, _ = self._latest_obs
        delay_estimate = max(self._delay_steps)
        return observed_step >= max(self.rtc_min_horizon, delay_estimate)

    def reset(self) -> None:
        # Stop the background RTC thread (if any) before clearing state, so a
        # re-seed on the next get_action starts a fresh thread cleanly.
        self._stop.set()
        with self._condition:
            self._condition.notify_all()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        with self._condition:
            self._chunk = None
            self._idx = 0
            self._latest_obs = None
            self._rtc_error = None
            self._rtc_inference_active = False
            self._rtc_projection_rows = 0
            self._rtc_projection_max_correction = 0.0
            self._generation += 1
            self._delay_steps.clear()
            self._delay_steps.append(self.rtc_initial_delay_steps)
        self._client.reset()
