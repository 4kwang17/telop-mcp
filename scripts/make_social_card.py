"""docs/social-preview.png (1280x640): the project's own telop look, not a template.

The same three layers the presets draw (soft shadow, white outer rim, dark inner edge + fill) in the kr-variety /
jp-variety colours, rendered by libass over the repo's speedlines background. Needs ffmpeg with libass and the OFL
display fonts from `telop-mcp fonts all` (Black Han Sans, Dela Gothic One) plus Noto Sans CJK.

    uv run python scripts/make_social_card.py docs/social-preview.png
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from telop_mcp import background, fonts

def col(h):
    h = h.lstrip('#'); return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}&"

def layers(text, font, size, fill, inner, outer, x, y, rot=0, sb=1.0):
    b = size / 96.0 * sb
    def head(px, py):
        return f"{{\\an5\\pos({px},{py:.0f})\\frz{rot}\\fn{font}\\fs{size}"
    return [
        f"Dialogue: 0,0:00:00.00,0:00:05.00,T,,0,0,0,,{head(x, y + 9 * b)}\\bord{17*b:.1f}\\blur{6*b:.1f}\\shad0"
        f"\\1c&H000000&\\3c&H000000&\\1a&H73&\\3a&H73&}}{text}",
        f"Dialogue: 1,0:00:00.00,0:00:05.00,T,,0,0,0,,{head(x, y)}\\bord{16*b:.1f}\\blur0.8\\shad0\\1c{col(outer)}\\3c{col(outer)}}}{text}",
        f"Dialogue: 2,0:00:00.00,0:00:05.00,T,,0,0,0,,{head(x, y)}\\bord{8*b:.1f}\\blur0.6\\shad0\\1c{col(fill)}\\3c{col(inner)}}}{text}",
    ]

ev = []
ev += layers("근데 알고 보니", "Black Han Sans", 74, "#FF3355", "#141414", "#FFFFFF", 330, 124, rot=4)
ev += layers("実は、なんと", "Dela Gothic One", 62, "#FFFFFF", "#1E5BFF", "#FFFFFF", 965, 116, rot=-4)
ev += layers("telop-mcp", "Black Han Sans", 188, "#FFE45C", "#141414", "#FFFFFF", 640, 312, sb=0.8)
ev += layers("띠용~", "Black Han Sans", 58, "#FF5FB0", "#141414", "#FFFFFF", 1165, 214, rot=-12)
ev += layers("ドドン!", "Dela Gothic One", 44, "#FF2A2A", "#141414", "#FFFFFF", 122, 446, rot=-8)
ev += layers("Korean & Japanese variety captions + SFX, directed by your MCP client", "Noto Sans CJK KR Black", 34,
             "#FFFFFF", "#141414", "#141414", 640, 500, sb=0.35)
ev += layers("한국어 예능 자막 · 日本語バラエティテロップ · local, free, MIT", "Noto Sans CJK KR Black", 28,
             "#FFE45C", "#141414", "#141414", 640, 556, sb=0.35)
ass = """[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 640
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: T,Black Han Sans,96,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(ev) + "\n"


def main(out: str) -> None:
    cache = fonts.cache_dir()
    with tempfile.TemporaryDirectory(dir=Path(out).resolve().parent) as tmp:
        t = Path(tmp)
        fdir = t / "fonts"
        fdir.mkdir()
        for f in cache.rglob("*.ttf"):  # libass reads fontsdir flat
            os.symlink(f, fdir / f.name)
        background.make("auto", 1280, 640, t / "bg.png")
        (t / "card.ass").write_text(ass, encoding="utf-8")
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-loop", "1", "-i", "bg.png", "-vf",
                        "subtitles=card.ass:fontsdir=fonts", "-frames:v", "1", str(Path(out).resolve())],
                       cwd=t, check=True)
    print(out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "docs/social-preview.png")
