# YAM-ABC-Reproduce

A lightweight **teleop → collect → train → deploy** pipeline for the
[YAM](https://github.com/i2rt-robotics/i2rt) (i2rt) bimanual robot arm — the whole loop from
one small repo with a single GUI. Teleoperate to record demonstrations, convert to a
standard dataset, fine-tune a VLA policy, and run it on the real arms.

- **Collect** — leader→follower teleop at 30 Hz with synchronized multi-camera recording.
- **Review** — inspect episodes (video + joint/gripper curves) and prune bad ones in-browser.
- **Train** — policy backends wired in: **π<sub>0</sub> / π<sub>0.5</sub>** (openpi), **MolmoAct2**, and **ABC-DiT**.
- **Deploy** — one transport-only client + a policy server per backend; swap policies by changing `--host/--port`.

## How it works

```
                    ┌─────────────────────── YAM-ABC-Reproduce GUI (FastAPI) ───────────────────────┐
                    │   Collect          Review            Train              Deploy        │
                    └──────┬───────────────┬─────────────────┬───────────────────┬──────────┘
 YAM leader ─teleop─▶ ControlLoop ─▶ EpisodeRecorder    yam-abc-convert    yam-abc-deploy
   (passive GELLO)   30 Hz, e-stop   default format     ├─▶ LeRobot ─▶ π0/π0.5, MolmoAct2 │ obs dict
        │                 ▲              │              └─▶ ABC MCAP ─▶ ABC-DiT           ▼ (websocket)
     follower ◀───────────┘          CameraHub                                    policy server (GPU box)
```


## Install

Clone the repository:
```bash
git clone --recurse-submodules git@github.com:i2rt-robotics/yam-abc-reproduce.git
```

Install — for the GUI, collection, review, and connecting to a remote policy server:
```bash
cd YAM-ABC-Reproduce
uv venv --python 3.12 .venv && source .venv/bin/activate
# YAM-ABC-Reproduce
uv pip install -e ".[gui,camera,lerobot,deploy,dev]"                 # + [realsense] for RealSense cameras
uv pip install -e third_party/policy/openpi/packages/openpi-client
# i2rt
uv pip install -e third_party/i2rt
sudo bash scripts/setup_can_sudoers.sh   # bring CAN up without a sudo prompt at runtime
```

Sanity-check a station (read-only; safe during teleop):

```bash
yam-abc-doctor        # CAN naming + bus fingerprints vs config, cameras, GPU, deps
```

> Note: `git clone --recurse-submodules` prints an error for a nested submodule
> inside the MolmoAct2/YAM fork (missing URL in its .gitmodules — an upstream
> bug). It is harmless: everything this repo needs is checked out.

Optional — use the `yam-abc-*` commands without activating the venv:

```bash
bash scripts/install_cli_symlinks.sh   # symlinks them into /usr/local/bin (sudo once)
```


## Hardware Setup
Hardware wiring (CAN buses, udev names, station/camera config, leader calibration) is in
**[docs/hardware.md](docs/hardware.md)**.

## Quickstart

All `yam_abc_reproduce-*` commands assume the repo venv is active — `cd YAM-ABC-Reproduce && source .venv/bin/activate` first.

```bash
yam-abc-gui          # http://localhost:8042
```

Opens the GUI. **Collect** and **Review** work
end-to-end — teleoperate, record a few episodes, and inspect them. The **Train** and
**Deploy** tabs are browsable here; running them for real needs each backend's venv. Full walkthrough: [collect.md](docs/collect.md) → [training.md](docs/training.md) →
[deploy.md](docs/deploy.md).

## Documentation

| Guide | What it covers |
|---|---|
| [docs/hardware.md](docs/hardware.md) | CAN buses, station/camera config, leader calibration, verifying teleop |
| [docs/collect.md](docs/collect.md) | Collect & Review — teleop recording, plus the Collect/Review tab controls |
| [docs/training.md](docs/training.md) | Convert & train, per-backend (π<sub>0</sub> / π<sub>0.5</sub> / MolmoAct2 / ABC), plus the Train tab controls |
| [docs/deploy.md](docs/deploy.md) | Run a trained policy — Deploy tab controls, robot host + GPU-box server, obs/action contract |

## CLI reference

| Command | What it does |
|---|---|
| `yam-abc-gui` | Launch the web GUI (Collect / Review / Train / Deploy) |
| `yam-abc-cameras` | List connected cameras + serials for `configs/cameras.yaml` |
| `yam-abc-teleop --record "<task>" --seconds 15` | Record one episode headless |
| `yam-abc-convert <episodes> --to lerobot\|abc --repo-id <name>` | Convert recorded data for training |
| `yam-abc-viz --repo-id <name> --episode-index 0` | Inspect a LeRobot dataset (Rerun) |
| `yam-abc-deploy --host <ip> --port <p> --prompt "..."` | Run a policy rollout from the terminal |

All commands accept `--mock`.

## Project layout

```
yam_abc_reproduce/robot/     RobotInterface + yam_adapter (sole i2rt import) + mock
yam_abc_reproduce/camera/    CameraDriver + realsense/decxin drivers + mock + discovery
yam_abc_reproduce/data/      schema, recorder, formats/{default,lerobot,abc}, visualize
yam_abc_reproduce/teleop/    ControlLoop (read → act → command → record, e-stop)
yam_abc_reproduce/deploy/    transport-only client + loop + servers/{openpi,molmoact,abc}
yam_abc_reproduce/gui/       FastAPI server, session, jobs, camera_hub, builders, static frontend
scripts/            calibrate_gello, CAN sudoers setup, ABC data-prep helpers
configs/            station_yam.yaml, cameras.yaml
third_party/        i2rt + policy/{openpi,molmoact2,abc} submodules
docs/               setup / training / deploy guides
```

## Safety

The Deploy tab's **E-STOP** (and `Ctrl-C` for terminal runs) halts the control loop and
any deploy process immediately. Keep a hardware e-stop within reach, and start every
rollout with the arms in a safe pose. See the safety notes in each guide.

## Common Issues
1. i2rt needs system build tools + ffmpeg (the
Review tab transcodes episode video with it; without ffmpeg previews are silently black),
then enable CAN:
```bash
sudo apt install build-essential python3-dev linux-headers-$(uname -r) ffmpeg
sudo bash scripts/setup_can_sudoers.sh   # bring CAN up without a sudo prompt at runtime
```
ruckig (an i2rt dependency) has no prebuilt wheel; the `[tool.uv]`
build-constraint in this repo's pyproject makes `uv pip install` compile it
automatically. Only if you install i2rt with plain pip from elsewhere do you
need the manual dance (`pip install "scikit-build-core<0.10"` first, then
`--no-build-isolation`).

## Acknowledgements

YAM-ABC-Reproduce stands on excellent open-source work — thanks to their authors and maintainers:

- [i2rt](https://github.com/i2rt-robotics/i2rt) — YAM robot driver, CAN tooling, and hardware interface.
- [ABC](https://github.com/amazon-far/abc)  — the ABC policy backend.
- [openpi](https://github.com/Physical-Intelligence/openpi) — the π<sub>0</sub> / π<sub>0.5</sub> policies and the websocket serving stack.
- [MolmoAct](https://github.com/allenai/MolmoAct) — the MolmoAct2 VLA backend.

- [LeRobot](https://github.com/huggingface/lerobot) — dataset format and utilities.

Contact [Yihan Zeng](https://hatty-z.github.io/YihanZeng/) if you have questions or suggestions.

## License

Apache-2.0. i2rt and the policy backends are vendored as submodules under their own licenses.
