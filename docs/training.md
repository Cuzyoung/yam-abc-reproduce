# Convert & train

Turn recorded demonstrations into a trained policy. Collect and review episodes first —
see [collect.md](collect.md). Assumes the station/venv are set up ([hardware.md](hardware.md));
run everything from the repo root with the venv active.

## 1. Convert to a training dataset (Train tab → Convert)

The backend decides the format:

| Backend | Format | Command |
|---|---|---|
| π<sub>0</sub> / π<sub>0.5</sub>, `molmoact2` | LeRobot | `yam-abc-convert data/episodes/<task> --to lerobot --repo-id <name>` |
| `abc` | ABC release MCAP | `yam-abc-convert data/episodes/<task> --to abc --repo-id <name>` |

The **Convert** panel runs this for you — no terminal needed:

| Field | What it is |
|---|---|
| **task** | Folder under `data/episodes` to convert. |
| **format** | `lerobot` (π<sub>0</sub> / π<sub>0.5</sub> / molmoact2) or `abc` (ABC-DiT). |
| **repo-id** | Output dataset name (defaults to the task name). |
| **Convert** | Runs `yam-abc-convert`. |

Sanity-check a LeRobot dataset in the Rerun viewer:

```bash
yam-abc-viz --repo-id <name> --root ./lerobot_ds --episode-index 0
```

## 2. Train (Train tab → Train policy)

**One-time: set up the backend's venv.** Each policy trains in **its own submodule venv**
(the YAM-ABC-Reproduce venv doesn't have jax/torch). Create it once for the backend(s) you'll use —
the GUI launches training inside it, and if it's missing you'll get a `Failed to spawn`
traceback:

```bash
cd third_party/policy/openpi                && uv sync   # pi0 / pi0.5  (JAX)
cd third_party/policy/molmoact2/experiments && uv sync   # molmoact2    (torch cu128)
cd third_party/policy/abc                   && uv sync   # abc          (torch cu128)
```

Pick the **policy** backend, fill the fields, then **Launch Train** — the loss curve and
logs stream live, with a status pill, progress + step counter, and the launched command
shown above the plot. The GUI launches the right venv.

**Fields common to every backend:**

| Field | Meaning |
|---|---|
| dataset / task | The LeRobot repo-id to train on (for `abc` this field is vestigial — it uses the prepared cache, see below). |
| run name | Names the output run/checkpoint directory. |
| batch / GPU | Per-GPU batch size. |
| GPUs | Number of GPUs. |
| steps | Total training steps. |
| save every | Checkpoint interval (steps). |

**Backend-specific fields:**

| Field | Backends | Meaning |
|---|---|---|
| train mode | all | `fft` / `lora` (π<sub>0</sub> / π<sub>0.5</sub> / abc); `action_expert_only` / `lora` / `fft` (molmoact2). |
| action chunk / horizon | all | Action-sequence length the policy predicts per step. |
| arms (1 or 2) | π<sub>0</sub> / π<sub>0.5</sub> | 2 = bimanual 14-D, 1 = single-arm 7-D. |
| log every | π<sub>0</sub> / π<sub>0.5</sub> / abc | Logging interval (steps). |
| lr (peak) / lr | π<sub>0</sub> / π<sub>0.5</sub> / abc | Peak learning rate. |
| lr llm / vit / connector / action_expert | molmoact2 | Per-component learning rates. |
| seed | all | RNG seed. |
| base / pretrained ckpt (opt) | all | Starting weights (blank = the backend default). |
| resume ckpt (opt) | π<sub>0</sub> / π<sub>0.5</sub> / molmoact2 | Resume from an existing checkpoint. |

**Per-backend defaults** (tuned for a single 32 GB RTX 5090):

| Field | π<sub>0</sub> / π<sub>0.5</sub> | molmoact2 | abc |
|---|---|---|---|
| batch / GPU | 8 | 1 | 16 |
| steps | 30000 | 50000 | 75000 |
| action chunk | 50 | 30 | 30 |
| lr | 2.5e-5 | per-component | 1e-4 |

Checkpoints are written under each backend's output dir (shown in the logs).

### π<sub>0</sub> / π<sub>0.5</sub> (openpi)

Trains against openpi's `scripts/train.py` on a LeRobot dataset. The dataset feature keys must
match the config's Input transform. π<sub>0</sub> and π<sub>0.5</sub> run through the same
stack with identical knobs — pick the backend in the GUI (`pi0` / `pi0.5`), which maps to the
openpi configs `pi0_yam` / `pi0_yam_lora` and `pi05_yam` / `pi05_yam_lora` respectively.

`--repo-id` is simply **which dataset** — it's used for the convert output and passed to
training as `--data.repo-id`. You do **not** need to keep it consistent for normalization:
the YAM config pins a fixed `asset_id` (`yam`), so `compute_norm_stats` writes and the server
loads norm-stats under `assets/yam` regardless of the dataset name.

### molmoact2

Runs in `experiments/.venv` (torch cu128 for sm_120). On a single 32 GB card only
`action_expert_only` (frozen VLM, ~8 GB peak) fits comfortably; `lora`/`fft` need more
VRAM. `base checkpoint` is a local HF-format dir (or `allenai/MolmoAct2-BimanualYAM`).

### abc (ABC-DiT)

ABC does **not** read the raw dataset at train time — it reads a prepared cache at
`data/abc_cache/`. The GUI's `task`/`dataset` field is **vestigial**: the launcher hard-codes
`--cache-root=data/abc_cache --mixture-preset=yam_abc_reproduce`, which reads
`{train_real,val_real}/` + `norm_stats.json`.

Build that cache before training:

```bash
# 1. Convert recorded episodes -> ABC release MCAP (per-episode episode.mcap).
#    Lay them out as  <root>/<task>/episode_*/episode.mcap , split into train/ and val/.

# 2. Build the training cache (run in abc's own venv):
cd third_party/policy/abc
.venv/bin/python export_mcap.py <root>/train  ../../../data/abc_cache/train_real 4
.venv/bin/python export_mcap.py <root>/val    ../../../data/abc_cache/val_real   2

# 3. Compute normalization stats FROM THIS DATASET (see gotcha below):
cd ../../..
python scripts/compute_abc_norm_stats.py --cache data/abc_cache --train-dir train_real
```
