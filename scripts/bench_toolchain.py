"""Do captions come out visible, and in the requested font, across toolchain setups? (Linux)

    uv run --extra ffmpeg python scripts/bench_toolchain.py --fonts <fetched font cache> --work <scratch dir> \
        [--server-python <python of the tree under test>] [--label NAME] [--reference <report.json>] \
        [--configs abcde] [--offline] [--transcript t.json] [--script s.txt] [--audio a.wav]

Each configuration starts a fresh stdio server with the official MCP SDK client and makes two calls:
plan_telop {transcript?, script, audio_path, preset: kr-variety} (so audio_duration and speech_regions run) and
render_telop {plan, audio_path, background: plain:#202020, preview: true} (burn-in + probe).

  a  system ffmpeg + ffprobe + fontconfig, empty telop font cache       (the reference: output must not change)
  b  PATH with neither ffmpeg nor ffprobe (the server finds imageio-ffmpeg's bundled build), FONTCONFIG_FILE
     pointing to an empty config, fetched fonts in the cache
  c  system ffmpeg, empty cache, render_telop fonts_dir = a folder holding only Black Han Sans
  d  a fake `ffmpeg` first on PATH: its -filters list lacks subtitles/ass and it exits 1 when the subtitles
     filter is used (otherwise it runs the real ffmpeg), fetched fonts in the cache
  e  PATH without fc-list (ffmpeg and ffprobe only; the macOS/Windows situation), fetched fonts in the cache

Checks per configuration:
  ok        both calls succeed
  visible   at an emphasised word, mean |frame - #202020| (0-255, RGB) inside the caption box the plan predicts
            (anchor from plan['layout'] or the preset, width from the estimated line widths, 1.18 x font size per
            line) is > 10
  ass       family named by the ASS 'Telop' style
  libass    the font files libass opens for that ASS, obtained by re-running the same ffmpeg binary the server
            used in that configuration on the output telop.ass with the same fontsdir and FONTCONFIG_FILE
            (`-v info` fontselect log), plus any "failed to find any fallback" glyph failures
Pass (b-e): ok, visible, ass == libass family == 'Black Han Sans', no glyph failures.
Pass (a): ok, visible, and telop.ass md5 + the decoded frame md5 equal to --reference's configuration a (when
given). --offline runs the server under `bwrap --unshare-net` (no network namespace).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

WANT = "Black Han Sans"
BG = (0x20, 0x20, 0x20)
DEFAULT_SCRIPT = "어제 복권을 샀거든요.\n근데 알고 보니 일등 당첨! 무려 이십억 원!\n대박! 사실 꿈이었어요. 망했다.\n"


def synth_audio(path: Path, script: str) -> None:
    """Speech-like bursts (one per line, 1.8 s) separated by 0.6 s silences: enough for silencedetect timing."""
    import wave

    sr = 48000
    parts = []
    for i, _ in enumerate([l for l in script.splitlines() if l.strip()]):
        t = np.arange(int(1.8 * sr)) / sr
        env = np.clip(np.sin(np.pi * t / 1.8) * 3, 0, 1)
        parts += [0.3 * env * np.sin(2 * np.pi * (180 + 40 * i) * t) * (1 + 0.5 * np.sin(2 * np.pi * 5 * t)),
                  np.zeros(int(0.6 * sr))]
    x = (np.clip(np.concatenate(parts), -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(x.tobytes())


def tool_ffmpeg() -> str:
    """The bench's own ffmpeg for frame analysis (never part of a configuration)."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def make_fake_ffmpeg(d: Path, real: str) -> None:
    d.mkdir(parents=True, exist_ok=True)
    f = d / "ffmpeg"
    f.write_text("#!/bin/sh\n"
                 "# an ffmpeg built without libass (like Homebrew's core formula): no subtitles/ass filter\n"
                 f'case " $* " in *" -filters "*) "{real}" "$@" | grep -v -E " (subtitles|ass) "; exit 0;; esac\n'
                 "case \"$*\" in *subtitles=*) echo \"No such filter: 'subtitles'\" >&2; exit 1;; esac\n"
                 f'exec "{real}" "$@"\n')
    f.chmod(0o755)


