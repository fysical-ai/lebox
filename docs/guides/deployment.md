# Deploying a LeBox rig

How to set up the computer that a box, an SO-101 arm and a camera are plugged into, so that recording and policy runs work the same every time. Written for Ubuntu; the first rig runs Ubuntu 24.04.

## What a rig is

| Part | Connected by |
|---|---|
| LeBox | its own bus servo adapter (USB) and a 5 V supply |
| SO-101 follower arm | its own bus servo adapter and a 12 V supply |
| SO-101 leader arm (for recording) | its own bus servo adapter and a 5 V supply |
| Cameras | USB |

Each servo bus has its own adapter. Never run LeRobot's motor setup or calibration on the box's port, nor `lebox setup-motors` or `lebox calibrate` on an arm's port: both re-zero servos.

A rig does not need a graphics card. ACT runs on the processor at the arm's 30 Hz; training can run elsewhere (for example on Hugging Face).

## 1. Python environment

LeRobot 0.7 needs Python 3.12. With conda:

```bash
conda create -n lebox python=3.12 -y
conda activate lebox
conda install -c conda-forge ffmpeg evdev -y        # pip cannot build evdev without a compiler
pip install "lerobot[core_scripts,feetech]==0.7.0"
```

Then LeBox, in one of three ways:

```bash
# a release from PyPI (recommended for a rig)
pip install "lebox==0.1.0" "lerobot_strategy_lebox==0.1.0"

# a release straight from GitHub, by tag
pip install "lebox @ git+https://github.com/fysical-ai/lebox@v0.1.0" \
    "lerobot_strategy_lebox @ git+https://github.com/fysical-ai/lebox@v0.1.0#subdirectory=lerobot_strategy_lebox"

# a development checkout, when changing the code on the rig
git clone https://github.com/fysical-ai/lebox ~/lebox
pip install -e ~/lebox -e ~/lebox/lerobot_strategy_lebox
```

Pin a version on a rig that produces results, and write it down with the results: `lebox --version`.

A box on its own, without LeRobot, needs only Python 3.10 or newer and `pip install lebox`.

## 2. Stable port names

USB serial ports are numbered in the order the adapters are plugged in, so `/dev/ttyACM0` today may be the arm tomorrow. The udev rules in [`deploy/`](../../deploy/) give each adapter a fixed name and make it readable without `sudo`.

Plug in all three adapters, then find their serial numbers:

```bash
ls /dev/serial/by-id/
# usb-1a86_USB_Single_Serial_5B91026377-if00  ...
```

The serial is the part after `Serial_`. `lebox ping --port /dev/serial/by-id/...` tells you which one is the box (ids 1 to 4, about 5 V). Then:

```bash
deploy/install-udev.sh <box serial> <follower serial> <leader serial>
```

It shows the rules and asks before writing `/etc/udev/rules.d/99-lebox.rules`. Afterwards the adapters are `/dev/lebox-box`, `/dev/lebox-follower` and `/dev/lebox-leader`. It also adds you to the `dialout` group if needed; log out and in once.

## 3. Environment

```bash
mkdir -p ~/.config/lebox
cp deploy/lebox.env.example ~/.config/lebox/env      # then edit HF_USER
echo '[ -f ~/.config/lebox/env ] && . ~/.config/lebox/env' >> ~/.bashrc
```

With `LEBOX_PORT` set, every `lebox` command uses the box without `--port`. `$BOX`, `$FOLLOWER` and `$LEADER` are for the LeRobot commands:

```bash
lebox-record --robot.type=so101_follower --robot.port=$FOLLOWER --robot.id=follower \
    --teleop.type=so101_leader --teleop.port=$LEADER --teleop.id=leader \
    --dataset.repo_id=$HF_USER/lebox_moves --box.port=$BOX
```

| Variable | Used by | Meaning |
|---|---|---|
| `LEBOX_PORT` | `lebox` | the box's port when `--port` is not given |
| `LEBOX_HOME` | `lebox`, both LeRobot commands | where calibrations live (default `~/.lebox`) |

## 4. Calibrate and check

For a box that is new to this computer:

```bash
lebox ping                 # four servos, ids 1 to 4, about 5 V, cap 30 %
lebox calibrate            # finds every module's hard stops; see hardware/commissioning.md
lebox monitor --once
lebox selftest --n 10
```

The calibration is saved to `~/.lebox/calibration/box.json`. It belongs to the box, not to the computer: copy it with the box if the box moves to another rig, and keep a backup. Every command refuses a calibration that no longer fits the servos, so a stale file cannot drive a module into a stop; the fix is `lebox calibrate` again.

## 5. Where results go

`lebox suite run`, `lebox-record` and `lerobot-rollout --strategy.type=lebox` write to the folder given by `--out` (or `--strategy.out`). Keep one folder per policy checkpoint, outside the repository (`runs/` is ignored by git). `lebox suite report <folder>` summarises a run, and a run can be resumed.

## Upgrading

```bash
pip install -U "lebox==<new>" "lerobot_strategy_lebox==<new>"
lebox --version
lebox monitor --once
```

Read [CHANGELOG.md](../../CHANGELOG.md) first: a change to the standard test or to scoring makes new results incomparable with old ones, and the changelog says when that happens. A software upgrade does not need a new calibration unless the changelog says so.

## Checklist for a working rig

- [ ] `lebox --version` shows the pinned version
- [ ] `ls -l /dev/lebox-*` shows three adapters
- [ ] `lebox ping` shows four servos without `--port`
- [ ] `lebox monitor --once` reads every module at its marking
- [ ] `lerobot-rollout --strategy.type=lebox --help | grep strategy.port` finds the strategy
- [ ] a short run: `lebox task run "C4 > C0"` with a hand, `success`
