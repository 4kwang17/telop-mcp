"""render_telop: plan -> .ass, SFX track + cue list, Remotion props, CapCut-friendly bundle, preview MP4s."""

from __future__ import annotations

import csv
import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

from . import anim, ass, background, layout, styles, video
from .plan import PLAN_FORMAT
from .sfx import SR, load_library, mix, write_wav
from .timeline import audio_duration


class RenderError(RuntimeError):
    pass


def validate(plan: dict) -> None:
    if not isinstance(plan, dict) or plan.get("format") != PLAN_FORMAT:
        raise RenderError(f"plan must be a dict with format={PLAN_FORMAT!r} (as returned by plan_telop)")
    if plan.get("preset") not in styles.PRESETS:
        raise RenderError(f"unknown preset {plan.get('preset')!r}; choose one of {sorted(styles.PRESETS)}")
    for c in plan.get("cards", []):
        if float(c["end"]) <= float(c["start"]):
            raise RenderError(f"card {c.get('id')} ends before it starts")
        for line in c["lines"]:
            for t in line:
                if "text" not in t or "start" not in t:
                    raise RenderError(f"card {c.get('id')}: every token needs text and start")
                for a in (t.get("style") or {}).get("anim") or []:
                    if a not in styles.ANIMS:
                        raise RenderError(f"card {c.get('id')}: unknown animation {a!r}; use {styles.ANIMS}")
    lay = plan.get("layout")
    if lay is not None:
        if not isinstance(lay, dict):
            raise RenderError("plan['layout'] must be an object {x, y, anchor, font_size, scale}")
        for k in ("x", "y", "font_size", "scale"):
            if k in lay and not isinstance(lay[k], (int, float)):
                raise RenderError(f"plan['layout']['{k}'] must be a number (canvas pixels; scale is a factor)")
        if lay.get("font_size", 1) <= 0 or lay.get("scale", 1) <= 0:
            raise RenderError("plan['layout'] font_size and scale must be positive")
        if lay.get("anchor", "bottom") not in ("bottom", "top", "middle"):
            raise RenderError("plan['layout']['anchor'] must be 'bottom', 'top' or 'middle'")


def rate(fps) -> str:
    """ffmpeg rate for a plan fps: 30 -> '30', 29.97002997002997 (30000/1001 as a float) -> '30000/1001'."""
    q = Fraction(fps) if isinstance(fps, str) else Fraction(float(fps)).limit_denominator(1001)
    if q <= 0:
        raise RenderError(f"fps must be positive, got {fps!r}")
    return str(q.numerator) if q.denominator == 1 else f"{q.numerator}/{q.denominator}"


def _ffmpeg(args: list[str], cwd: Path) -> None:
    p = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", *args], cwd=cwd,
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RenderError("ffmpeg failed: " + p.stderr.strip()[-1500:])


def probe(path: Path) -> dict:
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,codec_name,width,height",
                        "-of", "json", str(path)], capture_output=True, text=True)
    try:
        d = json.loads(p.stdout)
        return {"duration": round(float(d["format"]["duration"]), 3),
                "streams": [{k: v for k, v in s.items() if v is not None} for s in d.get("streams", [])]}
    except Exception:
        return {}


VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi")
DUCK_RAMP = 0.15  # s; _duck_expr's ramp, mirrored by the Remotion component


def _duck_expr(ducks: list[dict], ramp: float = DUCK_RAMP) -> str | None:
    terms = []
    for d in ducks:
        a, b = float(d["start"]), float(d["end"])
        g = 10 ** (float(d.get("depth_db", -20)) / 20)
        terms.append((g, f"clip((t-{a:.3f})/{ramp},0,1)*clip(({b:.3f}-t)/{ramp},0,1)", ))
    if not terms:
        return None
    g = min(t[0] for t in terms)
    expr = terms[0][1]
    for _, e in terms[1:]:
        expr = f"max({expr},{e})"
    return f"1-{1 - g:.4f}*{expr}"


