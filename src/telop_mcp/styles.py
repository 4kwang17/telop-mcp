"""Telop style presets.

A preset fixes the font stack, size, anchor, the layer stack (glow / outer edge / inner edge + fill) and a style
per emphasis category. Colours are #RRGGBB, alphas 0 (opaque) .. 1 (invisible). Animations are names understood by
:mod:`telop_mcp.anim`: bounce, slam, pop, flash, wiggle, tilt, stretch, flip.

Fonts are never bundled. Each preset lists free (OFL) display fonts first and falls back to Noto Sans CJK, which
most Linux desktops have; the first installed family wins (see :func:`resolve_font`).
"""

from __future__ import annotations

import copy
import functools
import subprocess

ANIMS = ["bounce", "slam", "pop", "flash", "wiggle", "tilt", "stretch", "flip"]

# after the Noto entries: the CJK fonts macOS (Apple SD Gothic Neo, Hiragino) and Windows (Malgun Gothic, Yu Gothic,
# Meiryo) ship, so a machine without Noto still gets a Korean/Japanese face (fonts.py also scans the OS font folders)
_KR_FONTS = ["Black Han Sans", "Jalnan Gothic", "Do Hyeon", "Noto Sans CJK KR Black", "Noto Sans KR Black",
             "NanumSquare ExtraBold", "Noto Sans CJK KR", "Noto Sans KR", "Apple SD Gothic Neo", "Malgun Gothic",
             "sans-serif"]
_JP_FONTS = ["Dela Gothic One", "M PLUS Rounded 1c ExtraBold", "Rounded Mplus 1c ExtraBold", "Noto Sans CJK JP Black",
             "Noto Sans JP Black", "Noto Sans CJK JP", "Noto Sans JP", "Hiragino Sans", "Hiragino Kaku Gothic ProN",
             "Yu Gothic", "Meiryo", "sans-serif"]


def _cat(fill=None, inner=None, outer=None, scale=1.0, anim=(), glow=None):
    d = {"scale": scale, "anim": list(anim)}
    if fill:
        d["fill"] = fill
    if inner:
        d["outline"] = inner
    if outer:
        d["outline2"] = outer
    if glow:
        d["glow"] = glow
    return d


