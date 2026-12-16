"""Are the captions on screen at any canvas size, and does caption_video keep a clip's shape?

    uv run python scripts/bench_canvas.py static             # anchors + estimated line boxes, 9 canvases
    uv run python scripts/bench_canvas.py pixels --work DIR  # rendered ink on plain:#202020, 4 canvases
    uv run python scripts/bench_canvas.py layout             # resolved landscape/portrait geometry per preset
    uv run python scripts/bench_canvas.py clips --work DIR --narration kr_narration.wav [--flow two-call]
        [--only LABEL ...] [--repeat 2] [--device cpu] [--cli-check LABEL ...]

static / pixels read only make_plan, build_ass, render and the ASS text, so they also run against older
telop-mcp versions (PYTHONPATH=<old>/src). Every mode prints a table; --json PATH also writes the numbers.

static: for the KR and JP README hero scripts (script-only plans), the fraction of \\pos/\\move anchors inside
    PlayRes and the fraction of estimated line boxes inside [0.05W, 0.95W] x [0, H] (checked at both ends of a
    \\move). Line width is estimated from character classes and the resting \\fscx of each word, not measured.
pixels: renders preview.mp4 on plain:#202020 and grabs 3 emphasised-word times per canvas:
    (a) mean |diff| vs the bare background inside the predicted caption box > 10 (0-255),
    (b) no pixel with diff > 10 in the outer 2 % of the frame (clipping),
    (c) measured ink bbox width / estimated widest line width (ink includes the edges).
clips: lavfi testsrc2 clips + a narration, captioned by ONE caption_video call each over the MCP stdio client
    (or, with --flow two-call, plan_telop + render_telop as before caption_video existed). Checks displayed
    size, r_frame_rate, frame count, duration, audio, A/V offset (audio cross-correlation, source vs output),
    unchanged pixels away from the captions, and caption ink at one emphasised word. --repeat 2 checks that the
    second call reuses the transcript; --cli-check also runs python -m telop_mcp.cli_caption on that clip and
    compares telop.ass md5 with the MCP call. ASR results (and so telop.ass) can differ between cuda and cpu.
See docs/features/any-canvas-clip.md for the measured numbers.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
from fractions import Fraction
from pathlib import Path

import numpy as np

KR = "어제 편의점에서 복권을 한 장 샀거든요.\n근데 알고 보니 일등 당첨! 무려 이십억 원!\n대박! 진짜 미쳤다!\n사실 꿈이었어요. 완전 망했다.\n"
JP = "このラーメン、一杯いくらだと思います？\n実は、なんと三千円！\nマジでヤバい！\nでも、味は普通でした。\n"
SCRIPTS = {"KR": KR, "JP": JP}
KR_SRT = ("1\n00:00:00,300 --> 00:00:02,000\n어제 복권을 샀거든요.\n\n2\n00:00:02,100 --> 00:00:04,200\n근데 알고 보니 "
          "무려 이십억 원!\n\n3\n00:00:06,500 --> 00:00:08,000\n사실 꿈이었어요. 망했다.\n")
JP_SRT = ("1\n00:00:00,300 --> 00:00:02,500\nこのラーメン、一杯いくらだと思います？\n\n2\n00:00:05,000 --> 00:00:06,500\n"
          "実は、なんと三千円！\n")
CANVASES = [(1080, 1920), (720, 1280), (1920, 1080), (1280, 720), (1080, 1080),
            (240, 426), (4096, 2304), (240, 4096), (4096, 240)]
PIXEL_CANVASES = [(720, 1280), (1920, 1080), (1280, 720), (1080, 1080)]
BG = 0x20

# ----------------------------------------------------------------------------- ASS parsing


def _em(text: str) -> float:
    from telop_mcp.plan import em_width

    return em_width(text)


def parse_ass(ass_text: str) -> dict:
    """PlayRes, Telop font size and per-event anchors + estimated line boxes (text only, no edges)."""
    W = int(re.search(r"^PlayResX: (\d+)", ass_text, re.M).group(1))
    H = int(re.search(r"^PlayResY: (\d+)", ass_text, re.M).group(1))
    fs = float(re.search(r"^Style: Telop,[^,]*,([\d.]+),", ass_text, re.M).group(1))
    events = []
    for line in ass_text.splitlines():
        if not line.startswith("Dialogue:"):
            continue
        parts = line.split(",", 9)
        name, text = parts[4], parts[9]
        head = re.match(r"\{([^}]*)\}", text).group(1)
        an = int(re.search(r"\\an(\d)", head).group(1))
        m = re.search(r"\\move\(([-\d.]+),([-\d.]+),([-\d.]+),([-\d.]+)", head)
        if m:
            pts = [(float(m.group(1)), float(m.group(2))), (float(m.group(3)), float(m.group(4)))]
        else:
            m = re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", head)
            pts = [(float(m.group(1)), float(m.group(2)))]
        body = text[len(head) + 2:]
        lines = []
        for ln in body.split("\\N"):
            w, h = 0.0, 0.0
            for tags, tok in re.findall(r"\{([^}]*)\}([^{]*)", ln):
                sx = [float(v) for v in re.findall(r"\\fscx([\d.]+)", tags)] or [100.0]
                sy = [float(v) for v in re.findall(r"\\fscy([\d.]+)", tags)] or [100.0]
                w += _em(tok) * fs * sx[-1] / 100  # resting size = last value of the \t chain
                h = max(h, fs * 1.18 * sy[-1] / 100)
            lines.append((w, h))
        events.append({"card": name, "layer": int(parts[0].split(": ")[1]), "an": an, "points": pts,
                       "lines": lines})
    return {"W": W, "H": H, "font_size": fs, "events": events}


def line_boxes(ev: dict, point: tuple[float, float]) -> list[tuple[float, float, float, float]]:
    x, y = point
    hs = [h for _, h in ev["lines"]]
    total = sum(hs)
    out = []
    for i, (w, h) in enumerate(ev["lines"]):
        if ev["an"] in (1, 2, 3):
            top = y - sum(hs[i:])
        elif ev["an"] in (7, 8, 9):
            top = y + sum(hs[:i])
        else:
            top = y - total / 2 + sum(hs[:i])
        out.append((x - w / 2, top, x + w / 2, top + h))
    return out


def static_scores(ass_text: str) -> dict:
    a = parse_ass(ass_text)
    W, H = a["W"], a["H"]
    anchors_in = boxes_in = boxes = 0
    for ev in a["events"]:
        if all(0 <= px <= W and 0 <= py <= H for px, py in ev["points"]):
            anchors_in += 1
        for pt in ev["points"]:
            for x0, y0, x1, y1 in line_boxes(ev, pt):
                boxes += 1
                boxes_in += (x0 >= 0.05 * W - 0.5 and x1 <= 0.95 * W + 0.5 and y0 >= 0 and y1 <= H)
    return {"anchors_in": anchors_in, "anchors": len(a["events"]), "boxes_in": boxes_in, "boxes": boxes}


def cmd_static(args) -> dict:
    from telop_mcp.ass import build_ass
    from telop_mcp.plan import make_plan

    res = {}
    print(f"{'canvas':>11}  " + "  ".join(f"{k + ' anchors':>12} {k + ' boxes':>10}" for k in SCRIPTS))
    for W, H in CANVASES:
        row = {}
        for lang, text in SCRIPTS.items():
            plan = make_plan(script=text, width=W, height=H)
            row[lang] = static_scores(build_ass(plan)[0])
        res[f"{W}x{H}"] = row
        print(f"{W:>5}x{H:<5}  " + "  ".join(
            f"{r['anchors_in']:>5}/{r['anchors']:<6} {r['boxes_in']:>4}/{r['boxes']:<5}" for r in row.values()))
    full = all(r["anchors_in"] == r["anchors"] and r["boxes_in"] == r["boxes"] for row in res.values()
               for r in row.values())
    print(f"all on screen: {full}")
    return res

# ----------------------------------------------------------------------------- pixels


def grab(video: Path, t: float) -> np.ndarray:
    """One RGB frame as displayed (ffmpeg autorotates a display-matrix rotation, so use the displayed size)."""
    w, h, _ = displayed(json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=codec_type,width,height:stream_side_data=rotation", "-of", "json", str(video)],
        capture_output=True, text=True, check=True).stdout))
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3)


def emphasis_times(plan: dict, n: int = 3) -> list[tuple[float, str]]:
    """n emphasised words spread over the clip: (time after the word's animation settles, card id)."""
    cands = []
    for c in plan["cards"]:
        if c.get("kind", "speech") != "speech":
            continue
        tok = next((t for ln in c["lines"] for t in ln if t.get("emphasis")), None)
        if tok:
            cands.append((min(float(tok["start"]) + 0.4, float(c["end"]) - 0.1), c["id"]))
    if len(cands) <= n:
        return cands
    if n == 1:  # the strongest-looking one: the middle of the clip
        return [cands[len(cands) // 2]]
    idx = sorted({round(i * (len(cands) - 1) / (n - 1)) for i in range(n)})
    return [cands[i] for i in idx]


def ink_checks(frame: np.ndarray, ass_text: str, card: str, bg: np.ndarray | int = BG) -> dict:
    H, W, _ = frame.shape
    diff = np.abs(frame.astype(np.int16) - (bg if isinstance(bg, int) else bg.astype(np.int16))).max(axis=2)
    a = parse_ass(ass_text)
    evs = [e for e in a["events"] if e["card"] == card]
    ev = evs[-1]  # the fill layer carries no offset
    boxes = line_boxes(ev, ev["points"][-1])
    x0 = max(0, int(min(b[0] for b in boxes))); x1 = min(W, int(max(b[2] for b in boxes)) + 1)
    y0 = max(0, int(min(b[1] for b in boxes))); y1 = min(H, int(max(b[3] for b in boxes)) + 1)
    inside = float(diff[y0:y1, x0:x1].mean()) if x1 > x0 and y1 > y0 else 0.0
    bx, by = int(np.ceil(0.02 * W)), int(np.ceil(0.02 * H))
    border = np.zeros_like(diff, bool)
    border[:by], border[-by:], border[:, :bx], border[:, -bx:] = True, True, True, True
    hits = int(((diff > 10) & border).sum())
    ys, xs = np.nonzero(diff > 10)
    ink_w = int(xs.max() - xs.min() + 1) if len(xs) else 0
    est_w = max(w for w, _ in ev["lines"])
    return {"box": [x0, y0, x1, y1], "mean_diff_in_box": round(inside, 1), "a": inside > 10,
            "border_hits": hits, "b": hits == 0, "ink_w": ink_w, "est_w": round(est_w, 1),
            "ink_over_est": round(ink_w / est_w, 3) if est_w else None,
            "ink_bbox": [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())] if len(xs) else None}


def cmd_pixels(args) -> dict:
    from telop_mcp.plan import make_plan
    from telop_mcp.render import render

    work = Path(args.work).resolve()
    res = {}
    langs = ["KR", "JP"] if args.lang == "both" else [args.lang]
    presets = {"KR": ["auto"], "JP": ["auto"]}
    if args.presets == "all":
        presets = {"KR": ["kr-variety", "kr-reaction"], "JP": ["jp-variety", "jp-anime-impact"]}
    canv = [tuple(int(v) for v in c.split("x")) for c in args.canvases] if args.canvases else PIXEL_CANVASES
    print(f"{'canvas':>10} {'preset':>15} {'t':>6}  {'mean diff in box':>16}  {'(a)':>3}  {'border px':>9}  "
          f"{'(b)':>3}  {'ink/est w':>9}")
    for lang in langs:
        for pr in presets[lang]:
            for W, H in canv:
                plan = make_plan(script=SCRIPTS[lang], width=W, height=H, preset=pr)
                out = work / f"{lang}-{plan['preset']}-{W}x{H}"
                t0 = time.perf_counter()
                render(plan, str(out), background_spec="plain:#202020", preview=True)
                secs = time.perf_counter() - t0
                ass_text = (out / "telop.ass").read_text(encoding="utf-8")
                rows = []
                for t, card in emphasis_times(plan):
                    r = ink_checks(grab(out / "preview.mp4", t), ass_text, card)
                    r.update(t=round(t, 2), card=card)
                    rows.append(r)
                    print(f"{W:>4}x{H:<5} {plan['preset']:>15} {t:6.2f}  {r['mean_diff_in_box']:>16}  "
                          f"{'ok' if r['a'] else 'NO':>3}  {r['border_hits']:>9}  {'ok' if r['b'] else 'NO':>3}  "
                          f"{r['ink_over_est'] if r['ink_over_est'] is not None else '-':>9}")
                res[f"{lang}/{plan['preset']}/{W}x{H}"] = {"render_s": round(secs, 2), "checks": rows}
                if not args.keep:
                    shutil.rmtree(out, ignore_errors=True)
    allr = [r for v in res.values() for r in v["checks"]]
    print(f"(a) {sum(r['a'] for r in allr)}/{len(allr)}  (b) {sum(r['b'] for r in allr)}/{len(allr)}  "
          f"max ink/est width {max((r['ink_over_est'] or 0) for r in allr)}")
    return res

# ----------------------------------------------------------------------------- layout table


def cmd_layout(args) -> dict:
    from telop_mcp import layout, styles
    from telop_mcp.ass import build_ass
    from telop_mcp.plan import make_plan

    res = {}
    canv = [(1080, 1920), (1080, 1080), (1920, 1080), (1280, 720), (4096, 2304), (4096, 240)]
    print(f"{'canvas':>10} {'preset':>15} {'mode':>9} {'x':>5} {'y':>5} {'font':>7} {'font/H':>7} {'line em':>7} "
          f"{'speech top/H':>12} {'speech bottom/H':>15} {'silence x/W,y/H':>15}")
    for W, H in canv:
        for name in styles.PRESETS:
            p = styles.get_preset(name)
            lay = layout.resolve(p, W, H)
            ko = p["language"] == "ko"
            tops, bottoms, sil = [], [], []
            # speech boxes from the hero script, the silence card from a subtitle file with a 2 s pause
            for text, kw in (((KR if ko else JP), {"script": KR if ko else JP}),
                             (None, {"transcript": KR_SRT if ko else JP_SRT})):
                plan = make_plan(width=W, height=H, preset=name, **kw)
                a = parse_ass(build_ass(plan)[0])
                kinds = {c["id"]: c.get("kind", "speech") for c in plan["cards"]}
                for ev in a["events"]:
                    if ev["layer"] != len(p["layers"]) - 1:
                        continue
                    for pt in ev["points"]:
                        bx = line_boxes(ev, pt)
                        if kinds[ev["card"]] == "speech":
                            if text is not None:
                                tops.append(min(b[1] for b in bx) / H)
                                bottoms.append(max(b[3] for b in bx) / H)
                        else:
                            sil.append((pt[0] / W, pt[1] / H))
            row = {"mode": lay["mode"], "x": lay["x"], "y": lay["y"], "anchor": lay["anchor"],
                   "font_size": lay["font_size"], "font_over_H": round(lay["font_size"] / H, 4),
                   "line_em": round(lay["line_em"], 2), "speech_top_over_H": round(min(tops), 3),
                   "speech_bottom_over_H": round(max(bottoms), 3),
                   "silence_centre": [round(sum(v[0] for v in sil) / len(sil), 3),
                                      round(sum(v[1] for v in sil) / len(sil), 3)] if sil else None}
            res[f"{W}x{H}/{name}"] = row
            print(f"{W:>4}x{H:<5} {name:>15} {row['mode']:>9} {row['x']:>5} {row['y']:>5} {row['font_size']:>7} "
                  f"{row['font_over_H']:>7} {row['line_em']:>7} {row['speech_top_over_H']:>12} "
                  f"{row['speech_bottom_over_H']:>15} {str(row['silence_centre']):>15}")
    return res

# ----------------------------------------------------------------------------- clips


CLIP_SHAPES = [
    ("9x16@30", 1080, 1920, "30", None),
    ("16x9@24", 1920, 1080, "24", None),
    ("9x16@60", 720, 1280, "60", None),
    ("16x9@30000/1001", 1920, 1080, "30000/1001", None),
    ("16x9 tagged rot90", 1920, 1080, "30", 90),
]


def ffprobe(path: Path) -> dict:
    return json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-count_packets", "-show_entries",
         "format=duration:stream=codec_type,width,height,r_frame_rate,nb_read_packets,start_time"
         ":stream_side_data=rotation", "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout)


def make_clip(path: Path, w: int, h: int, rate: str, rotation: int | None, narration: str | None,
              seconds: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    v = ["-f", "lavfi", "-i", f"testsrc2=s={w}x{h}:r={rate}:d={seconds:.3f}"]
    a = ["-i", narration] if narration else []
    tmp = path.with_suffix(".tmp.mp4") if rotation else path
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", *v, *a, "-map", "0:v"] + (["-map", "1:a"] if a else []) + [
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-threads", "4",
        "-c:a", "aac", "-b:a", "128k", "-t", f"{seconds:.3f}", str(tmp)]
    subprocess.run(cmd, check=True)
    if rotation:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-display_rotation", str(rotation), "-i", str(tmp),
                        "-c", "copy", str(path)], check=True)
        tmp.unlink()


