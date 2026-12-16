"""License-clean preview backgrounds drawn with numpy (no stock footage).

``speedlines``: 集中線 / 집중선 - the radial focus lines of manga and variety-show title cards, on a deep studio
gradient, so bright telop colours read well. ``plain:#RRGGBB`` gives a flat colour.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np


def _png(path: Path, rgb: np.ndarray) -> None:
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
    path.write_bytes(png)


def _hex(c: str) -> np.ndarray:
    c = c.lstrip("#")
    return np.array([int(c[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float32)


def speedlines(width: int, height: int, seed: int = 3, top: str = "#1B1F4A", bottom: str = "#3B1456",
               line: str = "#FFFFFF") -> np.ndarray:
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    t = (y / max(1, height - 1))[..., None]
    img = _hex(top) * (1 - t) + _hex(bottom) * t
    cx, cy = width * 0.5, height * 0.42
    ang = np.arctan2(y - cy, x - cx)
    r = np.hypot(x - cx, y - cy) / np.hypot(width, height)
    # random wedge rays, thin at the centre-facing end
    n = 150
    centers = np.sort(rng.uniform(-np.pi, np.pi, n))
    widths = rng.uniform(0.004, 0.018, n)
    starts = rng.uniform(0.12, 0.3, n)
    mask = np.zeros_like(r)
    for c, w_, s in zip(centers, widths, starts):
        d = np.abs((ang - c + np.pi) % (2 * np.pi) - np.pi)
        taper = np.clip((r - s) / 0.25, 0, 1)
        mask = np.maximum(mask, (d < w_ * taper).astype(np.float32) * taper)
    img = img * (1 - 0.22 * mask[..., None]) + _hex(line) * 0.22 * mask[..., None]
    # soft spotlight
    spot = np.exp(-(((x - cx) / (width * 0.45)) ** 2 + ((y - cy) / (height * 0.3)) ** 2))
    img = img + 38 * spot[..., None]
    # halftone dots near the bottom edge
    cell = max(8, width // 54)
    gy, gx = (y % cell) - cell / 2, (x % cell) - cell / 2
    rad = cell * 0.45 * np.clip((y / height - 0.72) / 0.28, 0, 1)
    dots = (np.hypot(gx, gy) < rad).astype(np.float32)
    img = img * (1 - 0.18 * dots[..., None]) + 255 * 0.18 * dots[..., None] * np.array([1.0, 0.45, 0.75])
    return np.clip(img, 0, 255).astype(np.uint8)


def make(spec: str, width: int, height: int, out_path: str | Path) -> Path:
    out = Path(out_path)
    if spec.startswith("plain:"):
        rgb = np.broadcast_to(_hex(spec.split(":", 1)[1]).astype(np.uint8), (height, width, 3)).copy()
    else:
        rgb = speedlines(width // 2, height // 2)
        rgb = np.repeat(np.repeat(rgb, 2, axis=0), 2, axis=1)[:height, :width]
        if rgb.shape[0] < height or rgb.shape[1] < width:
            rgb = np.pad(rgb, ((0, height - rgb.shape[0]), (0, width - rgb.shape[1]), (0, 0)), mode="edge")
    _png(out, np.ascontiguousarray(rgb))
    return out