def link_bin(d: Path, names: list[str]) -> None:
    d.mkdir(parents=True, exist_ok=True)
    for n in names:
        src = shutil.which(n)
        if src and not (d / n).exists():
            (d / n).symlink_to(src)


def configs(work: Path, fonts: Path) -> dict[str, dict]:
    empty_cache = work / "empty-cache"
    empty_cache.mkdir(parents=True, exist_ok=True)
    fc_empty = work / "fontconfig-empty.conf"
    fc_empty.write_text('<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n<fontconfig></fontconfig>\n')
    bhs = work / "fonts_dir_bhs"
    bhs.mkdir(parents=True, exist_ok=True)
    src = next(fonts.rglob("BlackHanSans-Regular.ttf"))
    for f in (src, src.with_name("OFL.txt")):
        if not (bhs / f.name).exists():
            shutil.copyfile(f, bhs / f.name)
    sys_path = os.environ["PATH"]
    make_fake_ffmpeg(work / "fakebin", shutil.which("ffmpeg") or "/usr/bin/ffmpeg")
    link_bin(work / "no-fclist-bin", ["ffmpeg", "ffprobe"])
    (work / "empty-bin").mkdir(parents=True, exist_ok=True)
    return {
        "a": {"what": "system ffmpeg + system fonts, empty cache",
              "env": {"PATH": sys_path, "TELOP_FONT_CACHE": str(empty_cache)}},
        "b": {"what": "no ffmpeg/ffprobe on PATH (bundled imageio-ffmpeg), empty fontconfig, fetched fonts",
              "env": {"PATH": str(work / "empty-bin"), "TELOP_FONT_CACHE": str(fonts),
                      "FONTCONFIG_FILE": str(fc_empty)}},
        "c": {"what": "system ffmpeg, empty cache, fonts_dir with Black Han Sans",
              "env": {"PATH": sys_path, "TELOP_FONT_CACHE": str(empty_cache)}, "fonts_dir": str(bhs)},
        "d": {"what": "fake ffmpeg without libass first on PATH, fetched fonts",
              "env": {"PATH": f"{work / 'fakebin'}:{sys_path}", "TELOP_FONT_CACHE": str(fonts)}},
        "e": {"what": "no fc-list on PATH (ffmpeg + ffprobe only), fetched fonts",
              "env": {"PATH": str(work / "no-fclist-bin"), "TELOP_FONT_CACHE": str(fonts)}},
    }


def server_ffmpeg(py: str, env: dict) -> str | None:
    """The ffmpeg the tree under test burns subtitles with in this environment."""
    full = {**os.environ, **env}
    p = subprocess.run([py, "-c", "from telop_mcp import toolchain; print(toolchain.ffmpeg_exe())"],
                       capture_output=True, text=True, env=full)
    if p.returncode == 0:
        return p.stdout.strip()
    if "toolchain" in p.stderr and "ImportError" in p.stderr:  # a tree from before the toolchain: PATH lookup
        return shutil.which("ffmpeg", path=env["PATH"])
    return None


def libass_fonts(exe: str, out: Path, fontsdir: str | None, env: dict, dur: float) -> tuple[list[str], list[str]]:
    vf = "subtitles=filename=telop.ass" + (f":fontsdir={fontsdir}" if fontsdir else "")
    p = subprocess.run([exe, "-nostdin", "-hide_banner", "-v", "info", "-f", "lavfi", "-i",
                        f"color=c=0x202020:s=270x480:r=10:d={dur:.2f}", "-vf", vf, "-f", "null", "-"],
                       cwd=out, capture_output=True, encoding="utf-8", errors="replace", env={**os.environ, **env})
    used = list(dict.fromkeys(re.findall(r"fontselect: \((.+?), \d+, \d+\) -> (.+?), \d+, ", p.stderr)))
    failed = list(dict.fromkeys(re.findall(r"failed to find any fallback with glyph (0x[0-9A-Fa-f]+)", p.stderr)))
    return [f"{a} -> {b}" for a, b in used], failed