def pcm(path: Path, sr: int = 16000) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr),
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def av_offset_ms(src: Path, out: Path, sr: int = 16000, max_lag_s: float = 0.5) -> float:
    """Lag of the output audio against the source audio (positive = output late), by cross-correlation."""
    a, b = pcm(src, sr), pcm(out, sr)
    n = min(len(a), len(b))
    a, b = a[:n] - a[:n].mean(), b[:n] - b[:n].mean()
    m = 1 << int(np.ceil(np.log2(2 * n)))
    xc = np.fft.irfft(np.fft.rfft(b, m) * np.conj(np.fft.rfft(a, m)), m)
    L = int(max_lag_s * sr)
    lags = np.concatenate([np.arange(0, L + 1), np.arange(-L, 0)])
    vals = np.concatenate([xc[:L + 1], xc[-L:]])
    return float(lags[int(np.argmax(vals))] / sr * 1000)


def displayed(info: dict) -> tuple[int, int, int]:
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(round(float(sd["rotation"]))) % 360
    w, h = v["width"], v["height"]
    return (h, w, rot) if rot % 180 == 90 else (w, h, rot)


def check_clip(src: Path, out: Path, plan: dict | None, top_band: bool = True) -> dict:
    si, oi = ffprobe(src), ffprobe(out)
    sv = next(s for s in si["streams"] if s["codec_type"] == "video")
    ov = next(s for s in oi["streams"] if s["codec_type"] == "video")
    sw, sh, srot = displayed(si)
    ow, oh, orot = displayed(oi)
    num, den = (int(v) for v in sv["r_frame_rate"].split("/"))
    frame = den / num
    r = {"src": f"{sw}x{sh}@{sv['r_frame_rate']} rot{srot}", "out": f"{ow}x{oh}@{ov['r_frame_rate']} rot{orot}",
         "size_ok": (sw, sh) == (ow, oh), "rate_ok": sv["r_frame_rate"] == ov["r_frame_rate"],
         "frames": [int(sv["nb_read_packets"]), int(ov["nb_read_packets"])],
         "dur": [round(float(si["format"]["duration"]), 3), round(float(oi["format"]["duration"]), 3)],
         "audio": any(s["codec_type"] == "audio" for s in oi["streams"])}
    r["dur_ok"] = abs(r["dur"][0] - r["dur"][1]) <= frame + 1e-6
    r["frames_ok"] = abs(r["frames"][0] - r["frames"][1]) <= 1
    if r["audio"] and any(s["codec_type"] == "audio" for s in si["streams"]):
        r["av_offset_ms"] = av_offset_ms(src, out)
        r["av_ok"] = abs(r["av_offset_ms"]) <= frame * 1000
    # the same source frame must come out (no crop / loop): compare a band that never holds captions
    t = min(5.0, r["dur"][0] / 2)
    a, b = grab(src, t), grab(out, t)
    if a.shape == b.shape:
        band = slice(0, max(2, int(0.12 * a.shape[0])))
        r["band_mean_abs_diff"] = round(float(np.abs(a[band].astype(np.int16) - b[band].astype(np.int16)).mean()), 2)
    else:
        r["band_mean_abs_diff"] = None
    if plan is not None:
        hits = emphasis_times(plan, 1)
        if hits:
            t, card = hits[0]
            fa, fb = grab(src, t), grab(out, t)
            if fa.shape == fb.shape:
                d = np.abs(fa.astype(np.int16) - fb.astype(np.int16)).max(axis=2)
                r["caption_px_at_emphasis"] = int((d > 40).sum())
                r["caption_t"] = round(t, 2)
    return r


