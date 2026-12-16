"""caption_video: the user's own clip in, the captioned clip out, in one call.

probe (displayed size, exact frame rate, duration, audio) -> local ASR when needed (cached) -> make_plan at the
clip's own canvas -> render.render over the clip's own frames with its own audio + SFX. Nothing is cropped,
looped or resampled in time, and it is the same plan/render path as plan_telop + render_telop.

All probing goes through :func:`media_info` (backed by :mod:`toolchain`, so ffprobe is optional).
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import time
from pathlib import Path


def media_info(path: str) -> dict:
    """{width, height, fps_num, fps_den, duration, has_audio, rotation} of a video file.

    A thin contract over :func:`toolchain.media_info`, which uses ffprobe when it is on PATH and otherwise parses
    the ``ffmpeg -i`` header (imageio-ffmpeg ships no ffprobe). width/height are the DISPLAYED size: a
    display-matrix rotation of 90/270 degrees swaps them, as players and ffmpeg's autorotate do. fps is the exact
    rational frame rate (30000/1001 stays 30000/1001). rotation is normalised to 0..359. Raises ValueError when
    the file is missing or has no video stream (cover art in an audio file does not count).
    """
    from . import toolchain

    p = Path(path).expanduser()
    if not p.is_file():
        raise ValueError(f"video not found: {path}")
    try:
        info = toolchain.media_info(p)
    except toolchain.ToolchainError as e:
        raise ValueError(f"{path}: {e}") from e
    if not info["width"] or not info["height"]:
        raise ValueError(f"{path}: no video stream found")
    if not info["duration"] or info["duration"] <= 0:
        raise ValueError(f"{path}: could not read the duration")
    if not info["fps_num"]:
        info["fps_num"], info["fps_den"] = 30, 1
    info["rotation"] = int(round(float(info["rotation"]))) % 360
    return info


def _writable(d: Path) -> bool:
    try:
        d.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=d, prefix=".telop-write-test-"):
            pass
        return True
    except OSError:
        return False


def output_dir_for(video: Path, output_dir: str | None) -> Path:
    """<video dir>/<stem>.telop/, or a stable per-clip temp folder if that is not writable."""
    if output_dir:
        p = Path(output_dir).expanduser().resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p
    p = video.parent / f"{video.stem}.telop"
    if _writable(p):
        return p
    tag = hashlib.sha1(str(video).encode("utf-8")).hexdigest()[:10]
    p = Path(tempfile.gettempdir()) / "telop-mcp" / f"{video.stem}-{tag}.telop"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _extract_audio(video: Path, dst: Path) -> None:
    """16 kHz mono WAV for silence detection / ASR. t=0 is the container's t=0 (late audio is padded)."""
    from . import toolchain

    r = toolchain.run([toolchain.ffmpeg_exe(libass=False), "-nostdin", "-v", "error", "-y", "-i", str(video), "-vn",
                       "-map", "0:a:0", "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", "16000",
                       "-c:a", "pcm_s16le", str(dst)])
    if r.returncode != 0:
        raise RuntimeError("ffmpeg could not read the clip's audio: " + r.stderr.strip()[-800:])


def _transcript(video: Path, audio: Path, out: Path, language: str, model: str, device: str) -> tuple[Path, bool]:
    """transcript.json in the output folder, reused while the clip (path, size, mtime) and model/language match."""
    st = video.stat()
    key = {"video": str(video), "size": st.st_size, "mtime_ns": st.st_mtime_ns, "model": model, "language": language}
    tj, kj = out / "transcript.json", out / "transcript.key.json"
    if tj.is_file() and kj.is_file():
        try:
            if json.loads(kj.read_text(encoding="utf-8")) == key:
                return tj, True
        except (OSError, json.JSONDecodeError):
            pass
    from . import transcribe as tr

    if not tr.available():
        raise RuntimeError("this clip needs transcription, but faster-whisper is not installed. Install the extra: "
                           "uvx --from 'telop-mcp[transcribe] @ git+https://github.com/4kwang17/telop-mcp' telop-mcp; "
                           "or pass `script` (the spoken text) or `transcript`.")
    tr.transcribe_to_file(str(audio), str(tj), language=language, model=model, device=device)
    kj.write_text(json.dumps(key, ensure_ascii=False), encoding="utf-8")
    return tj, False


def emphasis_moments(plan: dict, n: int = 3) -> list[float]:
    """Up to n times (s) where an emphasised word has finished its entrance, strongest first, spread over the clip."""
    cands = []
    for c in plan["cards"]:
        if c.get("kind", "speech") != "speech":
            continue
        for line in c["lines"]:
            for t in line:
                e = t.get("emphasis")
                if e:
                    at = min(float(t["start"]) + 0.35, float(c["end"]) - 0.05)
                    cands.append((-int(e.get("strength", 2)), at))
    chosen: list[float] = []
    for _, at in sorted(cands):
        if all(abs(at - o) > 1.0 for o in chosen):
            chosen.append(at)
        if len(chosen) == n:
            break
    return sorted(chosen)