def _audio_graph(n_inputs_before: int, has_voice: bool, has_bgm: bool, ducks: list[dict], bgm_db: float,
                 sfx_db: float, voice_sync: bool = False) -> tuple[str, str]:
    """Return (filtergraph, output label). Inputs: sfx at index n, voice next (optional), bgm next (optional).

    voice_sync: the voice is a clip's own audio stream; pad it to the container's t=0 if the stream starts later,
    so amix (which ignores input timestamps) keeps it in sync with the frames. The limiter compensates its 5 ms
    look-ahead (latency=1); without that every preview's audio ran 5 ms late."""
    i = n_inputs_before
    fmt = "aformat=sample_rates=48000:channel_layouts=stereo"
    g = [f"[{i}:a]{fmt},volume={sfx_db}dB[sfx]"]
    labels = ["[sfx]"]
    nxt = i + 1
    if has_voice:
        g.append(f"[{nxt}:a]{fmt}{',aresample=async=1:first_pts=0' if voice_sync else ''},apad[voice]")
        nxt += 1
    if has_bgm:
        duck = _duck_expr(ducks)
        chain = f"[{nxt}:a]{fmt},volume={bgm_db}dB"
        if duck:
            chain += f",volume='{duck}':eval=frame"
        g.append(chain + "[bgm0]")
        if has_voice:
            g.append("[voice]asplit=2[voice1][vkey]")
            g.append("[bgm0][vkey]sidechaincompress=threshold=0.03:ratio=8:attack=15:release=350[bgm]")
            labels = ["[voice1]", "[sfx]", "[bgm]"]
        else:
            labels = ["[sfx]", "[bgm0]"]
    elif has_voice:
        labels = ["[voice]", "[sfx]"]
    if len(labels) > 1:
        g.append("".join(labels) + f"amix=inputs={len(labels)}:normalize=0:dropout_transition=0,"
                 "alimiter=limit=0.95:level=disabled:latency=1[aout]")
    else:
        g.append(f"{labels[0]}alimiter=limit=0.95:level=disabled:latency=1[aout]")
    return ";".join(g), "[aout]"


def _bg_input(bg: str, fps: str, dur: float, loop: bool = True) -> list[str]:
    p = Path(bg)
    if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        return ["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.3f}", "-i", str(p)]
    if not loop:  # the footage itself: its own frames and length
        return ["-i", str(p)]
    return ["-stream_loop", "-1", "-t", f"{dur:.3f}", "-i", str(p)]


def _label_event(text: str) -> str:
    return (r"Dialogue: 9,0:00:00.00,9:59:59.00,Label,,0,0,0,,{\an7\pos(36,36)}" + text)


def _with_label(ass_text: str, label: str, font: str, size: int) -> str:
    style = (f"Style: Label,{font},{size},&H00FFFFFF,&H000000FF,&H64000000,&H64000000,0,0,0,0,100,100,0,0,3,10,0,"
             f"7,20,20,20,1")
    lines = ass_text.splitlines()
    k = next(i for i, l in enumerate(lines) if l.startswith("Style:"))
    lines.insert(k + 1, style)
    lines.append(_label_event(label))
    return "\n".join(lines) + "\n"


def _layer_px(layer: dict, s: float) -> dict:
    out = dict(layer)
    for k in ("bord", "blur"):
        if k in out:
            out[k] = layout.sc(out[k], s)
    if "offset" in out:
        out["offset"] = [layout.sc(v, s) for v in out["offset"]]
    return out