def cli_identity(src: Path, out: Path, mcp_ass: Path) -> dict:
    """`python -m telop_mcp.cli_caption <clip> --out DIR` on the same clip: exit code, wall time, telop.ass md5 vs the
    MCP call's; plus the one-line error for a missing input."""
    import hashlib

    md5 = lambda p: hashlib.md5(Path(p).read_bytes()).hexdigest()  # noqa: E731
    t0 = time.perf_counter()
    r = subprocess.run([sys.executable, "-m", "telop_mcp.cli_caption", str(src), "--out", str(out)],
                       capture_output=True, text=True)
    row = {"exit": r.returncode, "wall_s": round(time.perf_counter() - t0, 1)}
    if r.returncode == 0:
        row.update(ass_md5=md5(out / "telop.ass"), mcp_ass_md5=md5(mcp_ass))
        row["ass_identical"] = row["ass_md5"] == row["mcp_ass_md5"]
    else:
        row["stderr"] = r.stderr.strip()[-400:]
    m = subprocess.run([sys.executable, "-m", "telop_mcp.cli_caption", str(out / "no-such-clip.mp4")],
                       capture_output=True, text=True)
    row["missing_input"] = {"exit": m.returncode, "stderr_lines": m.stderr.strip().splitlines()}
    print("cli:", json.dumps(row, ensure_ascii=False))
    return row


