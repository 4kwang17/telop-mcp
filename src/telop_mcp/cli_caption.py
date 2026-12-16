"""burn telop + SFX into your own clip (the caption_video tool, from a terminal)

    telop-mcp caption clip.mp4 [--script kr.txt] [--transcript subs.srt] [--preset kr-variety] [--out DIR]
    (equivalently: python -m telop_mcp.cli_caption ...)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PRESETS = ["auto", "kr-variety", "kr-reaction", "jp-variety", "jp-anime-impact"]


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="telop-mcp caption", description=(
        "Burn Korean/Japanese variety telop + SFX into your own clip. Output: <clip dir>/<name>.telop/ "
        "(<name>.telop.mp4, telop.ass, sfx.wav, capcut/, plan.json)."))
    ap.add_argument("video", help="the clip (any aspect ratio / frame rate; rotation metadata honoured)")
    ap.add_argument("--script", metavar="FILE", help="text file with the spoken text ('-' = stdin)")
    ap.add_argument("--transcript", metavar="FILE", help="timed transcript (whisper JSON, SRT, WebVTT)")
    ap.add_argument("--language", choices=["auto", "ko", "ja"], default="auto")
    ap.add_argument("--preset", choices=PRESETS, default="auto")
    ap.add_argument("--out", metavar="DIR", help="output folder (default: <clip dir>/<name>.telop/)")
    ap.add_argument("--model", default="medium", help="faster-whisper model (default: medium)")
    ap.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    ap.add_argument("--json", action="store_true", help="print the full result as JSON")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if not Path(args.video).expanduser().is_file():
            raise ValueError(f"video not found: {args.video}")
        script = None
        if args.script == "-":
            script = sys.stdin.read()
        elif args.script:
            sp = Path(args.script).expanduser()
            if not sp.is_file():
                raise ValueError(f"script file not found: {args.script}")
            script = sp.read_text(encoding="utf-8-sig")
        if args.transcript and not Path(args.transcript).expanduser().is_file():
            raise ValueError(f"transcript file not found: {args.transcript}")
        from .video import caption_clip

        res = caption_clip(args.video, script=script, transcript=args.transcript, language=args.language,
                           preset=args.preset, output_dir=args.out, model=args.model, device=args.device)
    except KeyboardInterrupt:
        return 130
    except Exception as e:  # one line for the terminal; the MCP tool gives the same message to the model
        msg = " ".join(str(e).split())
        print(f"telop-mcp caption: {msg}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        st = res["stats"]
        print(res["summary"])
        print(f"\n{st['canvas']} @ {st['fps']} fps, {st['duration']:.2f} s, {st['cards']} cards, "
              f"{st['emphasised_words']} emphasised words, {st['sfx_cues']} SFX ({res['seconds']['total']} s)")
        for w in res.get("warnings", []):
            print(f"warning: {w}", file=sys.stderr)
        print(res["files"]["video"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
