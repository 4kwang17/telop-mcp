"""check ffmpeg/libass, fonts and transcription, then render a 3 s self-test

    telop-mcp doctor [--out DIR]

Prints what telop will use on this machine (ffmpeg and where it came from, libass, ffprobe, fontconfig, the
font each preset resolves to, faster-whisper on CUDA or CPU), renders a 3 s Korean self-test clip, checks that
caption pixels are visible in it, asks libass which font files it really opened for a Korean and a Japanese
caption, and prints the clip's path. Exit status 0 when captions render, 1 otherwise (the last line says how
to fix it).
"""

from __future__ import annotations

import argparse
import platform
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

SELFTEST = {"ko": ("근데 대박! 이십억 원!", "kr-variety"), "ja": ("実は、マジでヤバい！", "jp-variety")}


def libass_fonts(ass_name: str, cwd: Path, fontsdir: str | None, seconds: float) -> tuple[list[str], list[str]]:
    """Render the subtitles onto a tiny blank clip and return (font files libass opened, fallback failures)."""
    from . import toolchain

    vf = f"subtitles=filename={ass_name}" + (f":fontsdir={fontsdir}" if fontsdir else "")
    p = toolchain.run([toolchain.ffmpeg_exe(), "-nostdin", "-hide_banner", "-v", "info", "-f", "lavfi", "-i",
                       f"color=c=0x202020:s=270x480:r=10:d={seconds:.2f}", "-vf", vf, "-f", "null", "-"], cwd=cwd)
    used = re.findall(r"fontselect: \((.+?), \d+, \d+\) -> (.+?), \d+, ", p.stderr)
    failed = re.findall(r"fontselect: failed to find any fallback with glyph (0x[0-9A-Fa-f]+) for font: \((.+?),",
                        p.stderr)
    return ([f"{fam} -> {path}" for fam, path in dict.fromkeys(used)],
            [f"{fam}: glyph {g}" for g, fam in dict.fromkeys(failed)])


