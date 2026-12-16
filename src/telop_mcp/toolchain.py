"""Find and run ffmpeg (and ffprobe, when there is one) the same way on Linux, macOS and Windows.

* :func:`ffmpeg_exe` picks ``TELOP_FFMPEG`` if set, else the PATH ffmpeg when its ``-filters`` list has the libass
  ``subtitles`` filter, else the static build shipped by imageio-ffmpeg (a default dependency on macOS and Windows,
  the ``[ffmpeg]`` extra on Linux). Homebrew's core ``ffmpeg`` formula, for one, has no libass.
* :func:`media_info`, :func:`probe` and :func:`duration` use ffprobe when it is on PATH and otherwise parse the
  header that ``ffmpeg -i`` prints, because imageio-ffmpeg ships no ffprobe.
* :func:`run` decodes every child's output as UTF-8 (undecodable bytes replaced), so Korean or Japanese paths and
  messages cannot crash on a non-UTF-8 Windows code page, and closes stdin so a child can never read the MCP
  stdio stream.

Every "ffmpeg missing / no libass" error carries a per-OS install line (:func:`install_hint`).
"""

from __future__ import annotations

import functools
import json
import os
import re
import shutil
import subprocess
import sys
from fractions import Fraction
from pathlib import Path


class ToolchainError(RuntimeError):
    """ffmpeg is missing or unusable; the message says how to fix it."""


def install_hint() -> str:
    """One line naming the install command for this OS first, then the others."""
    hints = {
        "darwin": "macOS: brew install ffmpeg-full (the core 'ffmpeg' formula has no libass)",
        "win32": "Windows: winget install Gyan.FFmpeg",
        "linux": "Linux: sudo apt install ffmpeg (Debian/Ubuntu builds include libass)",
    }
    first = sys.platform if sys.platform in hints else "linux"
    order = [first] + [k for k in hints if k != first]
    return ("Fix: " + "; ".join(hints[k] for k in order) +
            "; or any OS: install telop-mcp with the [ffmpeg] extra, which bundles an ffmpeg with libass "
            "(uvx --from 'telop-mcp[ffmpeg] @ git+https://github.com/4kwang17/telop-mcp' telop-mcp).")


_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run(args: list[str], cwd: str | Path | None = None, timeout: float | None = None,
        check: bool = False) -> subprocess.CompletedProcess:
    """Run a command with text output decoded as UTF-8 (errors replaced) and stdin closed."""
    return subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, encoding="utf-8",
                          errors="replace", stdin=subprocess.DEVNULL, timeout=timeout, check=check,
                          creationflags=_NO_WINDOW)


def run_bytes(args: list[str], cwd: str | Path | None = None, timeout: float | None = None) -> bytes:
    """Run a command and return raw stdout; raise ToolchainError with the (UTF-8 decoded) stderr tail."""
    p = subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, stdin=subprocess.DEVNULL,
                       timeout=timeout, creationflags=_NO_WINDOW)
    if p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace").strip()
        raise ToolchainError(f"{Path(str(args[0])).name} failed: {err[-1500:]}")
    return p.stdout


# ----------------------------------------------------------------------------- locating ffmpeg