def remotion_props(plan: dict, font: str, files: dict, bgm_db: float = -18.0, sfx_db: float = -2.0,
                   media_frames: dict | None = None) -> dict:
    """timeline.json for remotion/src/Telop.tsx. files: names inside the remotion/ folder (audio, sfx, background,
    bgm). media_frames: {"background": n, "bgm": n} lengths in frames, so the component loops them like the preview
    (-stream_loop). The BGM gets the preview's level and duck windows; the voice-keyed sidechain compression of the
    preview is not reproduced."""
    preset = styles.get_preset(plan["preset"], plan.get("style_overrides"))
    media_frames = media_frames or {}
    lay = layout.for_plan(plan, preset)
    q = Fraction(rate(plan["canvas"].get("fps", 30)))
    fps = q.numerator if q.denominator == 1 else float(q)
    reveal = preset.get("reveal", "card")
    cards = []
    for c in plan["cards"]:
        kind = c.get("kind", "speech")
        c0 = float(c["start"])
        geom = ass.card_geometry(preset, c, int(plan["canvas"]["width"]), lay)
        lines = []
        for li, line in enumerate(c["lines"]):
            toks = []
            for t in line:
                st = {**preset["base"], **{k: v for k, v in (t.get("style") or {}).items() if v is not None}}
                # fit: the same shrink the ASS applies to a line estimated wider than 90 % of the canvas
                toks.append({"text": t["text"], "spaceAfter": bool(t.get("space_after")), "style": st,
                             "fit": round(geom[li]["fit"], 4),
                             "emphasis": t.get("emphasis"),
                             "kf": anim.keyframes(st, int((float(t["start"]) - c0) * 1000),
                                                  reveal if kind == "speech" else "card")})
            lines.append(toks)
        cards.append({"id": c["id"], "kind": kind, "from": int(round(c0 * fps)),
                      "durationInFrames": max(1, int(round((float(c["end"]) - c0) * fps))),
                      "position": c.get("position"), "lines": lines})
    return {
        "format": "telop-remotion/1", "fps": fps, "width": plan["canvas"]["width"], "height": plan["canvas"]["height"],
        "durationInFrames": int(round(float(plan["duration"]) * fps)),
        "fontFamily": font, "fontSize": lay["font_size"], "anchor": lay["anchor"], "x": lay["x"], "y": lay["y"],
        "scale": lay["scale"], "enter": preset.get("enter", "none"),
        "layers": [_layer_px(ly, lay["scale"]) for ly in preset["layers"]],
        "audio": files.get("audio"), "sfxTrack": files.get("sfx"), "sfxDb": sfx_db,
        "background": files.get("background"),
        "backgroundIsVideo": bool(files.get("background")) and Path(files["background"]).suffix.lower() in VIDEO_EXTS,
        "backgroundDurationInFrames": media_frames.get("background"),
        "bgm": files.get("bgm"), "bgmDb": bgm_db, "bgmDurationInFrames": media_frames.get("bgm"),
        "ducks": [{"start": float(d["start"]), "end": float(d["end"]), "depthDb": float(d.get("depth_db", -20)),
                   "reason": d.get("reason", "")} for d in plan.get("ducks", [])],
        "duckRampSeconds": DUCK_RAMP,
        "cards": cards,
        "sfx": [{"frame": int(round(float(q["time"]) * fps)), "sfx": q["sfx"], "gainDb": q["gain_db"],
                 "reason": q.get("reason", "")} for q in plan.get("sfx_cues", [])],
    }


