# FreeMani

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
                    ┌─────────────────────── FreeMani GUI (FastAPI) ───────────────────────┐
                    │   Collect          Review            Train              Deploy        │
                    └──────┬───────────────┬─────────────────┬───────────────────┬──────────┘
 YAM leader ─teleop─▶ ControlLoop ─▶ EpisodeRecorder    freemani-convert    freemani-deploy
   (passive GELLO)   30 Hz, e-stop   default format     ├─▶ LeRobot ─▶ π0/π0.5, MolmoAct2 │ obs dict
        │                 ▲              │              └─▶ ABC MCAP ─▶ ABC-DiT           ▼ (websocket)
     follower ◀───────────┘          CameraHub                                    policy server (GPU box)
```


## Install

Clone the repository:
```bash
git clone --recurse-submodules git@github.com:Hatty-z/FreeMani.git
```

Install — for the GUI, collection, review, and connecting to a remote policy server:
```bash
cd FreeMani
uv venv --python 3.12 .venv && source .venv/bin/activate
# FreeMani
uv pip install -e ".[gui,camera,lerobot,deploy,dev]"                 # + [realsense] for RealSense cameras
uv pip install -e third_party/policy/openpi/packages/openpi-client
# i2rt
uv pip install -e third_party/i2rt --no-build-isolation
sudo bash scripts/setup_can_sudoers.sh   # bring CAN up without a sudo prompt at runtime
```

## Hardware Setup
Hardware wiring (CAN buses, udev names, station/camera config, leader calibration) is in
**[docs/hardware.md](docs/hardware.md)**.

## Quickstart

All `freemani-*` commands assume the repo venv is active — `cd FreeMani && source .venv/bin/activate` first.

```bash
freemani-gui          # http://localhost:8042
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
| `freemani-gui` | Launch the web GUI (Collect / Review / Train / Deploy) |
| `freemani-cameras` | List connected cameras + serials for `configs/cameras.yaml` |
| `freemani-teleop --record "<task>" --seconds 15` | Record one episode headless |
| `freemani-convert <episodes> --to lerobot\|abc --repo-id <name>` | Convert recorded data for training |
| `freemani-viz --repo-id <name> --episode-index 0` | Inspect a LeRobot dataset (Rerun) |
| `freemani-deploy --host <ip> --port <p> --prompt "..."` | Run a policy rollout from the terminal |

All commands accept `--mock`.

## Project layout

```
freemani/robot/     RobotInterface + yam_adapter (sole i2rt import) + mock
freemani/camera/    CameraDriver + realsense/decxin drivers + mock + discovery
freemani/data/      schema, recorder, formats/{default,lerobot,abc}, visualize
freemani/teleop/    ControlLoop (read → act → command → record, e-stop)
freemani/deploy/    transport-only client + loop + servers/{openpi,molmoact,abc}
freemani/gui/       FastAPI server, session, jobs, camera_hub, builders, static frontend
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
and ruckig has no prebuilt wheel — install the build backend first, then build i2rt without
isolation, and enable CAN:
```bash
sudo apt install build-essential python3-dev linux-headers-$(uname -r) ffmpeg
uv pip install "scikit-build-core<0.10" nanobind cmake ninja setuptools
uv pip install -e third_party/i2rt --no-build-isolation
sudo bash scripts/setup_can_sudoers.sh   # bring CAN up without a sudo prompt at runtime
```

## Acknowledgements

FreeMani stands on excellent open-source work — thanks to their authors and maintainers:

- [i2rt](https://github.com/i2rt-robotics/i2rt) — YAM robot driver, CAN tooling, and hardware interface.
- [ABC](https://github.com/amazon-far/abc)  — the ABC policy backend.
- [openpi](https://github.com/Physical-Intelligence/openpi) — the π<sub>0</sub> / π<sub>0.5</sub> policies and the websocket serving stack.
- [MolmoAct](https://github.com/allenai/MolmoAct) — the MolmoAct2 VLA backend.

- [LeRobot](https://github.com/huggingface/lerobot) — dataset format and utilities.

Contact **[Yihan Zeng](https://hatty-z.github.io/homepage/)** if you have questions or suggestions.

## License

Apache-2.0. i2rt and the policy backends are vendored as submodules under their own licenses.