def _has_subtitles_filter(exe: str) -> bool:
    try:
        p = run([exe, "-hide_banner", "-filters"], timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return p.returncode == 0 and any(line.split()[1:2] == ["subtitles"] for line in p.stdout.splitlines()
                                     if line.strip())


def _bundled_exe() -> str | None:
    try:
        import imageio_ffmpeg
    except ImportError:
        return None
    try:
        exe = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # the wheel has no binary for this platform, or IMAGEIO_FFMPEG_EXE points nowhere
        return None
    return exe if exe and Path(exe).exists() else None


@functools.lru_cache(maxsize=16)
def _pick(libass: bool, path_env: str, override: str) -> tuple[str, str]:
    """(exe, origin) for the current PATH / TELOP_FFMPEG; cached per environment."""
    if override:
        exe = shutil.which(override) or override
        if not Path(exe).exists():
            raise ToolchainError(f"TELOP_FFMPEG={override!r} does not exist. {install_hint()}")
        if libass and not _has_subtitles_filter(exe):
            raise ToolchainError(f"TELOP_FFMPEG={exe} has no libass 'subtitles' filter, which caption burn-in "
                                 f"needs. {install_hint()}")
        return exe, "TELOP_FFMPEG"
    on_path = shutil.which("ffmpeg", path=path_env or None)
    if on_path and (not libass or _has_subtitles_filter(on_path)):
        return on_path, "PATH"
    bundled = _bundled_exe()
    if bundled and (not libass or _has_subtitles_filter(bundled)):
        return bundled, "imageio-ffmpeg"
    if on_path:
        raise ToolchainError(f"the ffmpeg on PATH ({on_path}) has no libass 'subtitles' filter, which caption "
                             f"burn-in needs, and no bundled ffmpeg is installed. {install_hint()}")
    raise ToolchainError(f"ffmpeg was not found (not on PATH, no bundled build). {install_hint()}")


def ffmpeg_exe(libass: bool = True) -> str:
    """Path of the ffmpeg to use. ``libass=False`` accepts any ffmpeg (decoding, probing, silencedetect)."""
    return _pick(libass, os.environ.get("PATH", ""), os.environ.get("TELOP_FFMPEG", ""))[0]


def ffmpeg_origin(libass: bool = True) -> str:
    """Where :func:`ffmpeg_exe` found its binary: 'TELOP_FFMPEG', 'PATH' or 'imageio-ffmpeg'."""
    return _pick(libass, os.environ.get("PATH", ""), os.environ.get("TELOP_FFMPEG", ""))[1]


def ffprobe_exe() -> str | None:
    """ffprobe next to TELOP_FFMPEG, else on PATH, else None (imageio-ffmpeg has none)."""
    override = os.environ.get("TELOP_FFMPEG", "")
    if override:
        exe = Path(shutil.which(override) or override)
        sib = exe.with_name(exe.name.replace("ffmpeg", "ffprobe"))
        if sib != exe and sib.exists():
            return str(sib)
    return shutil.which("ffprobe")


def ffmpeg(args: list[str], cwd: str | Path | None = None, libass: bool | None = None) -> subprocess.CompletedProcess:
    """Run ffmpeg (no stdin, overwrite, errors only). ``libass`` defaults to whether a subtitles filter is used."""
    if libass is None:
        libass = any("subtitles=" in str(a) for a in args)
    return run([ffmpeg_exe(libass), "-nostdin", "-hide_banner", "-v", "error", "-y", *args], cwd=cwd)


def decode_f32(path: str | Path, sr: int) -> bytes:
    """Decode any audio/video file to mono float32 little-endian PCM at ``sr`` Hz."""
    return run_bytes([ffmpeg_exe(False), "-nostdin", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1",
                      "-ar", str(sr), "-"])


# ----------------------------------------------------------------------------- probing


def _fps(text: str | None) -> Fraction | None:
    """'30000/1001', '29.97', '30', '1k' -> Fraction; NTSC-style decimals snap to N*1000/1001."""
    if not text or text in ("0/0", "N/A"):
        return None
    try:
        if "/" in text:
            n, d = text.split("/")
            return Fraction(int(n), int(d)) if int(d) else None
        mult = 1000 if text.endswith("k") else 1
        x = float(text.rstrip("k")) * mult
    except ValueError:
        return None
    if x <= 0:
        return None
    ntsc = x * 1.001
    if abs(x - round(x)) > 1e-6 and abs(ntsc - round(ntsc)) < 0.01:
        return Fraction(round(ntsc) * 1000, 1001)
    return Fraction(x).limit_denominator(1001)


def _split_top(s: str) -> list[str]:
    """Split an ffmpeg stream description on commas outside parentheses/brackets."""
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def _parse_ffmpeg_header(log: str) -> dict:
    """Parse the input dump of ``ffmpeg -i``: duration and streams (codec, size, fps, tbr, rotation)."""
    dur = None
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", log)
    if m:
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    streams: list[dict] = []
    for line in log.splitlines():
        sm = re.match(r"\s*Stream #\d+:\d+\S*: (Video|Audio|Subtitle|Data|Attachment): (.*)", line)
        if sm:
            kind, desc = sm.group(1).lower(), sm.group(2)
            parts = _split_top(desc)
            st: dict = {"codec_type": kind, "codec_name": parts[0].split()[0] if parts else None}
            if "(attached pic)" in desc:
                st["attached_pic"] = True
            for p in parts:
                if kind == "video":
                    wh = re.match(r"(\d+)x(\d+)\b", p)
                    if wh and "width" not in st:
                        st["width"], st["height"] = int(wh.group(1)), int(wh.group(2))
                    fm = re.match(r"([\d.]+k?) fps$", p)
                    if fm:
                        st["fps"] = fm.group(1)
                    tm = re.match(r"([\d.]+k?) tbr$", p)
                    if tm:
                        st["tbr"] = tm.group(1)
            streams.append(st)
            continue
        rm = re.search(r"rotation of (-?[\d.]+) degrees", line)
        if rm and streams:
            streams[-1]["rotation"] = float(rm.group(1))
    return {"duration": dur, "streams": streams}


def _ffmpeg_header(path: str | Path) -> dict:
    p = run([ffmpeg_exe(False), "-nostdin", "-hide_banner", "-i", str(path)])
    info = _parse_ffmpeg_header(p.stderr)
    if not info["streams"]:
        tail = p.stderr.strip().splitlines()[-1:] or ["no streams"]
        raise ToolchainError(f"cannot read {path}: {tail[0]}")
    return info


def _ffprobe_json(path: str | Path) -> dict | None:
    exe = ffprobe_exe()
    if not exe:
        return None
    p = run([exe, "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,codec_name,width,height,r_frame_rate,avg_frame_rate:"
             "stream_disposition=attached_pic:stream_side_data=rotation:stream_tags=rotate", "-of", "json",
             str(path)])
    try:
        return json.loads(p.stdout)
    except ValueError:
        return None


def probe(path: str | Path) -> dict:
    """{duration, streams:[{codec_type, codec_name, width?, height?}]} like ffprobe; works without ffprobe."""
    exe = ffprobe_exe()
    if exe:  # the exact command render.probe always ran, so results stay identical where ffprobe exists
        p = run([exe, "-v", "error", "-show_entries", "format=duration:stream=codec_type,codec_name,width,height",
                 "-of", "json", str(path)])
        d = json.loads(p.stdout)
        return {"duration": round(float(d["format"]["duration"]), 3),
                "streams": [{k: v for k, v in s.items() if v is not None} for s in d.get("streams", [])]}
    info = _ffmpeg_header(path)
    if info["duration"] is None:
        raise ToolchainError(f"{path}: no duration in the ffmpeg header")
    keep = ("codec_name", "codec_type", "width", "height")
    return {"duration": round(info["duration"], 3),
            "streams": [{k: s[k] for k in keep if s.get(k) is not None} for s in info["streams"]]}


def duration(path: str | Path) -> float:
    """Container duration in seconds (ffprobe when present, else the ``ffmpeg -i`` header, 10 ms resolution)."""
    exe = ffprobe_exe()
    if exe:
        p = run([exe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)])
        try:
            return float(p.stdout.strip())
        except ValueError:
            raise ToolchainError(f"cannot read the duration of {path}: {p.stderr.strip()[-300:]}") from None
    d = _ffmpeg_header(path)["duration"]
    if d is None:
        raise ToolchainError(f"cannot read the duration of {path}")
    return d


