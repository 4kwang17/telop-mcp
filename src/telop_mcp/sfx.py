"""SFX library (built-in CC0 sounds + an optional user folder) and the SFX track mixer."""

from __future__ import annotations

import functools
import json
import subprocess
import wave
from pathlib import Path

import numpy as np

SR = 48_000
BUILTIN_DIR = Path(__file__).parent / "sfx"
AUDIO_EXT = {".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac", ".opus"}


def load_library(user_dir: str | None = None) -> dict[str, dict]:
    """name -> {path, anchor, gain_db, seconds, ko, ja, use, license, builtin}. User files override built-ins.

    A user folder may contain ``catalog.json`` ({"sounds": {"name": {"anchor": 0.1, "gain_db": -6, "use": ...}}})
    to set where the cue lands inside the file and its default level; otherwise anchor 0 and -6 dB.
    """
    cat = json.loads((BUILTIN_DIR / "catalog.json").read_text(encoding="utf-8"))
    lib = {}
    for name, m in cat["sounds"].items():
        lib[name] = {**m, "path": str(BUILTIN_DIR / m["file"]), "license": "CC0-1.0", "builtin": True}
    if user_dir:
        d = Path(user_dir).expanduser()
        if not d.is_dir():
            raise ValueError(f"sfx_dir {user_dir!r} is not a folder")
        meta = {}
        if (d / "catalog.json").exists():
            meta = json.loads((d / "catalog.json").read_text(encoding="utf-8")).get("sounds", {})
        for f in sorted(d.iterdir()):
            if f.suffix.lower() in AUDIO_EXT:
                m = meta.get(f.stem, {})
                lib[f.stem] = {"path": str(f), "anchor": float(m.get("anchor", 0.0)),
                               "gain_db": float(m.get("gain_db", -6)), "use": m.get("use", "user sound"),
                               "ko": m.get("ko", f.stem), "ja": m.get("ja", f.stem),
                               "license": m.get("license", "user-provided"), "builtin": False}
    return lib


@functools.lru_cache(maxsize=64)
def load_audio(path: str, sr: int = SR) -> np.ndarray:
    """Mono float32 at ``sr``. Built-in 16-bit WAVs are read directly, anything else through ffmpeg."""
    p = Path(path)
    if p.suffix.lower() == ".wav":
        try:
            with wave.open(str(p), "rb") as w:
                if w.getframerate() == sr and w.getsampwidth() == 2 and w.getnchannels() == 1:
                    return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768.0
        except wave.Error:
            pass
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(p), "-f", "f32le", "-ac", "1", "-ar", str(sr),
                          "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def mix(cues: list[dict], duration: float, lib: dict[str, dict], sr: int = SR) -> tuple[np.ndarray, list[dict]]:
    """Render the cue list to one mono track. Returns (samples, placed) where placed lists the actual file
    start time of each cue (cue time minus the sound's anchor)."""
    n = int(np.ceil(duration * sr)) + 1
    out = np.zeros(n, np.float32)
    placed = []
    for c in cues:
        meta = lib.get(c["sfx"])
        if meta is None:
            continue
        x = load_audio(meta["path"], sr)
        start = float(c["time"]) - float(meta.get("anchor", 0.0))
        i = int(round(start * sr))
        src = x
        if i < 0:
            src, i = x[-i:], 0
        m = min(len(src), n - i)
        if m <= 0:
            continue
        g = 10 ** (float(c.get("gain_db", meta.get("gain_db", -6))) / 20)
        out[i:i + m] += g * src[:m]
        placed.append({**c, "file": meta["path"], "file_start": round(max(0.0, start), 3),
                       "seconds": round(len(x) / sr, 3)})
    peak = float(np.abs(out).max()) if len(out) else 0.0
    if peak > 0.97:  # soft-limit overlaps instead of clipping
        out = np.tanh(out / peak * 1.4) / np.tanh(1.4) * 0.97
    return out, placed


def write_wav(path: str | Path, x: np.ndarray, sr: int = SR, channels: int = 2) -> None:
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
    if channels == 2:
        pcm = np.repeat(pcm[:, None], 2, axis=1).reshape(-1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
