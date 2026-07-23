"""Minimal MP4 read/write helpers for the canonical (default) on-disk format.

Uses OpenCV. The LeRobot path does NOT go through here — LeRobot encodes its own
video from raw frames — so this only backs the YAM-ABC-Reproduce default format.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np


def write_mp4(path: str | Path, frames: list[np.ndarray], fps: int) -> None:
    """Write a list of HxWx3 RGB uint8 frames to an MP4 (mp4v)."""
    import cv2

    if not frames:
        raise ValueError(f"no frames to write for {path}")
    h, w = frames[0].shape[:2]
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, float(fps), (w, h))
    try:
        for fr in frames:
            writer.write(cv2.cvtColor(fr, cv2.COLOR_RGB2BGR))
    finally:
        writer.release()


def read_mp4(path: str | Path) -> list[np.ndarray]:
    """Decode an MP4 back to a list of HxWx3 RGB uint8 frames."""
    import cv2

    cap = cv2.VideoCapture(str(path))
    frames: list[np.ndarray] = []
    try:
        while True:
            ok, bgr = cap.read()
            if not ok:
                break
            frames.append(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    finally:
        cap.release()
    return frames
