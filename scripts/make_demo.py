"""Build the README demo by driving telop-mcp exactly as an MCP client would (stdio, official SDK client).

    # narration + script -> transcribe_audio, plan_telop, render_telop (comparison) -> docs/demo_kr_comparison.*
    uv run python scripts/make_demo.py --audio kr.wav --script kr.txt --name kr --bgm bgm.wav --work demo-work --media docs
    uv run python scripts/make_demo.py --audio jp.wav --script jp.txt --name jp --preset jp-variety ...
    # your own clip -> one caption_video call -> docs/demo_<name>.*
    uv run python scripts/make_demo.py --video clip.mp4 --name clip16x9 --work demo-work --media docs

Every tool call and its arguments are logged to <work>/<name>/calls.json. --media writes the README files with
ffmpeg: an MP4 with sound and a looping GIF (palettegen/paletteuse). Fonts come from the server's font cache
(`telop-mcp fonts all`); set TELOP_FONT_CACHE to use another cache.
"""

import argparse
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


def payload(res):
    if res.is_error:
        raise SystemExit(f"tool error: {res.content}")
    return res.structured_content if res.structured_content is not None else json.loads(res.content[0].text)


async def main(a) -> None:
    work = Path(a.work).resolve() / a.name
    work.mkdir(parents=True, exist_ok=True)
    calls = []
    env = {k: v for k, v in os.environ.items()
           if k in ("TELOP_GPU_LOCK", "TELOP_FONT_CACHE", "TELOP_FFMPEG", "HF_HUB_OFFLINE", "PATH", "HOME")}
    params = StdioServerParameters(command=sys.executable, args=["-m", "telop_mcp.server"], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()

            async def call(name, args):
                calls.append({"tool": name, "arguments": {k: v for k, v in args.items() if k != "plan"}})
                raw = await s.call_tool(name, args, read_timeout_seconds=1800)
                if name == "preview_frames":
                    print(f"-- {name}: {raw.content[0].text}, {sum(c.type == 'image' for c in raw.content)} images")
                    return raw
                r = payload(raw)
                print(f"-- {name}: {json.dumps(r, ensure_ascii=False)[:300]}")
                return r

            if a.video:
                args = {"video_path": a.video, "output_dir": str(work / "render")}
                if a.script:
                    args["script"] = Path(a.script).read_text(encoding="utf-8")
                if a.preset:
                    args["preset"] = a.preset
                calls.append({"tool": "caption_video", "arguments": args})
                raw = await s.call_tool("caption_video", args, read_timeout_seconds=1800)
                if raw.is_error:
                    raise SystemExit(f"tool error: {raw.content}")
                res = json.loads(raw.content[0].text)
                print(f"-- caption_video: {sum(c.type == 'image' for c in raw.content)} images, "
                      f"seconds {res['seconds']}")
                (work / "summary.txt").write_text(res["summary"] + "\n", encoding="utf-8")
                (work / "calls.json").write_text(json.dumps(calls, ensure_ascii=False, indent=1), encoding="utf-8")
                print(res["summary"])
                if a.media:
                    media(Path(res["files"]["video"]), Path(a.media), f"demo_{a.name}", 640, 12)
                return
            tr = await call("transcribe_audio", {"audio_path": a.audio, "language": a.lang,
                                                 "output_path": str(work / "whisper.json")})
            plan_args = {"transcript": tr["transcript_path"], "script": Path(a.script).read_text(encoding="utf-8"),
                         "audio_path": a.audio, "output_dir": str(work)}
            if a.preset:
                plan_args["preset"] = a.preset
            plan = await call("plan_telop", plan_args)
            (work / "summary.txt").write_text(plan["summary"] + "\n", encoding="utf-8")
            render_args = {"plan": plan["plan"], "output_dir": str(work / "render"), "audio_path": a.audio,
                           "comparison": True}
            if a.bgm:
                render_args["bgm_path"] = a.bgm
            out = await call("render_telop", render_args)
            if a.frames:
                await call("preview_frames", {"output_dir": out["output_dir"], "times": a.frames, "width": 540})
    (work / "calls.json").write_text(json.dumps(calls, ensure_ascii=False, indent=1), encoding="utf-8")
    print(plan["summary"])
    if a.media:
        media(Path(out["files"]["comparison_mp4"]), Path(a.media), f"demo_{a.name}_comparison", 720, 15)


def media(src: Path, dst_dir: Path, stem: str, gif_width: int, gif_fps: int) -> None:
    """README copies of a rendered video: <stem>.mp4 (H.264 + AAC, faststart) and a looping <stem>.gif."""
    dst_dir.mkdir(parents=True, exist_ok=True)
    ff = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-threads", "2"]
    subprocess.run(ff + ["-i", str(src), "-c:v", "libx264", "-preset", "slow", "-crf", "26", "-pix_fmt", "yuv420p",
                         "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(dst_dir / f"{stem}.mp4")],
                   check=True)
    graph = (f"fps={gif_fps},scale={gif_width}:-2:flags=lanczos,split[a][b];"
             "[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:"
             "diff_mode=rectangle")
    subprocess.run(ff + ["-i", str(src), "-filter_complex", graph, "-loop", "0", str(dst_dir / f"{stem}.gif")],
                   check=True)
    for f in (f"{stem}.mp4", f"{stem}.gif"):
        print(f"-- {dst_dir / f}: {(dst_dir / f).stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", help="narration (comparison mode)")
    ap.add_argument("--video", help="a clip to caption with one caption_video call (video mode)")
    ap.add_argument("--script")
    ap.add_argument("--name", required=True)
    ap.add_argument("--lang", default="auto")
    ap.add_argument("--preset")
    ap.add_argument("--bgm")
    ap.add_argument("--work", default="demo-work")
    ap.add_argument("--frames", type=float, nargs="*")
    ap.add_argument("--media", help="write the README MP4 + GIF into this folder (e.g. docs)")
    ns = ap.parse_args()
    if not ns.video and not (ns.audio and ns.script):
        ap.error("pass --video, or --audio with --script")
    asyncio.run(main(ns))
