# Hardware setup

Bring a YAM bimanual station from bare machine to "teleop tracks smoothly." Install the
software first — venv, i2rt build, CAN sudoers — via the [README](../README.md#install);
this guide covers the physical wiring and calibration. For the end-to-end data → train →
deploy flow, continue with [training.md](training.md) and [deploy.md](deploy.md).

## 1. CAN buses

The YAM arms and passive-GELLO leaders talk over CAN. Bus names must match
`configs/station_yam.yaml`:

| Role | Bus name | Config type |
|---|---|---|
| Left follower | `can_left` | `yam_left` |
| Right follower | `can_right` | `yam_right` |
| Left leader | `can_lead_l` | `yam_lead_left` |
| Right leader | `can_lead_r` | `yam_lead_right` |

The GUI brings the buses up for you on **Start Teleop** (that's what the sudoers step
enables). To do it by hand:

```bash
sudo ip link set can_left   up type can bitrate 1000000
sudo ip link set can_lead_l up type can bitrate 1000000
```

If an arm is unresponsive, use **Reset CAN** in the GUI (or re-run the `ip link` command).

### Naming the adapters (udev)

> Fastest path: `python scripts/setup_can_udev.py` walks you through the
> unplug/replug identification and writes `/etc/udev/rules.d/90-can.rules`
> for you. The steps below are the manual equivalent.

Those stable names (`can_left`, `can_lead_l`, …) come from **udev rules** that map each
USB-CAN adapter's serial to a fixed interface name — otherwise Linux assigns `can0/can1/…`
in plug order, which changes between boots. Set this up once (see i2rt's CAN setup guide
for the rule template). To find which physical adapter is which:

1. Plug in **one** adapter, run `ip -br link | grep can` (or `dmesg | tail`) to see the new
   interface and its serial, and label that cable (e.g. "left follower").
2. Repeat one adapter at a time, then write a `/etc/udev/rules.d/*.rules` line per serial
   assigning the name from the table above.

After the rules are in place, `ls /sys/class/net | grep can` should show the named
interfaces, and the bus names in `configs/station_yam.yaml` will resolve correctly.

## 2. Robots & controllers

Edit `configs/station_yam.yaml` (or use the GUI **Station** rail, which detects live
hardware and writes the file):

- Each `robots` entry = a follower arm + its gripper.
- Each `controllers` entry = a leader and the robot it `controls`.

Leader→follower is an **identity map** (both are YAM arms). CAN channels are
derived from the type (`yam_left`→`can_left`, `yam_lead_left`→`can_lead_l`).

## 3. Cameras

List what's connected (each line shows a serial):

```bash
yam-abc-cameras
```

Put a distinct `serial:` in `configs/cameras.yaml` for each camera (required when
several are the same model, e.g. multiple RealSense). Supported `type`s: `realsense`
(RealSense), `decxin_stereo` (side-by-side stereo UVC cam). You can also add/preview
cameras from the GUI Station rail.

## 4. Leader zero calibration

Do this the first time, whenever a leader was moved/re-seated, or if an arm tracks the
wrong way.

**Set the home zero** — hold the leader in the pose that should map to the follower's
home, then:

- GUI: **Zero L** / **Zero R**, confirm; **or**
- Terminal:
  ```bash
  python scripts/calibrate_gello.py zero --controller left
  python scripts/calibrate_gello.py zero --controller right
  ```

**Check joint direction (optional)** — live readout while you wiggle each joint:

```bash
python scripts/calibrate_gello.py monitor --controller left
```

If a follower joint moves the *opposite* way during teleop, flip that joint's sign in
`configs/station_yam.yaml` (`leader_joint_signs`) and restart teleop.

## 5. Verify teleop

```bash
yam-abc-gui                       # http://localhost:8042, Collect tab, previews go live
```

With the buses up, confirm the **YAM leader floats freely in your hand**. Press **Start Teleop**: the
follower eases to the leader's pose, then tracks. It should **never snap**. Watch
the live previews and the loop-Hz readout.

Prefer headless? `yam-abc-teleop --seconds 15` runs teleop from the terminal.

## Safety

Keep a hardware e-stop within reach. The GUI **E-STOP** halts the control loop and any
deploy process immediately; `Ctrl-C` does the same for terminal runs. After an e-stop,
press **Start Teleop** (or restart the rollout) to re-arm.