async def _clips(args) -> dict:
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    work = Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    nar = str(Path(args.narration).resolve()) if args.narration else None
    seconds = float(args.seconds)
    if nar:
        seconds = max(seconds, float(subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", nar],
            capture_output=True, text=True, check=True).stdout) + 0.3)
    res = {}
    env = {k: v for k, v in os.environ.items()}
    params = StdioServerParameters(command=sys.executable, args=["-m", "telop_mcp.server"], env=env)
    shapes = [s for s in CLIP_SHAPES if not args.only or s[0] in args.only]
    async with stdio_client(params) as (rd, wr):
        async with ClientSession(rd, wr) as s:
            await s.initialize()
            for label, w, h, rate, rot in shapes:
                src = work / "src" / (re.sub(r"[^0-9a-z]+", "_", label.lower()) + ".mp4")
                if not src.exists():
                    make_clip(src, w, h, rate, rot, nar, seconds)
                t0 = time.perf_counter()
                plan = None
                if args.flow == "two-call":  # f90e6d2: plan at the probed size, int fps, absolute background
                    p = await s.call_tool("plan_telop", {"audio_path": str(src), "width": w, "height": h,
                                                         "fps": round(float(Fraction(rate))), "output_dir": str(work / label)},
                                          read_timeout_seconds=1800)
                    if p.is_error:
                        res[label] = {"error": p.content[0].text}
                        print(label, "ERROR", p.content[0].text[:200])
                        continue
                    pl = p.structured_content
                    r2 = await s.call_tool("render_telop", {"plan": pl["plan"], "background": str(src),
                                                            "audio_path": str(src),
                                                            "output_dir": str(work / label / "render")},
                                           read_timeout_seconds=1800)
                    calls, out, plan = 2, work / label / "render" / "preview.mp4", pl["plan"]
                    if r2.is_error:
                        res[label] = {"error": r2.content[0].text}
                        continue
                else:
                    calls_s = []
                    for _ in range(args.repeat):  # a repeat call must reuse the cached transcript
                        t0 = time.perf_counter()
                        r = await s.call_tool("caption_video", {"video_path": str(src), "device": args.device,
                                                                "output_dir": str(work / label)},
                                              read_timeout_seconds=3600)
                        if r.is_error:
                            break
                        body = json.loads(r.content[0].text)
                        calls_s.append({"wall_s": round(time.perf_counter() - t0, 1), "seconds": body["seconds"],
                                        "transcript_reused": body.get("transcript_reused")})
                    if r.is_error:
                        res[label] = {"error": r.content[0].text}
                        print(label, "ERROR", r.content[0].text[:300])
                        continue
                    calls, out = 1, Path(body["files"]["video"])
                    plan = json.loads(Path(body["plan_path"]).read_text(encoding="utf-8"))
                    n_img = sum(c.type == "image" for c in r.content)
                secs = time.perf_counter() - t0
                row = check_clip(src, out, plan)
                row.update(calls=calls, seconds=round(secs, 1))
                if args.flow != "two-call":
                    row.update(result_text_chars=len(r.content[0].text), images=n_img,
                               transcript_reused=body.get("transcript_reused"), calls_detail=calls_s,
                               rtf_first_call=round(calls_s[0]["wall_s"] / r_dur, 3) if (r_dur := row["dur"][0]) else None)
                if label in (args.cli_check or []) and args.flow != "two-call":
                    row["cli"] = cli_identity(src, work / (label + " cli"), Path(body["files"]["ass"]))
                res[label] = row
                print(f"{label:>18}: {row['src']} -> {row['out']}  size {row['size_ok']} rate {row['rate_ok']} "
                      f"frames {row['frames']} dur {row['dur']} audio {row['audio']} "
                      f"av {row.get('av_offset_ms')} ms band diff {row['band_mean_abs_diff']} "
                      f"caption px {row.get('caption_px_at_emphasis')} ({row['seconds']} s)")
            if args.flow != "two-call" and not args.only:
                silent = work / "src" / "silent.mp4"
                if not silent.exists():
                    make_clip(silent, 640, 360, "30", None, None, 2.0)
                r = await s.call_tool("caption_video", {"video_path": str(silent)})
                res["no-audio"] = {"is_error": r.is_error, "text": r.content[0].text}
                print("no audio, no text:", r.is_error, r.content[0].text)
    return res


