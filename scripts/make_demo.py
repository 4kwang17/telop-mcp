"""Build the README demo by driving telop-mcp exactly as an MCP client would (stdio, official SDK client).

    uv run python scripts/make_demo.py --audio kr.wav --script kr.txt --name kr --work /tmp/telop-demo
    uv run python scripts/make_demo.py --audio jp.wav --script jp.txt --name jp --preset jp-variety ...

Every tool call and its arguments are logged to <work>/<name>/calls.json.
"""

import argparse
import asyncio
import json
import os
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
    env = {k: v for k, v in os.environ.items() if k in ("TELOP_GPU_LOCK", "HF_HUB_OFFLINE", "PATH", "HOME")}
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


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", required=True)
    ap.add_argument("--script", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--lang", default="auto")
    ap.add_argument("--preset")
    ap.add_argument("--bgm")
    ap.add_argument("--work", default="demo-work")
    ap.add_argument("--frames", type=float, nargs="*")
    asyncio.run(main(ap.parse_args()))
