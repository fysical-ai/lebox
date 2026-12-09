"""Where the demonstrations began: the arm's start pose, read from a recorded dataset.

    python -m lerobot_strategy_lebox.start_pose <dataset repo id> <out.json> [dataset root]

Takes the joint positions in the first frame of every episode and writes their
median, joint by joint, as the file ``--strategy.start_pose`` reads. Prints the
spread, so a dataset whose episodes began in different places shows.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

STATE = "observation.state"


def pose_from_first_frames(names: list[str], states: np.ndarray) -> tuple[dict[str, float], dict[str, float]]:
    """The median first-frame position of each joint, and each joint's spread (max minus min)."""
    states = np.asarray(states, dtype=float)
    if states.ndim != 2 or states.shape[1] != len(names) or not len(states):
        raise ValueError(f"expected one row of {len(names)} joint positions per episode, got shape {states.shape}")
    median = np.median(states, axis=0)
    spread = states.max(axis=0) - states.min(axis=0)
    return (
        {name: round(float(value), 3) for name, value in zip(names, median, strict=True)},
        {name: round(float(value), 3) for name, value in zip(names, spread, strict=True)},
    )


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if len(args) not in (2, 3):
        raise SystemExit(__doc__)
    from lerobot.datasets.lerobot_dataset import LeRobotDataset

    dataset = LeRobotDataset(args[0], root=args[2] if len(args) == 3 else None, download_videos=False)
    names = list(dataset.meta.features[STATE]["names"])
    table = dataset.hf_dataset.select_columns(["frame_index", STATE]).with_format("numpy")
    first = np.asarray(table["frame_index"]) == 0
    pose, spread = pose_from_first_frames(names, np.asarray(table[STATE])[first])
    out = Path(args[1]).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"dataset": args[0], "episodes": int(first.sum()), "pose": pose}, indent=2) + "\n")
    print(f"start pose from the first frame of {int(first.sum())} episodes of {args[0]}:")
    for name in names:
        print(f"  {name:20s} {pose[name]:9.2f}   spread {spread[name]:6.2f}")
    print(f"written to {out}")


if __name__ == "__main__":
    main()