def _srt_ts(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _srt(plan: dict) -> str:
    out = []
    for i, c in enumerate(sorted(plan["cards"], key=lambda c: c["start"]), 1):
        # keep the source spacing: Korean eojeol are spaced, Japanese bunsetsu are not
        text = "\n".join("".join(t["text"] + (" " if t.get("space_after") else "") for t in line).strip()
                         for line in c["lines"])
        out.append(f"{i}\n{_srt_ts(c['start'])} --> {_srt_ts(c['end'])}\n{text}\n")
    return "\n".join(out)


CAPCUT_README = """telop -> CapCut bundle
======================

CapCut desktop keeps its projects as draft folders (draft_content.json + draft_meta_info.json). Recent CapCut /
JianYing builds store their own saved draft_content.json in a non-plaintext (encrypted) form, and the draft schema
changes between releases. telop therefore does not write a CapCut draft; it gives you pieces that import cleanly:

  telop.srt        one cue per telop card. CapCut: Text > Local captions > Import (keeps timing; the styling is
                   CapCut's, so pick a caption template there).
  sfx.wav          the full SFX track, already timed. Drop it on an audio track at 00:00.
  cues.csv         every cue (time, sound, gain, reason) if you prefer placing single sounds yourself;
                   the individual sounds are in sfx/.
  telop_overlay.*  (only if render_telop was called with overlay="webm" or "prores") the fully animated telop
                   on a transparent background; put it on a track above your video. Whether CapCut keeps the alpha
                   channel depends on the CapCut version: ProRes 4444 .mov is the most widely supported.

If you need a real draft, pyCapCut (https://github.com/GuanYixuan/pyCapCut) writes plaintext drafts from Python;
its author reports CapCut 8.2-9.5 opening them on Windows. telop has not tested that path.
"""


def render(plan: dict, output_dir: str, audio_path: str | None = None, background_spec: str | None = "auto",
           bgm_path: str | None = None, preview: bool = True, comparison: bool = False, overlay: str = "none",
           sfx_dir: str | None = None, fonts_dir: str | None = None, font: str | None = None, bgm_db: float = -18.0,
           sfx_db: float = -2.0, crf: int = 20, background_fit: str = "cover", preview_name: str = "preview.mp4",
           remotion: bool = True) -> dict:
    """background_fit: 'cover' scales/crops the background to the canvas and loops a video until the narration
    ends; 'source' treats the background video as the footage being captioned (caption_video): its own frames at
    its own frame rate and length, no scale, crop or loop. The plan canvas must then equal its displayed size."""
    validate(plan)
    out = Path(output_dir).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    W, H = int(plan["canvas"]["width"]), int(plan["canvas"]["height"])
    fps = rate(plan["canvas"].get("fps", 30))
    audio_path = audio_path or (plan.get("source") or {}).get("audio_path")
    if audio_path and not Path(audio_path).exists():
        raise RenderError(f"audio_path {audio_path!r} does not exist")
    if bgm_path and not Path(bgm_path).expanduser().is_file():
        raise RenderError(f"bgm_path {bgm_path!r} does not exist")
    dur = float(plan["duration"])
    if background_fit == "source":
        if not background_spec or not Path(background_spec).expanduser().is_file():
            raise RenderError(f"background_fit='source' needs the footage as background, got {background_spec!r}")
        src_info = video.media_info(str(Path(background_spec).expanduser()))
        if (src_info["width"], src_info["height"]) != (W, H):
            raise RenderError(f"plan canvas {W}x{H} differs from the footage's displayed size "
                              f"{src_info['width']}x{src_info['height']}")
        fps = rate(f"{src_info['fps_num']}/{src_info['fps_den']}")
        dur = src_info["duration"]
    elif background_fit != "cover":
        raise RenderError("background_fit must be 'cover' or 'source'")
    elif audio_path:
        dur = max(dur, audio_duration(audio_path))
    result: dict = {"output_dir": str(out), "duration": round(dur, 3), "files": {}}

    # ---- .ass
    preset = styles.get_preset(plan["preset"], plan.get("style_overrides"))
    ass_text, font_info = ass.build_ass(plan, font_requested=font)
    (out / "telop.ass").write_text(ass_text, encoding="utf-8")
    result["files"]["ass"] = str(out / "telop.ass")
    result["font"] = font_info
    if not font_info["font_installed"]:
        result.setdefault("warnings", []).append(
            f"none of the preset fonts is installed; libass will substitute. Install one of {preset['fonts'][:4]} "
            "or pass fonts_dir.")

    # ---- SFX
    lib = load_library(sfx_dir)
    missing = sorted({q["sfx"] for q in plan.get("sfx_cues", []) if q["sfx"] not in lib})
    if missing:
        result.setdefault("warnings", []).append(f"unknown SFX skipped: {missing}")
    track, placed = mix(plan.get("sfx_cues", []), dur, lib)
    write_wav(out / "sfx.wav", track)
    (out / "cues.json").write_text(json.dumps(placed, ensure_ascii=False, indent=1), encoding="utf-8")
    result["files"]["sfx_wav"] = str(out / "sfx.wav")
    result["files"]["cues_json"] = str(out / "cues.json")
    result["sfx_cues"] = len(placed)

    # ---- background
    bg_file = None
    if preview or comparison or background_spec not in (None, "", "none"):
        spec = background_spec or "auto"
        if spec == "none":
            spec = "plain:#000000"  # previews still need a picture
        if spec in ("auto", "speedlines") or spec.startswith("plain:"):
            bg_file = background.make(spec, W, H, out / "background.png")
        else:
            if not Path(spec).expanduser().exists():
                raise RenderError(f"background {spec!r} does not exist (use 'auto', 'plain:#RRGGBB' or a path)")
            # absolute: ffmpeg runs with cwd = the output folder, where a relative path points nowhere
            bg_file = Path(spec).expanduser().resolve()

    # ---- Remotion props (+ assets next to it so it can be used as --public-dir)
    if remotion:
        rdir = out / "remotion"
        rdir.mkdir(exist_ok=True)
        files = {"sfx": "sfx.wav"}
        shutil.copyfile(out / "sfx.wav", rdir / "sfx.wav")
        if audio_path:
            name = "narration" + Path(audio_path).suffix.lower()
            shutil.copyfile(audio_path, rdir / name)
            files["audio"] = name
        q = Fraction(rate(plan["canvas"].get("fps", 30)))  # the timeline's fps (remotion_props)
        lengths = {}
        if bg_file is not None:
            name = "background" + bg_file.suffix.lower()
            shutil.copyfile(bg_file, rdir / name)
            files["background"] = name
            if bg_file.suffix.lower() in VIDEO_EXTS:  # <OffthreadVideo> looped like -stream_loop in the preview
                lengths["background"] = max(1, int(video.media_info(str(bg_file))["duration"] * q))
        if bgm_path:
            name = "bgm" + Path(bgm_path).suffix.lower()
            shutil.copyfile(Path(bgm_path).expanduser(), rdir / name)
            files["bgm"] = name
            lengths["bgm"] = max(1, int(audio_duration(str(Path(bgm_path).expanduser())) * q))
        props = remotion_props(plan, font_info["font"], files, bgm_db=bgm_db, sfx_db=sfx_db, media_frames=lengths)
        (rdir / "timeline.json").write_text(json.dumps(props, ensure_ascii=False, indent=1), encoding="utf-8")
        result["files"]["remotion_props"] = str(rdir / "timeline.json")

    # ---- CapCut-friendly bundle
    cdir = out / "capcut"
    (cdir / "sfx").mkdir(parents=True, exist_ok=True)
    (cdir / "telop.srt").write_text(_srt(plan), encoding="utf-8")
    shutil.copyfile(out / "sfx.wav", cdir / "sfx.wav")
    with open(cdir / "cues.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["time_s", "file_start_s", "sfx", "gain_db", "file", "reason"])
        for q in placed:
            src = Path(q["file"])
            dst = cdir / "sfx" / src.name
            if not dst.exists():
                shutil.copyfile(src, dst)
            w.writerow([q["time"], q["file_start"], q["sfx"], q["gain_db"], f"sfx/{src.name}", q.get("reason", "")])
    (cdir / "README.txt").write_text(CAPCUT_README, encoding="utf-8")
    result["files"]["capcut_dir"] = str(cdir)

    fonts_opt = ""
    if fonts_dir:
        fd = str(Path(fonts_dir).expanduser().resolve())
        if "'" in fd:
            raise RenderError("fonts_dir must not contain a single quote")
        fonts_opt = f":fontsdir='{fd}'"
    common_v = ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p", "-threads", "4"]
    common_a = ["-c:a", "aac", "-b:a", "160k", "-ar", "48000"]

    def audio_inputs() -> list[str]:
        a = ["-i", str(out / "sfx.wav")]
        if audio_path:
            a += ["-i", str(Path(audio_path).resolve())]
        if bgm_path:
            a += ["-stream_loop", "-1", "-i", str(Path(bgm_path).expanduser().resolve())]
        return a

    source = background_fit == "source"
    agraph, alabel = _audio_graph(1, bool(audio_path), bool(bgm_path), plan.get("ducks", []), bgm_db, sfx_db,
                                  voice_sync=source)
    if source:  # the footage: keep every frame and its timing (libx264 needs even sizes: pad 1 px if odd)
        vprep = "[0:v]" + ("pad=ceil(iw/2)*2:ceil(ih/2)*2," if W % 2 or H % 2 else "") + "format=yuv420p"
        keep = ["-fps_mode", "passthrough"]
    else:
        vprep = f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={fps},format=yuv420p"
        keep = []

    # ---- preview
    if preview:
        graph = f"{vprep},subtitles=filename=telop.ass{fonts_opt}[v];{agraph}"
        _ffmpeg(_bg_input(str(bg_file), fps, dur, loop=not source) + audio_inputs() +
                ["-filter_complex", graph, "-map", "[v]", "-map", alabel, "-t", f"{dur:.3f}", *keep, *common_v,
                 *common_a, "-movflags", "+faststart", preview_name], out)
        result["files"]["preview_mp4"] = str(out / preview_name)
        result["preview_probe"] = probe(out / preview_name)

    # ---- side-by-side: flat auto-captions vs telop
    if comparison:
        plain_font = "Noto Sans CJK KR" if plan.get("language") == "ko" else "Noto Sans CJK JP"
        if plain_font not in styles.installed_families():
            plain_font = font_info["font"]
        lab = int(H * 0.026)
        (out / "plain.ass").write_text(_with_label(ass.build_plain_ass(plan, plain_font), "plain auto-captions",
                                                   plain_font, lab), encoding="utf-8")
        (out / "telop_labeled.ass").write_text(_with_label(ass_text, "telop", plain_font, lab), encoding="utf-8")
        hw, hh = W // 2 - (W // 2) % 2, H // 2 - (H // 2) % 2
        graph = (f"{vprep},split=2[b1][b2];[b1]subtitles=filename=plain.ass{fonts_opt},scale={hw}:{hh}[l];"
                 f"[b2]subtitles=filename=telop_labeled.ass{fonts_opt},scale={hw}:{hh}[r];"
                 f"[l][r]hstack=inputs=2,pad=ceil(iw/2)*2:ceil(ih/2)*2[v];{agraph}")
        _ffmpeg(_bg_input(str(bg_file), fps, dur, loop=not source) + audio_inputs() +
                ["-filter_complex", graph, "-map", "[v]", "-map", alabel, "-t", f"{dur:.3f}", *keep, *common_v,
                 *common_a, "-movflags", "+faststart", "comparison.mp4"], out)
        result["files"]["comparison_mp4"] = str(out / "comparison.mp4")
        result["comparison_probe"] = probe(out / "comparison.mp4")

    # ---- transparent overlay. libass in ffmpeg does not write alpha, so render the telop over black and over
    # white and pull the matte from the difference: W - B = (1 - alpha), B = alpha * colour (unpremultiply).
    if overlay in ("webm", "prores"):
        srcs = []
        for col in ("black", "white"):
            srcs += ["-f", "lavfi", "-i", f"color=c={col}:s={W}x{H}:r={fps}:d={dur:.3f},format=gbrp"]
        sub = f"subtitles=filename=telop.ass{fonts_opt}"
        graph = (f"[0:v]{sub},split=2[b1][b2];[1:v]{sub}[w];"
                 f"[w][b1]blend=all_mode=difference,extractplanes=g,negate[a];"
                 f"[b2][a]alphamerge,unpremultiply=inplace=1[v]")
        if overlay == "webm":
            name = "telop_overlay.webm"
            enc = ["-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "34", "-row-mt", "1",
                   "-deadline", "realtime", "-cpu-used", "8", "-threads", "4", "-auto-alt-ref", "0"]
        else:
            name = "telop_overlay.mov"
            enc = ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", "-threads", "4"]
        _ffmpeg(srcs + ["-filter_complex", graph, "-map", "[v]", "-an", *enc, name], out)
        shutil.copyfile(out / name, cdir / name)
        result["files"]["overlay"] = str(out / name)
    elif overlay not in ("none", "", None):
        raise RenderError("overlay must be 'none', 'webm' or 'prores'")

    (out / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    result["files"]["plan_json"] = str(out / "plan.json")
    return result


def frames(output_dir: str, times: list[float], source: str = "preview", width: int = 540,
           clip_name: str | None = None) -> list[Path]:
    """Grab PNG stills from preview.mp4 / comparison.mp4 (or clip_name) of a render folder."""
    out = Path(output_dir).expanduser().resolve()
    clip = out / (clip_name or ("comparison.mp4" if source == "comparison" else "preview.mp4"))
    if not clip.exists() and source != "comparison":  # a caption_video folder: <stem>.telop.mp4
        found = sorted(out.glob("*.telop.mp4"))
        clip = found[0] if len(found) == 1 else clip
    if not clip.exists():
        raise RenderError(f"{clip} not found: call render_telop with preview=True (or comparison=True) first")
    paths = []
    for t in times:
        p = out / f"frame_{source}_{float(t):07.2f}.png"
        _ffmpeg(["-ss", f"{float(t):.3f}", "-i", str(clip), "-frames:v", "1", "-vf", f"scale={width}:-2", str(p)], out)
        paths.append(p)
    return paths