def caption_visible(video: Path, t: float) -> float:
    """Share of luma pixels at time t that differ from the frame's median by more than 40 (caption ink)."""
    import numpy as np

    from . import toolchain

    probe = toolchain.probe(video)
    v = next(s for s in probe["streams"] if s["codec_type"] == "video")
    raw = toolchain.run_bytes([toolchain.ffmpeg_exe(False), "-nostdin", "-v", "error", "-ss", f"{t:.3f}", "-i",
                               str(video), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"])
    y = np.frombuffer(raw, np.uint8)[: v["width"] * v["height"]].astype(np.int16)
    return float((np.abs(y - np.median(y)) > 40).mean())


def main(argv: list[str]) -> int:
    from . import __version__, ass, fonts, styles, toolchain
    from . import plan as planmod
    from . import render as rendermod

    ap = argparse.ArgumentParser(prog="telop-mcp doctor", description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="folder for the self-test render (default: a new temp folder)")
    a = ap.parse_args(argv)
    t_start = time.time()
    problems: list[str] = []
    print(f"telop-mcp {__version__} doctor: {platform.system()} {platform.machine()}, "
          f"Python {platform.python_version()}")

    # ---- ffmpeg
    ok_ffmpeg = False
    try:
        exe = toolchain.ffmpeg_exe()
        print(f"  ffmpeg      {exe} (from {toolchain.ffmpeg_origin()}), {toolchain.ffmpeg_version(exe)}, libass: yes")
        ok_ffmpeg = True
    except toolchain.ToolchainError as e:
        try:
            any_exe = toolchain.ffmpeg_exe(libass=False)
            print(f"  ffmpeg      {any_exe}, {toolchain.ffmpeg_version(any_exe)}, libass: NO")
        except toolchain.ToolchainError:
            print("  ffmpeg      not found")
        problems.append(str(e))
    fp = toolchain.ffprobe_exe()
    print(f"  ffprobe     {fp or 'not found (fine: telop reads media info from the ffmpeg header)'}")

    # ---- fonts
    fc_list = shutil.which("fc-list")
    fams = fonts.system_families()
    if fams:
        print(f"  fc-list     {fc_list} ({len(fams)} families)")
    else:
        files = {face.path for _, face in fonts.os_index().values()}
        dirs = [str(d) for d in fonts.os_font_dirs() if d.is_dir()]
        print(f"  fc-list     {'lists no families' if fc_list else 'not found'} (fine: telop reads the OS font "
              f"folders instead: {len(files)} font files in {', '.join(dirs) or 'none of them'})")
    cache = fonts.cache_dir()
    cached = sorted({face.family for _, face in fonts.index_dir(cache).values()})
    print(f"  font cache  {cache}: {', '.join(cached) if cached else 'empty'}")
    lacking = set()
    for name in styles.PRESETS:
        p = styles.get_preset(name)
        fc = fonts.resolve(p["fonts"])
        where = f"{fc.source}" + (f" {fc.face.path}" if fc.face else "") if fc.installed else "NOT FOUND"
        print(f"    {name:<16} {fc.family:<28} {where}")
        if fc.family.casefold() != p["fonts"][0].casefold():
            lacking.add(p["language"])
        if not fc.installed:
            problems.append(f"no font found for {name}. Fix: telop-mcp fonts {p['language']}")
    if lacking:
        langs = sorted(lacking)
        print(f"  note        display fonts missing for {'/'.join(langs)}: "
              f"`telop-mcp fonts {langs[0] if len(langs) == 1 else 'all'}` downloads them (free, OFL)")

    # ---- transcription (optional)
    from . import transcribe as tr

    if tr.available():
        print(f"  transcribe  faster-whisper installed, device: {'CUDA' if tr._cuda_ok() else 'CPU'}")
    else:
        print("  transcribe  faster-whisper not installed (optional: the [transcribe] extra)")

    # ---- self-test render
    if ok_ffmpeg:
        out = Path(a.out).expanduser().resolve() if a.out else Path(tempfile.mkdtemp(prefix="telop-doctor-"))
        out.mkdir(parents=True, exist_ok=True)
        try:
            t0 = time.time()
            text, preset = SELFTEST["ko"]
            plan = planmod.make_plan(script=text, language="ko", preset=preset)
            res = rendermod.render(plan, str(out), background_spec="plain:#202020", preview=True)
            mp4 = Path(res["files"]["preview_mp4"])
            first = min(float(t["start"]) for c in plan["cards"] for line in c["lines"] for t in line
                        if t.get("emphasis"))
            ink = caption_visible(mp4, min(first + 0.4, plan["duration"] - 0.1))
            print(f"  self-test   {plan['duration']:.1f} s render in {time.time() - t0:.1f} s, caption ink "
                  f"{ink * 100:.1f}% of the frame -> {mp4}")
            if ink < 0.002:
                problems.append("the self-test captions are blank (no font reached libass). Fix: telop-mcp fonts all")
            for lang, (txt, pre) in SELFTEST.items():
                p = planmod.make_plan(script=txt, language=lang, preset=pre)
                pre_p = styles.get_preset(pre)
                fc = fonts.resolve(pre_p["fonts"], text=fonts.plan_text(p))
                name = f"libass_{lang}.ass"
                (out / name).write_text(ass.build_ass(p, font=fc.family)[0], encoding="utf-8")
                used, failed = libass_fonts(name, out, fonts.stage([fc], out), p["duration"])
                print(f"  libass {lang}   " + ("; ".join(used) if used else "opened no font"))
                for f in failed:
                    print(f"              missing glyphs, no fallback: {f}")
                if failed or not used:
                    problems.append(f"libass found no usable font for {lang} captions. Fix: telop-mcp fonts {lang}")
            for w in res.get("warnings") or []:
                print(f"  warning     {w}")
        except Exception as e:  # report, don't crash: the doctor exists for broken setups
            problems.append(f"self-test render failed: {type(e).__name__}: {str(e).splitlines()[0][:300]}")
    print(f"  ({time.time() - t_start:.1f} s)")
    if problems:
        print(f"FAIL: {problems[0]}")
        for p in problems[1:]:
            print(f"      also: {p}")
        return 1
    print("OK: captions render on this machine.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
