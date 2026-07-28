# Deploy

Run a trained policy on the real YAM station. Deployment is split across two machines:

- **Robot host** — the YAM-ABC-Reproduce GUI/CLI. Reads cameras + joint state, sends an obs dict,
  commands the arms. Transport-only (no torch, no jax); identical for every backend.
- **GPU box** — one policy **server per backend** (openpi / MolmoAct2 / ABC), each needing
  its own backend extra installed (only one fits a venv at a time). All embodiment-specific
  transforms (image resize/reorder, normalization, action space) live server-side.

They talk over openpi's websocket protocol — the de-facto VLA-serving wire format, with a
battle-tested client (reconnect + msgpack). openpi serves it natively; MolmoAct/ABC get
small adapters. Swapping policies is just a different `--host/--port`.

```
YAM-ABC-Reproduce robot host                             GPU box (one server per policy)
┌──────────────────────────────┐   websocket   ┌───────────────────────────────────────┐
│ yam-abc-deploy / Deploy tab  │   obs dict    │ openpi_server.py    :8000  (openpi env) │
│  cameras + joint state        │ ────────────► │ molmoact_server.py  :8202  (molmoact)   │
│  → obs → client.get_action    │ ◄──────────── │ abc_server.py       :8300  (abc env)    │
│  → robot.command_joint_pos    │   {actions}   │  embodiment transforms live HERE        │
└──────────────────────────────┘               └───────────────────────────────────────┘
```

## Deploy tab (GUI)

Two sections — **Server** (start a policy server) and **Client** (run the robot against it).
Same machine: Start Server → wait for `server ready` → Load & Run (host `127.0.0.1`). Remote
GPU box: start the server there, set the host to its IP → Load & Run.

**Server**

| Field / control | What it is |
|---|---|
| **policy** | Backend to serve: `pi0`, `pi0.5`, `molmoact2`, `abc`. |
| **checkpoint** | Checkpoint path — pick from the dropdown (scanned per backend) or type one. |
| **config (pi0 / pi0.5)** | openpi TrainConfig name (e.g. `pi0_yam_lora`); editable only for π<sub>0</sub> / π<sub>0.5</sub>. |
| **server badge** | `no server` (grey) → `server loading…` (amber) → `server ready :PORT` (green) → `server error` (red). Load & Run stays disabled until it's ready. |
| **Start Server / Stop Server** | Launch / stop the policy server locally on the port below. |

**Client**

| Field / control | What it is |
|---|---|
| **server host** | Where the server is: `127.0.0.1` (local) or a remote GPU box's IP. |
| **port** | Server port (server binds it, client connects to it). |
| **task instruction** | The prompt sent to the policy. |
| **Load & Run** | Connect and start the rollout (arm eases to the first action, then runs). |
| **Stop** | Stop the rollout. |
| **E-STOP** | (Server header, top-right) Immediate stop of the running rollout. |
| **record rollout** | Log the rollout as episodes (reviewable in the Review tab). |
| **RTC (abc)** | Real-time chunking mode (abc backend). |
| **rollout save path** | Where recorded rollouts are written. |
| **home pose (optional)** | 14 comma-separated joints; ramp to this pose before the policy takes over (keeps the first observation in-distribution). |
| **clamp rad/step** | Cap each arm joint to this many rad per control step (truncate + warn). `0` disables. Default `0.05` (≈1.5 rad/s at 30 Hz). |

The sections below cover the same setup from the command line, plus the per-backend server flags.

## The obs/action contract

```python
# client -> server
obs = {
  "images": {<camera_role>: (H, W, 3) uint8 RGB, ...},   # roles: top / left / right / wrist
  "state":  (S,) float32,   # per-arm [joints..., gripper], concatenated in `units` order
  "prompt": str,
}
# server -> client
{"actions": (H, S) float32}   # H-step chunk, same per-arm layout as `state`
```

The state/action layout comes from the **same `units` list** used at record time
(`yam_abc_reproduce/data/schema.py`), so training data and live inference agree by construction.
For a 2-arm YAM: `[left joints(6), left gripper(1), right joints(6), right gripper(1)]` =
14-D, gripper normalized `[0,1]`.

## 1. GPU box — start the server

Each server runs from the repo's own venv with that backend's dependency-group installed
(`uv sync --extra deploy --group openpi | --group molmoact2-train | --group abc-policy` — see
[training.md](training.md)), and needs the lightweight `openpi-client` for the wire protocol.
openpi depends on it directly, so `--group openpi` already covers it. molmoact2 and abc are
separate upstream forks that don't declare it, so add `--extra deploy` or pick it up via
`PYTHONPATH` — the latter is what the GUI does
(`yam_abc_reproduce/gui/builders.py:27-29`). Each command below `cd`s into its submodule,
where that backend's own sources live, and puts what it needs on `PYTHONPATH`: a script run
by path gets its *own* directory on `sys.path`, not the working directory, so `cd` alone does
not make `abc_minimal` importable.