def caption_clip(video_path: str, script: str | None = None, transcript: str | None = None, language: str = "auto",
                 preset: str = "auto", emphasis: list[dict] | None = None, sfx_cues: list[dict] | None = None,
                 style_overrides: dict | None = None, output_dir: str | None = None, model: str = "medium",
                 device: str = "auto", n_frames: int = 3) -> dict:
    """Caption one clip. Returns paths, summary, stats, plan_path and frame paths (never the plan itself)."""
    from . import plan as planmod
    from . import render

    t0 = time.perf_counter()
    src = Path(video_path).expanduser()
    if not src.is_file():
        raise ValueError(f"video_path {video_path!r} does not exist")
    src = src.resolve()
    info = media_info(str(src))
    if not info["has_audio"] and not script and not transcript:
        raise ValueError("the clip has no audio stream, so there is nothing to transcribe: pass `script` (the text "
                         "to caption, timed at a reading rate) or `transcript` (SRT/VTT/whisper JSON)")
    out = output_dir_for(src, output_dir)
    warnings: list[str] = []
    secs = {"probe": round(time.perf_counter() - t0, 2), "transcribe": 0.0}
    audio = out / ".source_audio.wav" if info["has_audio"] else None
    transcript_path, reused = None, None
    try:
        if audio is not None:
            _extract_audio(src, audio)
            if transcript is None:
                from . import transcribe as tr

                if script and not tr.available():
                    warnings.append("faster-whisper is not installed: the script is timed by silence detection, "
                                    "which is approximate. Install the [transcribe] extra for word timing.")
                else:
                    t1 = time.perf_counter()
                    transcript_path, reused = _transcript(src, audio, out, language, model, device)
                    secs["transcribe"] = round(time.perf_counter() - t1, 2)
        t1 = time.perf_counter()
        fps = info["fps_num"] / info["fps_den"]
        try:
            plan = planmod.make_plan(
                transcript=transcript or (str(transcript_path) if transcript_path else None), script=script,
                audio_path=str(audio) if audio is not None else None, language=language, preset=preset,
                width=info["width"], height=info["height"], fps=int(fps) if fps == int(fps) else fps,
                emphasis=emphasis or [], sfx_cues=sfx_cues or [], style_overrides=style_overrides)
        except ValueError as e:
            if "no text" in str(e):
                raise ValueError("no speech was found in the clip's audio: pass `script` (the text to caption) or "
                                 "`transcript`") from e
            raise
        secs["plan"] = round(time.perf_counter() - t1, 2)
    finally:
        if audio is not None:
            audio.unlink(missing_ok=True)
    plan["source"]["audio_path"] = str(src) if info["has_audio"] else None  # the clip's own sound is the voice

    t1 = time.perf_counter()
    name = f"{src.stem}.telop.mp4"
    res = render.render(plan, str(out), audio_path=str(src) if info["has_audio"] else None,
                        background_spec=str(src), background_fit="source", preview=True, preview_name=name,
                        remotion=False, crf=18)
    secs["render"] = round(time.perf_counter() - t1, 2)
    warnings += res.get("warnings", [])
    times = [t for t in emphasis_moments(plan, n_frames) if t < info["duration"] - 0.05]
    frame_paths = render.frames(str(out), times, "preview", 768 if info["width"] > info["height"] else 432,
                                clip_name=name) if times else []
    secs["total"] = round(time.perf_counter() - t0, 2)
    n_emph = sum(1 for c in plan["cards"] for ln in c["lines"] for t in ln if t.get("emphasis"))
    files = {"video": str(out / name), "ass": res["files"]["ass"], "sfx_wav": res["files"]["sfx_wav"],
             "cues_json": res["files"]["cues_json"], "capcut_dir": res["files"]["capcut_dir"],
             "frames": [str(p) for p in frame_paths]}
    if transcript_path:
        files["transcript"] = str(transcript_path)
    rate = f"{info['fps_num']}/{info['fps_den']}" if info["fps_den"] != 1 else str(info["fps_num"])
    out_dict = {
        "output_dir": str(out),
        "files": files,
        "plan_path": res["files"]["plan_json"],
        "summary": planmod.summarize(plan),
        "stats": {"cards": len(plan["cards"]), "emphasised_words": n_emph, "sfx_cues": len(plan["sfx_cues"]),
                  "language": plan["language"], "preset": plan["preset"], "timing_source": plan["source"]["kind"],
                  "canvas": f"{info['width']}x{info['height']}", "fps": rate, "duration": info["duration"],
                  "rotation": info["rotation"], "layout": plan["layout"], "font": res.get("font", {}).get("font")},
        "transcript_reused": reused,
        "seconds": secs,
        "next": "To direct it, call caption_video again with `emphasis` / `sfx_cues` / `style_overrides` (the "
                "transcript is cached), or edit plan_path and pass it to render_telop for a comparison, a "
                "transparent overlay or Remotion props.",
    }
    if warnings:
        out_dict["warnings"] = warnings
    return out_dict