PRESETS: dict[str, dict] = {
    "kr-variety": {
        "description": "Korean variety show: heavy yellow type, black edge with a white rim; emphasised words turn "
                       "red/pink, grow and bounce when spoken.",
        "language": "ko",
        "fonts": ["Black Han Sans", "Do Hyeon"] + _KR_FONTS,
        "font_size": 96,
        "anchor": "bottom", "x": 540, "y": 1500,
        "reveal": "card", "enter": "pop",
        "base": {"fill": "#FFE45C", "outline": "#141414", "outline2": "#FFFFFF", "scale": 1.0, "anim": []},
        "layers": [
            {"name": "shadow", "bord": 17, "blur": 6, "color": "#000000", "alpha": 0.45, "offset": [0, 9]},
            {"name": "outer", "bord": 16, "blur": 0.8, "key": "outline2"},
            {"name": "inner", "bord": 8, "blur": 0.6, "key": "outline", "fill": True},
        ],
        "categories": {
            "twist": _cat("#FF3355", "#FFFFFF", "#141414", 1.22, ["bounce"]),
            "exclaim": _cat("#FF5FB0", "#FFFFFF", "#141414", 1.35, ["bounce", "wiggle"]),
            "number": _cat("#FF2A2A", "#FFFFFF", "#141414", 1.4, ["slam", "flash"]),
            "failure": _cat("#7FB2FF", "#FFFFFF", "#0B1A3A", 1.25, ["flip"]),
            "success": _cat("#2EE6A6", "#FFFFFF", "#003D2B", 1.25, ["pop", "flash"]),
            "laugh": _cat("#B6F36B", "#2F5D00", "#FFFFFF", 0.95, ["wiggle"]),
            "elongation": _cat("#FF9F1C", "#FFFFFF", "#141414", 1.15, ["stretch"]),
            "question": _cat("#8BE9FF", "#141414", "#FFFFFF", 1.1, ["tilt"]),
            "shout": _cat(None, None, None, 1.12, ["bounce"]),
        },
        "silence": {"text": "(정적)", "fill": "#D9D9D9", "outline": "#3A3A3A", "outline2": "#FFFFFF", "scale": 0.72,
                    "x": 540, "y": 980},
        "sfx": {"twist": "scratch", "exclaim": "boing", "number": "ding", "failure": "crash", "success": "sparkle",
                "laugh": "pop", "elongation": "whoosh", "question": "pop", "shout": None, "silence": "crickets"},
    },
    "kr-reaction": {
        "description": "Korean reaction-cam captions at the top of the frame: white type with a dark halo, words "
                       "appear one by one; reactions slam in neon colours.",
        "language": "ko",
        "fonts": ["Do Hyeon", "Black Han Sans"] + _KR_FONTS,
        "font_size": 82,
        "anchor": "top", "x": 540, "y": 300,
        "reveal": "word", "enter": "none",
        "base": {"fill": "#FFFFFF", "outline": "#000000", "scale": 1.0, "anim": []},
        "layers": [
            {"name": "halo", "bord": 14, "blur": 9, "color": "#000000", "alpha": 0.35, "offset": [0, 0]},
            {"name": "inner", "bord": 7, "blur": 0.6, "key": "outline", "fill": True},
        ],
        "categories": {
            "twist": _cat("#00F0FF", "#000000", None, 1.25, ["bounce"]),
            "exclaim": _cat("#FFE600", "#000000", None, 1.45, ["slam", "wiggle"]),
            "number": _cat("#FFE600", "#000000", None, 1.5, ["slam", "flash"]),
            "failure": _cat("#8FB0FF", "#000000", None, 1.25, ["flip"]),
            "success": _cat("#3DFF8C", "#000000", None, 1.3, ["pop", "flash"]),
            "laugh": _cat("#B6F36B", "#000000", None, 1.0, ["wiggle"]),
            "elongation": _cat("#FF9F1C", "#000000", None, 1.15, ["stretch"]),
            "question": _cat("#FF7BD5", "#000000", None, 1.1, ["tilt"]),
            "shout": _cat(None, None, None, 1.15, ["bounce"]),
        },
        "silence": {"text": "(정적)", "fill": "#BFBFBF", "outline": "#000000", "scale": 0.72, "x": 540, "y": 980},
        "sfx": {"twist": "dundun", "exclaim": "boing", "number": "ding", "failure": "crash", "success": "sparkle",
                "laugh": "pop", "elongation": "whoosh", "question": "pop", "shout": None, "silence": "crickets"},
    },
    "jp-variety": {
        "description": "Japanese variety telop: white type with a coloured inner edge and a white outer edge "
                       "(二重縁取り); emphasised words change colour and scale.",
        "language": "ja",
        "fonts": ["Dela Gothic One", "M PLUS Rounded 1c ExtraBold"] + _JP_FONTS,
        "font_size": 90,
        "anchor": "bottom", "x": 540, "y": 1500,
        "reveal": "card", "enter": "pop",
        "base": {"fill": "#FFFFFF", "outline": "#FF6A00", "outline2": "#FFFFFF", "scale": 1.0, "anim": []},
        "layers": [
            {"name": "shadow", "bord": 17, "blur": 3, "color": "#3A1800", "alpha": 0.4, "offset": [0, 8]},
            {"name": "outer", "bord": 16, "blur": 0.8, "key": "outline2"},
            {"name": "inner", "bord": 8, "blur": 0.6, "key": "outline", "fill": True},
        ],
        "categories": {
            "twist": _cat("#FFFFFF", "#1E50FF", "#FFFFFF", 1.25, ["bounce"]),
            "exclaim": _cat("#FFF200", "#E60033", "#FFFFFF", 1.32, ["bounce", "wiggle"]),
            "number": _cat("#FFF200", "#D0021B", "#FFFFFF", 1.4, ["slam", "flash"]),
            "failure": _cat("#DDE7FF", "#3A4A8C", "#FFFFFF", 1.22, ["flip"]),
            "success": _cat("#FFF200", "#FF8C00", "#FFFFFF", 1.25, ["pop", "flash"]),
            "laugh": _cat("#FFFFFF", "#00B050", "#FFFFFF", 0.95, ["wiggle"]),
            "elongation": _cat("#FFFFFF", "#FF3EA5", "#FFFFFF", 1.15, ["stretch"]),
            "question": _cat("#FFFFFF", "#00A0E9", "#FFFFFF", 1.1, ["tilt"]),
            "shout": _cat(None, None, None, 1.12, ["bounce"]),
        },
        "silence": {"text": "シーン…", "fill": "#FFFFFF", "outline": "#6B6B6B", "outline2": "#FFFFFF", "scale": 0.8,
                    "x": 540, "y": 980},
        "sfx": {"twist": "zun", "exclaim": "boing", "number": "ding", "failure": "crash", "success": "sparkle",
                "laugh": "pop", "elongation": "whoosh", "question": "pop", "shout": None, "silence": "crickets"},
    },
    "jp-anime-impact": {
        "description": "Anime-style impact captions: big white type, red edge, black rim and a red glow; words slam "
                       "in one by one, emphasised words flash yellow and shake.",
        "language": "ja",
        "fonts": ["Dela Gothic One", "Mochiy Pop One"] + _JP_FONTS,
        "font_size": 102,
        "anchor": "bottom", "x": 540, "y": 1420,
        "reveal": "word", "enter": "none",
        "base": {"fill": "#FFFFFF", "outline": "#E8002A", "outline2": "#000000", "glow": "#FF2A55", "scale": 1.0,
                 "anim": []},
        "layers": [
            {"name": "glow", "bord": 26, "blur": 16, "key": "glow", "alpha": 0.45, "offset": [0, 0]},
            {"name": "outer", "bord": 18, "blur": 0.8, "key": "outline2"},
            {"name": "inner", "bord": 9, "blur": 0.6, "key": "outline", "fill": True},
        ],
        "categories": {
            "twist": _cat("#FFFFFF", "#2B00FF", "#000000", 1.3, ["slam"], glow="#4D6BFF"),
            "exclaim": _cat("#FFE600", "#E8002A", "#000000", 1.45, ["slam", "wiggle"]),
            "number": _cat("#FFE600", "#000000", "#E8002A", 1.55, ["slam", "flash", "wiggle"], glow="#FFB800"),
            "failure": _cat("#B8C4FF", "#1B1464", "#000000", 1.25, ["flip"], glow="#3040A0"),
            "success": _cat("#FFE600", "#FF7A00", "#000000", 1.3, ["pop", "flash"], glow="#FFD000"),
            "laugh": _cat("#FFFFFF", "#00A040", "#000000", 1.0, ["wiggle"], glow="#40FF90"),
            "elongation": _cat("#FFFFFF", "#FF3EA5", "#000000", 1.2, ["stretch"]),
            "question": _cat("#FFFFFF", "#00A0E9", "#000000", 1.1, ["tilt"]),
            "shout": _cat(None, None, None, 1.2, ["slam"]),
        },
        "silence": {"text": "シーン…", "fill": "#FFFFFF", "outline": "#555555", "outline2": "#000000", "scale": 0.75,
                    "x": 540, "y": 980},
        "sfx": {"twist": "zun", "exclaim": "dodon", "number": "ding", "failure": "crash", "success": "sparkle",
                "laugh": "pop", "elongation": "whoosh", "question": "pop", "shout": None, "silence": "crickets"},
    },
}