**openpi (π<sub>0</sub> / π<sub>0.5</sub>):**
```bash
cd third_party/policy/openpi                     # sources; the venv is the repo's own
../../../.venv/bin/python ../../../yam_abc_reproduce/deploy/servers/openpi_server.py \
    --config pi0_yam_lora \
    --checkpoint checkpoints/<config>/<exp>/<step> \
    --prompt "pick up the red block" --port 8000 \
    --flatten-prefix observation/ \
    --image-key-map top=image,left=left_wrist,right=right_wrist \
    --state-key observation/state
# The last three flags map YAM-ABC-Reproduce's contract obs onto the yam config's input keys.
# They are REQUIRED (the GUI passes them too) — without them the first frame is a
# KeyError: 'observation/image'. For pi0.5 use --config pi05_yam_lora.
# If your config uses different image keys, change the --image-key-map right-hand sides.
```

**MolmoAct2:**
```bash
cd third_party/policy/molmoact2                  # sources; served from --group molmoact2-train
PYTHONPATH=$PWD/../openpi/packages/openpi-client/src \
    ../../../.venv/bin/python ../../../yam_abc_reproduce/deploy/servers/molmoact_server.py --port 8202
```

**ABC:**
```bash
cd third_party/policy/abc                        # sources; served from --group abc-policy
PYTHONPATH=$PWD:$PWD/../openpi/packages/openpi-client/src \
    ../../../.venv/bin/python ../../../yam_abc_reproduce/deploy/servers/abc_server.py \
    --checkpoint /path/to/ckpt.pt --prompt "put the bottle in the bin" --port 8300
```

## 2. Robot host — run the rollout

Commands run from the repo root with the venv active
(`cd YAM-ABC-Reproduce && source .venv/bin/activate`). The client side — `websockets`,
`msgpack`, and the `openpi-client` msgpack wire client from the openpi submodule — comes
from the `deploy` extra, so it is already installed if that extra was in your `uv sync`.
Otherwise:

```bash
uv sync --extra deploy
```

Sync *before* starting `yam-abc-gui` — a package added while the GUI is already running
isn't importable until you restart it, so a running GUI will fail with
`ModuleNotFoundError: openpi_client`.

**Deploy tab:** enter the server **host**, **port**, the **checkpoint path** (the path on
the *server* machine — for openpi it's `checkpoints/<config>/<exp>/<step>`), and the task
**prompt**, then **Start**. The arms ease to a start pose, then the policy drives them.
(molmoact2 may leave the checkpoint blank — it falls back to a default HF checkpoint.)

**CLI:**
```bash
yam-abc-deploy --station configs/station_yam.yaml \
    --host <GPU_BOX_IP> --port 8300 --prompt "put the bottle in the bin" --seconds 60
```

Useful flags:

- `--open-loop-horizon N` — rows executed per predicted chunk before re-querying
  (default 15, matches ABC's `execute_chunk_dim`). Smaller = more reactive + more server
  load; larger = smoother + more lag.
- `--rtc` — real-time chunking (async, prefix-conditioned), with `--rtc-prefix-length`,
  `--rtc-action-horizon`, `--rtc-lead-steps`.
- `--ramp-seconds` — ease-in to the first action (default 1.0), so the arm never snaps.
- `--resize HxW` — shrink images before sending.
- `--mock` — dry-run against a mock robot + cameras.

**First inference is slow.** After the arms ease to the start pose they'll pause before
moving — the server JIT-compiles the model on the first observation (~1–2 min). That's
the compile, not a hang; the loop logs `first inference: server is JIT-compiling…`.

## Action space (read this)

The YAM-ABC-Reproduce client commands **absolute joint positions** (`command_joint_pos`, matching
how teleop is recorded). Make sure your policy's output transform emits absolute joint
targets — **not deltas or velocities**. A mismatched action space is the #1 cause of a policy that "runs" but does
nothing sane.

**Prompt must match training.** The deploy `--prompt` has to equal the task the policy
was trained on — the same task name you set when collecting (underscores become spaces),
e.g. `insert the wireless bluetooth earbuds into the charging case`. A different or empty
prompt is out of distribution and the policy will behave erratically.

For ABC specifically: start the arms near the task's demonstrated home pose.

## Safety

- The loop **ramps** from the current pose to the first action over `--ramp-seconds`.
- GUI **E-STOP** / `Ctrl-C` triggers `estop()` — stop commanding and hard-stop every arm.
- Start with the arms in a safe pose and a hand near the e-stop for the first rollouts of
  any new checkpoint.
- **If the policy server crashes or drops mid-rollout**, the loop stops commanding and the
  arm **holds at its last commanded pose** (motors stay energized — it is *not* homed or
  released). The GUI shows `stopped · error: …` with that note. To recover: **E-STOP** to
  release the arm, or **Stop** then **Load & Run** again once the server is back.