def frame(video: Path, t: float) -> np.ndarray:
    raw = subprocess.run([tool_ffmpeg(), "-nostdin", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video),
                          "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8)


def payload(res):
    if res.is_error:
        return None, " ".join(getattr(c, "text", "") for c in res.content)[:600]
    return (res.structured_content if res.structured_content is not None else json.loads(res.content[0].text)), None


def caption_box(plan: dict, t: float) -> tuple[int, int, int, int]:
    """(x0, y0, x1, y1) of the card shown at t, as the plan predicts it."""
    from telop_mcp import styles
    from telop_mcp.plan import em_width

    preset = styles.get_preset(plan["preset"], plan.get("style_overrides"))
    lay = {**{k: preset[k] for k in ("x", "y", "anchor", "font_size")}, **(plan.get("layout") or {})}
    W, H = plan["canvas"]["width"], plan["canvas"]["height"]
    card = next(c for c in plan["cards"] if c["start"] <= t < c["end"])
    fs = float(lay["font_size"])
    widths = [sum(em_width(tk["text"] + (" " if tk.get("space_after") else "")) for tk in line) * fs
              for line in card["lines"]]
    w = min(max(widths), 0.9 * W)
    h = len(card["lines"]) * fs * 1.18
    x, y = float(lay["x"]), float(lay["y"])
    y0 = {"top": y, "middle": y - h / 2}.get(lay["anchor"], y - h)
    return int(max(0, x - w / 2)), int(max(0, y0)), int(min(W, x + w / 2)), int(min(H, y0 + h))


async def run_config(name: str, cfg: dict, a, work: Path) -> dict:
    out = work / f"out-{a.label}-{name}"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    cmd, args = a.server_python, ["-m", "telop_mcp.server"]
    if a.offline:
        cmd = shutil.which("bwrap") or "bwrap"
        args = ["--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--bind", str(work), str(work),
                "--unshare-net", a.server_python, "-m", "telop_mcp.server"]
    rec: dict = {"config": name, "what": cfg["what"], "env": cfg["env"], "server": [cmd, *args], "ok": False}
    plan_args = {"script": a.script_text, "audio_path": str(a.audio), "preset": "kr-variety",
                 "output_dir": str(out)}
    if a.transcript:
        plan_args["transcript"] = str(a.transcript)
    render_args = {"output_dir": str(out / "render"), "audio_path": str(a.audio), "background": "plain:#202020",
                   "preview": True}
    if cfg.get("fonts_dir"):
        render_args["fonts_dir"] = cfg["fonts_dir"]
    rec["calls"] = [["plan_telop", plan_args], ["render_telop", {**render_args, "plan": "<plan_telop result>"}]]
    try:
        params = StdioServerParameters(command=cmd, args=args, env=cfg["env"], cwd=str(work))
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as s:
                await s.initialize()
                t0 = time.time()
                plan, err = payload(await s.call_tool("plan_telop", plan_args, read_timeout_seconds=900))
                rec["plan_seconds"] = round(time.time() - t0, 2)
                if plan is not None:
                    t0 = time.time()
                    res, err = payload(await s.call_tool("render_telop", {**render_args, "plan": plan["plan"]},
                                                         read_timeout_seconds=1800))
                    rec["render_seconds"] = round(time.time() - t0, 2)
    except Exception as e:  # a crashed server is a measurement too
        err = f"{type(e).__name__}: {e}"
    if err:
        rec["error"] = err[:600]
        return rec
    rec["ok"] = True
    r = out / "render"
    ass_text = (r / "telop.ass").read_text(encoding="utf-8")
    rec["ass_family"] = re.search(r"^Style: Telop,([^,]+),", ass_text, re.M).group(1)
    rec["ass_md5"] = hashlib.md5(ass_text.encode("utf-8")).hexdigest()
    rec["font_info"], rec["warnings"] = res.get("font"), res.get("warnings")
    rec["preview_probe"] = res.get("preview_probe")
    p = plan["plan"]
    W, H = p["canvas"]["width"], p["canvas"]["height"]
    emph = [(float(t["start"]), float(c["end"])) for c in p["cards"] for line in c["lines"] for t in line
            if t.get("emphasis")]
    t_emph = next(s + 0.35 for s, e in emph if s + 0.35 < e)
    px = frame(r / "preview.mp4", t_emph)
    rec["frame_time"], rec["frame_md5"] = round(t_emph, 3), hashlib.md5(px.tobytes()).hexdigest()
    img = px.reshape(H, W, 3).astype(np.int16)
    x0, y0, x1, y1 = caption_box(p, t_emph)
    rec["caption_box"] = [x0, y0, x1, y1]
    rec["box_diff"] = round(float(np.abs(img[y0:y1, x0:x1] - np.array(BG)).mean()), 2)
    exe = server_ffmpeg(a.server_python, cfg["env"])
    fontsdir = "telop_fonts" if (r / "telop_fonts").is_dir() else cfg.get("fonts_dir")
    rec["ffmpeg"], rec["fontsdir"] = exe, fontsdir
    rec["libass_used"], rec["libass_glyph_failures"] = (
        libass_fonts(exe, r, fontsdir, cfg["env"], float(p["duration"])) if exe else ([], ["no ffmpeg"]))
    rec["visible"] = rec["box_diff"] > 10
    return rec


def judge(rec: dict, ref: dict | None) -> None:
    if not rec["ok"]:
        rec["pass"], rec["why"] = False, "render failed"
        return
    used = rec["libass_used"]
    if rec["config"] == "a":
        same = ref is None or (rec["ass_md5"] == ref["ass_md5"] and rec["frame_md5"] == ref["frame_md5"])
        rec["pass"] = rec["visible"] and same
        rec["why"] = "reference" if ref is None else ("identical to reference" if same else "output changed")
        return
    font_ok = (rec["ass_family"] == WANT and any(u.startswith(WANT + " -> ") and "BlackHanSans" in u for u in used)
               and not rec["libass_glyph_failures"])
    if rec["config"] == "c":
        font_ok = font_ok and (rec["font_info"] or {}).get("font") == WANT
    rec["pass"] = bool(rec["visible"] and font_ok)
    rec["why"] = ", ".join(x for x, bad in (("captions blank", not rec["visible"]),
                                            (f"ASS names {rec['ass_family']!r}", rec["ass_family"] != WANT),
                                            (f"libass opened {used}", not font_ok)) if bad) or "ok"


async def main(a) -> None:
    work = Path(a.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    a.script_text = Path(a.script).read_text(encoding="utf-8") if a.script else DEFAULT_SCRIPT
    if not a.audio:
        a.audio = work / "synth_narration.wav"
        synth_audio(a.audio, a.script_text)
    cfgs = configs(work, Path(a.fonts).resolve())
    ref = None
    if a.reference:
        ref = next((r for r in json.loads(Path(a.reference).read_text())["results"] if r["config"] == "a"), None)
    results = []
    for name in a.configs:
        rec = await run_config(name, cfgs[name], a, work)
        judge(rec, ref)
        results.append(rec)
        print(f"[{a.label}] {name}  {'PASS' if rec['pass'] else 'FAIL'}  {rec['what']}\n"
              f"      ass={rec.get('ass_family')!r} visible={rec.get('box_diff')} libass={rec.get('libass_used')} "
              f"glyph_failures={rec.get('libass_glyph_failures')} plan={rec.get('plan_seconds')}s "
              f"render={rec.get('render_seconds')}s\n      {rec.get('why')} {rec.get('error', '')}", flush=True)
    n = sum(r["pass"] for r in results)
    print(f"[{a.label}] {n}/{len(results)} configurations pass")
    report = {"label": a.label, "server_python": a.server_python, "offline": a.offline, "argv": sys.argv,
              "passed": n, "total": len(results), "results": results}
    (work / f"report-{a.label}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--fonts", required=True, help="a font cache filled by `telop-mcp fonts ko` (or all)")
    ap.add_argument("--work", required=True)
    ap.add_argument("--server-python", default=sys.executable, help="python whose telop_mcp is under test")
    ap.add_argument("--label", default="tree")
    ap.add_argument("--reference", help="report.json whose configuration a is the no-change reference")
    ap.add_argument("--configs", default="abcde")
    ap.add_argument("--offline", action="store_true", help="run the server under bwrap --unshare-net")
    ap.add_argument("--transcript")
    ap.add_argument("--script")
    ap.add_argument("--audio")
    asyncio.run(main(ap.parse_args()))