def cmd_clips(args) -> dict:
    return asyncio.run(_clips(args))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["static", "pixels", "layout", "clips"])
    ap.add_argument("--work", default="renders/bench_canvas")
    ap.add_argument("--json")
    ap.add_argument("--lang", choices=["KR", "JP", "both"], default="both")
    ap.add_argument("--presets", choices=["auto", "all"], default="auto")
    ap.add_argument("--canvases", nargs="*", help="pixels: WxH list (default: 4 canvases)")
    ap.add_argument("--keep", action="store_true", help="pixels: keep the renders")
    ap.add_argument("--narration", help="clips: speech to put under the test pattern")
    ap.add_argument("--seconds", default="4", help="clips: minimum clip length")
    ap.add_argument("--flow", choices=["caption_video", "two-call"], default="caption_video")
    ap.add_argument("--only", nargs="*", help="clips: only these shape labels")
    ap.add_argument("--repeat", type=int, default=1, help="clips: call caption_video this many times per clip")
    ap.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto", help="clips: ASR device")
    ap.add_argument("--cli-check", nargs="*", help="clips: also run python -m telop_mcp.cli_caption on these labels "
                    "and compare telop.ass md5 with the MCP call")
    args = ap.parse_args()
    res = {"static": cmd_static, "pixels": cmd_pixels, "layout": cmd_layout, "clips": cmd_clips}[args.mode](args)
    if args.json:
        Path(args.json).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
