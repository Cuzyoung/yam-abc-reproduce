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

Clone the repository. All four submodules are **required** and there is never a `uv sync` to
run *inside* one. `i2rt`, `openpi` (+ `openpi-client`) and `molmoact2/experiments` are
installed editable from the checkout, so `uv sync` fails outright if those paths are missing;
`policy/abc` and the `policy/molmoact2` root declare no `[build-system]` and cannot be
installed, so their extras carry a hand-mirrored copy of their dependency lists and their
code is run in place from the checkout. All submodule remotes are SSH, so you need a GitHub
SSH key set up:
```bash
git clone --recurse-submodules git@github.com:i2rt-robotics/yam-abc-reproduce.git
# already cloned without submodules?
git submodule update --init --recursive
```

> Note: `git clone --recurse-submodules` prints an error for a nested submodule
> inside the MolmoAct2/YAM fork (missing URL in its .gitmodules — an upstream
> bug). It is harmless: everything this repo needs is checked out.

Install — everything except a policy backend:
```bash
cd YAM-ABC-Reproduce
sudo apt install build-essential python3-dev ffmpeg   # i2rt builds ruckig from source; ffmpeg for Review video
uv sync --all-extras
sudo bash scripts/setup_can_sudoers.sh   # bring CAN up without a sudo prompt at runtime
```

`uv sync` creates `.venv` (Python 3.12, pinned by `.python-version`), installs everything
from `uv.lock` — including `i2rt` from `third_party/`, which is a base dependency and so is
always installed — and installs this package editable so the `yam-abc-*` commands work.
There is no `uv pip install` step.

<a id="extras-table"></a>
### What to sync for what

Optional features are **extras** and always combine. The four policy backends are
**dependency-groups** and are mutually exclusive — pick at most one with `--group`.

| Use case | Command |
|---|---|
| Collect & Review (station) | `uv sync --extra camera --extra gui` |
| …plus converting episodes to LeRobot/ABC | `uv sync --extra camera --extra gui --extra convert` |
| Train, via the GUI (GPU box) | `uv sync --extra gui --extra convert --group <backend>` |
| Deploy — robot host (client only) | `uv sync --extra camera --extra gui --extra deploy` |
| Deploy — policy server (GPU box) | `uv sync --extra deploy --group <backend>` |
| One box that does everything | `uv sync --all-extras --group <backend>` |

`<backend>` is exactly one of `openpi` (π<sub>0</sub>/π<sub>0.5</sub>), `molmoact2-train`, or
`abc-policy` — see [docs/training.md](docs/training.md). The standalone MolmoAct2 *inference
server* is `molmoact2`, and it additionally collides with `lerobot`/`convert`
(`torchvision==0.20.1` vs `>=0.21`), so it needs
`uv sync --all-extras --no-extra lerobot --no-extra convert --group molmoact2`.

Three things worth knowing:

- **`uv sync` prunes.** The venv is made to match *exactly* what you list, so anything left
  off the command line is uninstalled — the `--group` included. `--all-extras` covers the
  extras half in one flag; the backend still has to be repeated each time.
- **Review needs system `ffmpeg`, not the `convert` extra.** The Review tab shells out to
  `ffmpeg` to transcode episode video; without it previews are silently black. `convert` is
  only for building LeRobot/ABC datasets.
- **`--no-default-groups`** drops the `dev` tools. On a robot host that only teleoperates and
  talks to a remote policy server, that plus the client extras is the lean install:
  ```bash
  uv sync --extra camera --extra gui --extra deploy --no-default-groups
  ```

Sanity-check a station (read-only; safe during teleop):

```bash
yam-abc-doctor        # CAN naming + bus fingerprints vs config, cameras, GPU, deps
```

> The policy backends (openpi / molmoact2 / abc) are vendored directly in
> `third_party/policy/` (see VERSIONS.md there for provenance); the only
> submodule is `third_party/i2rt`.

Optional — use the `yam-abc-*` commands without activating the venv:

```bash
bash scripts/install_cli_symlinks.sh   # symlinks them into /usr/local/bin (sudo once)
```

## Hardware Setup
Hardware wiring (CAN buses, udev names, station/camera config, leader calibration) is in
**[docs/hardware.md](docs/hardware.md)**.

## Quickstart

All `yam_abc_reproduce-*` commands assume the repo venv is active — `cd YAM-ABC-Reproduce && source .venv/bin/activate` first. Or skip activation and prefix with `uv run` (e.g. `uv run yam-abc-gui`).

```bash
yam-abc-gui          # http://localhost:8042
```

Opens the GUI. **Collect** and **Review** work
end-to-end — teleoperate, record a few episodes, and inspect them. The **Train** and
**Deploy** tabs are browsable here; running them for real needs that backend's extra installed. Full walkthrough: [collect.md](docs/collect.md) → [training.md](docs/training.md) →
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
1. i2rt pulls in `ruckig`, which ships no prebuilt wheel and compiles C++ at install time, so
`uv sync` needs system build tools — on *every* install, since i2rt is a base dependency.
ffmpeg is separate — the Review tab transcodes episode
video with it, and without ffmpeg previews are silently black. `linux-headers` is for the CAN
driver, not the build:
```bash
sudo apt install build-essential python3-dev linux-headers-$(uname -r) ffmpeg
uv sync --all-extras
sudo bash scripts/setup_can_sudoers.sh   # bring CAN up without a sudo prompt at runtime
```
The ruckig build also needs `scikit-build-core<0.10` (newer versions reject its deprecated
`cmake.targets`). That is pinned declaratively via `[tool.uv] build-constraint-dependencies`
in `pyproject.toml`, so uv compiles it automatically and there is nothing to install by hand.
Only if you install i2rt with plain pip from somewhere else do you still need the manual
dance (`pip install "scikit-build-core<0.10"` first, then `--no-build-isolation`).

2. `uv sync` fails with a missing `third_party/...` path — the submodules aren't checked out.
uv validates every path dependency on each sync, even when the extra or group using it isn't
selected, and there are four (`i2rt`, `policy/openpi`, `policy/openpi/packages/openpi-client`,
`policy/molmoact2/experiments`). Run `git submodule update --init --recursive`.

3. `error: Groups ... are incompatible with the conflicts` — you passed more than one policy
backend `--group`. Sync one at a time; see [What to sync for what](#extras-table). The variant
`error: Extra 'lerobot' and group 'molmoact2' are incompatible ...` is the MolmoAct2 inference
server colliding with LeRobot — add `--no-extra lerobot --no-extra convert`.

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
