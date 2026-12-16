"""Canvas layout: preset geometry, authored on a 1080x1920 reference canvas, resolved for any canvas.

Presets (styles.py) give positions, font sizes, edge widths, blur, shadow offsets and the silence-card position in
pixels of a 1080x1920 (9:16) reference. ``style_overrides`` use the same reference units. :func:`resolve` maps
them onto the real canvas:

* portrait and square (W <= H): every size scales with ``s = W / 1080``; x keeps its fraction of the width and y
  its fraction of the height. The line limit stays at ``0.86 * 1080 / font_size`` em, so a 9:16 canvas of any
  size breaks lines exactly like 1080x1920. 1080x1920 is the identity: every value equals the preset's.
* landscape (W > H): lower third. ``s = H / 1250``, which puts the four presets' type at 0.066-0.082 H (a design
  target of 0.06-0.09 H, not a broadcast standard). Bottom-anchored captions stand on 0.9 H, top-anchored ones
  hang from 0.1 H, the silence card is centred, and lines may use 0.70 W. An explicit x/y in style_overrides is
  mapped like the portrait case (fraction of the reference frame) instead.

The resolved {x, y, anchor, font_size, scale} is stored in ``plan['layout']``; the ASS writer and the Remotion
export read it from there, so editing it moves the captions.
"""

from __future__ import annotations

REF_W, REF_H = 1080, 1920
LAND_REF_H = 1250  # landscape: type size relative to the frame height
PORTRAIT_LINE = 0.86  # share of the width a line may use (plan-time line breaking)
LANDSCAPE_LINE = 0.70
LANDSCAPE_Y = {"bottom": 0.90, "top": 0.10, "middle": 0.50}


def _num(v: float) -> int | float:
    """Pixel values as written to the plan/ASS: ints stay ints (1080x1920 prints exactly as before)."""
    v = round(float(v), 2)
    return int(v) if v == int(v) else v


def sc(v, s: float):
    """A reference-pixel size on this canvas; the reference canvas returns the preset value untouched."""
    return v if s == 1 else round(float(v) * s, 2)


def resolve(preset: dict, width: int, height: int, overrides: dict | None = None) -> dict:
    """Canvas geometry for a (possibly overridden) preset.

    Returns x, y, anchor, font_size, scale (the plan['layout'] contract) plus mode, line_frac, line_em (line
    limit in em of the base font size, used at plan time) and silence {x, y}.
    """
    over = overrides or {}
    W, H = int(width), int(height)
    if W <= 0 or H <= 0:
        raise ValueError(f"canvas must be positive, got {W}x{H}")
    fs_ref = float(preset["font_size"])
    anchor = preset.get("anchor", "bottom")
    sil = preset.get("silence") or {}
    sil_over = over.get("silence") if isinstance(over.get("silence"), dict) else {}
    x = round(preset.get("x", REF_W / 2) * W / REF_W)
    if W <= H:
        mode = "portrait"
        s = 1 if W == REF_W else W / REF_W
        y = round(preset.get("y", REF_H * 0.78) * H / REF_H)
        line_frac = PORTRAIT_LINE
        line_em = (REF_W * PORTRAIT_LINE) / fs_ref
        silence = {"x": round(sil.get("x", REF_W / 2) * W / REF_W), "y": round(sil.get("y", REF_H / 2) * H / REF_H)}
    else:
        mode = "landscape"
        s = H / LAND_REF_H
        y = round(over["y"] * H / REF_H) if "y" in over else round(LANDSCAPE_Y.get(anchor, 0.9) * H)
        line_frac = LANDSCAPE_LINE
        line_em = LANDSCAPE_LINE * LAND_REF_H * (W / H) / fs_ref
        silence = {"x": round(sil_over["x"] * W / REF_W) if "x" in sil_over else W // 2,
                   "y": round(sil_over["y"] * H / REF_H) if "y" in sil_over else H // 2}
    return {"x": x, "y": y, "anchor": anchor, "font_size": _num(fs_ref * s), "scale": s if s == 1 else round(s, 6),
            "mode": mode, "line_frac": line_frac, "line_em": line_em, "silence": silence}


def plan_layout(lay: dict) -> dict:
    """The part of :func:`resolve` stored in plan['layout']."""
    return {k: lay[k] for k in ("x", "y", "anchor", "font_size", "scale")}


def apply(preset: dict, lay: dict) -> dict:
    """A copy of the preset with canvas-pixel x / y / font_size / silence position (for plan building)."""
    p = dict(preset)
    p.update(x=lay["x"], y=lay["y"], font_size=lay["font_size"])
    if isinstance(preset.get("silence"), dict):
        p["silence"] = {**preset["silence"], **lay["silence"]}
    return p


def for_plan(plan: dict, preset: dict) -> dict:
    """plan['layout'] if the plan has one (possibly edited), else resolved from its canvas (plans written before
    layouts existed)."""
    lay = plan.get("layout")
    c = plan.get("canvas") or {}
    base = plan_layout(resolve(preset, int(c.get("width", REF_W)), int(c.get("height", REF_H)),
                               plan.get("style_overrides")))
    if not isinstance(lay, dict):
        return base
    return {**base, **{k: v for k, v in lay.items() if k in base and v is not None}}
