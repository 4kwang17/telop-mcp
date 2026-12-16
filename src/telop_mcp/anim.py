"""Per-word animation keyframes, shared by the ASS writer and the Remotion export.

Times are milliseconds relative to the card start; ``w`` is the moment the word is spoken. Properties:
sx / sy (scale, 1 = 100 %), alpha (0 visible .. 1 hidden), rot (z rotation, deg), rotx (x rotation, deg),
fill (#RRGGBB). Each property is a list of [time_ms, value] pairs; before the first key the first value holds,
between keys values are linearly interpolated, after the last key the last value holds.
"""

from __future__ import annotations

SCALE_ANIMS = ("slam", "pop", "bounce", "stretch")


def keyframes(style: dict, w: int, reveal: str = "card") -> dict[str, list]:
    s = float(style.get("scale", 1.0))
    anims = list(style.get("anim") or [])
    fill = style.get("fill", "#FFFFFF")
    kf: dict[str, list] = {"sx": [[0, s]], "sy": [[0, s]], "alpha": [[0, 0.0]]}
    hidden_until = None
    if reveal == "word":
        hidden_until = w - 60
        kf["sx"] = [[w - 60, s * 0.6], [w + 30, s * 1.1], [w + 110, s]]
        kf["sy"] = [[w - 60, s * 0.6], [w + 30, s * 1.1], [w + 110, s]]
    scale_anim = next((a for a in anims if a in SCALE_ANIMS), None)
    if scale_anim == "bounce":
        seq = [[w - 40, s], [w + 60, s * 1.28], [w + 150, s * 0.93], [w + 230, s * 1.04], [w + 300, s]]
        kf["sx"], kf["sy"] = seq, [list(p) for p in seq]
        if reveal == "word":
            hidden_until = w - 40
    elif scale_anim == "slam":
        seq = [[w - 70, s * 2.1], [w + 40, s * 0.9], [w + 110, s * 1.05], [w + 170, s]]
        kf["sx"], kf["sy"] = seq, [list(p) for p in seq]
        hidden_until = w - 70
    elif scale_anim == "pop":
        seq = [[w - 50, s * 0.4], [w + 60, s * 1.18], [w + 140, s]]
        kf["sx"], kf["sy"] = seq, [list(p) for p in seq]
        hidden_until = w - 50
    elif scale_anim == "stretch":
        kf["sx"] = [[w, s], [w + 350, s * 1.45]]
        kf["sy"] = [[w, s], [w + 350, s * 0.9]]
    if hidden_until is not None and hidden_until > 0:
        kf["alpha"] = [[0, 1.0], [hidden_until, 1.0], [hidden_until + 30, 0.0]]
        # while hidden, keep the resting size so the invisible word does not push the other lines around
        for k in ("sx", "sy"):
            if kf[k][0][0] >= hidden_until - 1 and kf[k][0][1] != s:
                kf[k] = [[hidden_until - 1, s]] + kf[k]
    if "flash" in anims:
        kf["fill"] = [[0, fill], [w, "#FFFFFF"], [w + 80, "#FFFFFF"], [w + 260, fill]]
    if "wiggle" in anims:
        kf["rot"] = [[w + 40, 0], [w + 90, 7], [w + 140, -6], [w + 190, 5], [w + 240, -3], [w + 300, 0]]
    elif "tilt" in anims:
        kf["rot"] = [[w - 40, 0], [w + 80, -9]]
    if "flip" in anims:
        kf["rotx"] = [[w - 60, 85], [w + 80, -18], [w + 150, 8], [w + 210, 0]]
    for k in ("sx", "sy"):
        kf[k] = [[int(t), round(v, 4)] for t, v in kf[k]]
    return kf


def value_at(keys: list, t: float):
    """Interpolate a keyframe list at time t (numbers only; colours step)."""
    if t <= keys[0][0]:
        return keys[0][1]
    for (t0, v0), (t1, v1) in zip(keys, keys[1:]):
        if t <= t1:
            if isinstance(v0, str):
                return v0 if t < t1 else v1
            f = (t - t0) / max(1, t1 - t0)
            return v0 + (v1 - v0) * f
    return keys[-1][1]
