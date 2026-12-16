"""End-to-end: start the server over stdio with the MCP SDK client, list tools, plan, render, check with ffprobe."""

import asyncio
import json
import subprocess
import sys
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

SRT = """1
00:00:00,300 --> 00:00:02,000
어제 복권을 샀거든요.

2
00:00:02,100 --> 00:00:04,200
근데 알고 보니 무려 이십억 원!

3
00:00:06,000 --> 00:00:07,500
사실 꿈이었어요. 망했다.
"""


def _payload(result):
    if getattr(result, "structured_content", None):
        return result.structured_content
    return json.loads(result.content[0].text)


async def _run(tmp: Path) -> None:
    params = StdioServerParameters(command=sys.executable, args=["-m", "telop_mcp.server"])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            names = {t.name for t in (await session.list_tools()).tools}
            assert {"plan_telop", "render_telop", "preview_frames", "list_styles", "transcribe_audio"} <= names
            plan = _payload(await session.call_tool("plan_telop", {"transcript": SRT, "output_dir": str(tmp)}))
            assert plan["stats"]["language"] == "ko" and plan["stats"]["sfx_cues"] >= 2
            res = await session.call_tool("render_telop", {"plan": plan["plan"], "output_dir": str(tmp / "out")},
                                          read_timeout_seconds=600)
            assert not res.is_error, res.content
            out = _payload(res)
            frames = await session.call_tool("preview_frames", {"output_dir": out["output_dir"], "times": [3.0]})
            assert any(c.type == "image" for c in frames.content)
    mp4 = tmp / "out" / "preview.mp4"
    probe = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height", "-of", "json",
         str(mp4)], capture_output=True, text=True, check=True).stdout)
    kinds = {s["codec_type"] for s in probe["streams"]}
    assert kinds == {"video", "audio"}
    assert float(probe["format"]["duration"]) > 7.0
    assert "\\t(" in (tmp / "out" / "telop.ass").read_text(encoding="utf-8")  # animated, not flat captions


def test_stdio_server_plans_and_renders(tmp_path):
    asyncio.run(_run(tmp_path))
