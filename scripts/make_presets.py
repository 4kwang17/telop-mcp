"""The README's four-presets still: the same moment of the demo narration in each preset, 2x2, cropped to the caption.

    # after the two make_demo.py runs (they leave demo-work/kr/whisper.json and demo-work/jp/whisper.json)
    uv run python scripts/make_presets.py --work demo-work --out docs/presets.jpg

Each preset is planned and rendered with the same functions the MCP tools call (make_plan, render), from the
demo's transcript, script and narration, with the default background. One still per preset, at the moment named
in CASES, is cropped to a 1080x600 window centred on its caption ink (pixels that differ from the background
image) and labelled with the preset name. Fonts come from the font cache (`telop-mcp fonts all`).
"""

import argparse
import subprocess
from pathlib import Path

import numpy as np

from telop_mcp import render
from telop_mcp.plan import make_plan

ROOT = Path(__file__).resolve().parents[1]
CASES = [("kr-variety", "kr", 8.40), ("kr-reaction", "kr", 8.40), ("jp-variety", "jp", 5.0),
         ("jp-anime-impact", "jp", 5.0)]
CROP_H = 600  # rows of the 1080x1920 frame kept around the caption
LABEL_ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: L,Noto Sans CJK KR,30,&H00FFFFFF,&H00FFFFFF,&H50000000,&H50000000,1,0,0,0,100,100,0,0,3,8,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:10.00,L,,0,0,0,,{{\\pos(18,14)}}{label}
"""


def gray(path: Path, t: float | None = None) -> np.ndarray:
    seek = ["-ss", f"{t:.3f}"] if t is not None else []
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *seek, "-i", str(path), "-frames:v", "1", "-f",
                          "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(1920, 1080).astype(np.int16)


def main(a) -> None:
    work = Path(a.work).resolve()
    out_dir = work / "presets"
    tiles = []
    for preset, lang, t in CASES:
        d = out_dir / preset
        audio = ROOT / f"docs/demo/{lang}_narration.flac"
        plan = make_plan(transcript=str(work / lang / "whisper.json"),
                         script=(ROOT / f"docs/demo/{lang}.txt").read_text(encoding="utf-8"),
                         audio_path=str(audio), preset=preset)
        render.render(plan, str(d), audio_path=str(audio), remotion=False)
        ink = np.abs(gray(d / "preview.mp4", t) - gray(d / "background.png")) > 60
        rows = np.flatnonzero(ink.mean(axis=1) > 0.002)
        centre = int(rows.mean()) if rows.size else 1920 // 2
        y0 = min(max(0, centre - CROP_H // 2), 1920 - CROP_H)
        (d / "label.ass").write_text(LABEL_ASS.format(w=720, h=400, label=preset), encoding="utf-8")
        tile = d / "tile.png"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", "preview.mp4",
                        "-frames:v", "1", "-vf", f"crop=1080:{CROP_H}:0:{y0},scale=720:400:flags=lanczos,"
                        "subtitles=label.ass", "tile.png"], check=True, cwd=d)
        print(f"-- {preset}: caption rows {rows.min() if rows.size else '-'}-{rows.max() if rows.size else '-'}, "
              f"crop y {y0}")
        tiles.append(tile)
    args = sum((["-i", str(p)] for p in tiles), [])
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *args, "-filter_complex",
                    "[0][1]hstack[top];[2][3]hstack[bot];[top][bot]vstack", "-q:v", "3", str(Path(a.out).resolve())],
                   check=True)
    print(f"-- {a.out}: {Path(a.out).stat().st_size / 1e3:.0f} kB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="demo-work", help="the make_demo.py work folder (kr/ and jp/ inside)")
    ap.add_argument("--out", default="docs/presets.jpg")
    main(ap.parse_args())