def media_info(path: str | Path) -> dict:
    """{width, height, fps_num, fps_den, duration, has_audio, rotation} of a video (or audio) file.

    width/height are the DISPLAYED size (swapped when the display matrix rotates by 90 or 270 degrees); rotation
    is the display-matrix angle in degrees as ffprobe reports it (0 when absent); fps is the stream's real base
    frame rate (r_frame_rate, or the average rate when r_frame_rate is implausible). Audio-only files give
    width = height = 0 and fps 0/1. Works with or without ffprobe.
    """
    p = Path(path).expanduser()
    if not p.exists():
        raise ToolchainError(f"{path} does not exist")
    d = _ffprobe_json(p)
    if d is not None and d.get("streams"):
        streams = d["streams"]
        v = next((s for s in streams if s.get("codec_type") == "video"
                  and not (s.get("disposition") or {}).get("attached_pic")), None)  # cover art is not footage
        rot = 0.0
        if v:
            for sd in v.get("side_data_list") or []:
                if "rotation" in sd:
                    rot = float(sd["rotation"])
            if not rot and (v.get("tags") or {}).get("rotate"):
                rot = -float(v["tags"]["rotate"])  # legacy tag: clockwise, the display matrix is counter-clockwise
        r, avg = (_fps(v.get("r_frame_rate")), _fps(v.get("avg_frame_rate"))) if v else (None, None)
        dur = float((d.get("format") or {}).get("duration") or 0.0)
        has_audio = any(s.get("codec_type") == "audio" for s in streams)
        w, h = (int(v.get("width") or 0), int(v.get("height") or 0)) if v else (0, 0)
    else:
        info = _ffmpeg_header(p)
        v = next((s for s in info["streams"] if s["codec_type"] == "video" and not s.get("attached_pic")), None)
        rot = float(v.get("rotation", 0.0)) if v else 0.0
        r, avg = (_fps(v.get("tbr")), _fps(v.get("fps"))) if v else (None, None)
        dur = float(info["duration"] or 0.0)
        has_audio = any(s["codec_type"] == "audio" for s in info["streams"])
        w, h = (int(v.get("width", 0)), int(v.get("height", 0))) if v else (0, 0)
    fps = r
    if fps is None or (avg is not None and (fps > 2 * avg or fps > 240)):
        fps = avg
    if fps is None:
        fps = Fraction(0, 1)
    if round(abs(rot)) % 180 == 90:
        w, h = h, w
    return {"width": w, "height": h, "fps_num": fps.numerator, "fps_den": fps.denominator,
            "duration": round(dur, 3), "has_audio": has_audio, "rotation": rot}


def ffmpeg_version(exe: str) -> str:
    p = run([exe, "-hide_banner", "-version"], timeout=30)
    first = (p.stdout.splitlines() or ["?"])[0]
    m = re.match(r"ffmpeg version (\S+)", first)
    return m.group(1) if m else first