# strength 1..3 scales how far a category's size boost goes
STRENGTH_SCALE = {1: 0.6, 2: 1.0, 3: 1.25}


def get_preset(name: str, overrides: dict | None = None) -> dict:
    if name not in PRESETS:
        raise ValueError(f"unknown preset {name!r}; choose one of {sorted(PRESETS)}")
    p = copy.deepcopy(PRESETS[name])
    for k, v in (overrides or {}).items():
        if isinstance(v, dict) and isinstance(p.get(k), dict):
            for kk, vv in v.items():
                if isinstance(vv, dict) and isinstance(p[k].get(kk), dict):
                    p[k][kk].update(vv)
                else:
                    p[k][kk] = vv
        else:
            p[k] = v
    return p


def token_style(preset: dict, emphasis: dict | None) -> dict | None:
    """Concrete style for an emphasised unit (None = the preset's base style)."""
    if not emphasis:
        return None
    cat = preset["categories"].get(emphasis["category"])
    if cat is None:
        return None
    st = {k: v for k, v in cat.items()}
    boost = STRENGTH_SCALE.get(int(emphasis.get("strength", 2)), 1.0)
    st["scale"] = round(1 + (cat.get("scale", 1.0) - 1) * boost, 3)
    st["anim"] = list(cat.get("anim", []))
    return st


@functools.lru_cache(maxsize=1)
def installed_families() -> frozenset[str]:
    try:
        out = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True, timeout=20).stdout
    except Exception:
        return frozenset()
    fams = set()
    for line in out.splitlines():
        for f in line.split(","):
            fams.add(f.strip())
    return frozenset(fams)


def resolve_font(preset: dict, requested: str | None = None) -> tuple[str, bool]:
    """(family, exact) - the first installed family of the preset's stack (or the caller's choice)."""
    fams = installed_families()
    stack = ([requested] if requested else []) + preset["fonts"]
    for f in stack:
        if f in fams:
            return f, True
    return (requested or preset["fonts"][0]), False
