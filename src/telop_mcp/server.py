"""telop-mcp: MCP server (stdio) for Korean/Japanese variety-show emphasis captions + SFX auto-direction.

One call for your own clip (caption_video), or a two-step flow so the calling model can direct:
plan_telop -> (edit the plan) -> render_telop. No LLM calls and no paid APIs happen inside the server. The network
is used only by fetch_fonts (on request) and by transcription (once, to download the Whisper model).
"""

from __future__ import annotations

import functools
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import BaseModel, Field

from . import __version__, plan as planmod, render as rendermod, rules, styles
from .sfx import load_library

INSTRUCTIONS = """telop turns a transcript into variety-show captions (telop) with per-word emphasis and timed SFX.
For the user's own video clip, call caption_video (one call: probe, local ASR, plan, burn-in at the clip's size),
read its `summary`, then call it again with `emphasis` / `sfx_cues` to direct (the transcript is cached).
For narration audio or a script, the flow is: (1) transcribe_audio if you only have audio and the [transcribe] extra is installed;
(2) plan_telop with the transcript (and the script, if you have it: it restores punctuation and fixes ASR errors);
(3) read the returned `summary`, then direct: pass `emphasis` hints (word, category, strength, colour, animation,
sfx) and `sfx_cues`, or edit the plan JSON directly; (4) render_telop with the plan and the narration audio;
(5) preview_frames to look at the result. Every rule has a deterministic default, so both paths work without hints;
the default rules are a small lexicon (see list_styles), so irony and context are your job.
If list_styles reports `fonts_hint`, fetch_fonts gets the free display fonts the presets ask for.
Categories: twist, exclaim, number, failure, success, laugh, elongation, question, shout."""

mcp = MCPServer("telop", instructions=INSTRUCTIONS, version=__version__)

Category = Literal["twist", "exclaim", "number", "failure", "success", "laugh", "elongation", "question", "shout",
                   "none"]
Anim = Literal["bounce", "slam", "pop", "flash", "wiggle", "tilt", "stretch", "flip"]


class EmphasisHint(BaseModel):
    """The caller's direction for one word or phrase."""

    text: str = Field(description="Word or phrase as it appears in the transcript/script (spaces and punctuation "
                                  "are ignored when matching; a phrase may span words, e.g. '알고 보니').")
    category: Category | None = Field(None, description="Emphasis category; 'none' removes emphasis from this text. "
                                                        "Omit to keep the rule's category (or 'exclaim').")
    strength: int = Field(2, ge=1, le=3, description="1 light, 2 normal, 3 strongest (bigger, louder SFX).")
    occurrence: int = Field(1, ge=0, description="Which match to change (1 = first); 0 = every occurrence.")
    fill: str | None = Field(None, description="Text colour #RRGGBB (overrides the preset).")
    outline: str | None = Field(None, description="Inner edge colour #RRGGBB.")
    outline2: str | None = Field(None, description="Outer edge colour #RRGGBB.")
    scale: float | None = Field(None, ge=0.5, le=2.5, description="Size multiplier, e.g. 1.4.")
    anim: list[Anim] | None = Field(None, description="Animations played when the word is spoken.")
    sfx: str | None = Field(None, description="SFX name for this word (see list_styles); 'none' for silence.")
    reason: str | None = Field(None, description="Why (kept in the plan for the editor).")


class CueHint(BaseModel):
    """An extra SFX cue."""

    sfx: str = Field(description="SFX name from list_styles (built-in or from sfx_dir).")
    time: float | None = Field(None, ge=0, description="Cue time in seconds (where the sound's anchor lands).")
    at_text: str | None = Field(None, description="Instead of time: place the cue on the first word containing this.")
    offset: float = Field(0.0, description="Seconds added to the resolved time (negative = earlier).")
    gain_db: float | None = Field(None, ge=-40, le=6, description="Level in dB (default: the sound's default).")
    reason: str | None = None


def _explain_errors(fn):
    """mcp 2.x shows the model only "Error executing tool X" for any exception that is not a ToolError. The errors
    raised here (missing file, bad plan, unknown preset, ffmpeg stderr, missing [transcribe] extra) are written for
    the calling model so it can fix its call, so hand their text through as ToolError."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ToolError:
            raise
        except (ValueError, RuntimeError, OSError, KeyError, TypeError, subprocess.SubprocessError) as e:
            raise ToolError(f"{type(e).__name__}: {e}") from e

    return wrapper


def _out_dir(output_dir: str | None) -> Path:
    if output_dir:
        p = Path(output_dir).expanduser().resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p
    return Path(tempfile.mkdtemp(prefix="telop-" + time.strftime("%Y%m%d-%H%M%S-")))


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True,
                                      openWorldHint=False))
@_explain_errors
def plan_telop(
    transcript: Annotated[str | None, Field(description=(
        "Timed transcript: a file path, or the content itself (single-line JSON is fine). Accepted: faster-whisper "
        "JSON (list of segments or {segments:[...]}) with word timestamps; whisperX JSON, diarized or not (word "
        "spacing is restored from the segment text; `speaker` labels are kept); ElevenLabs Scribe JSON as cached by "
        "video-use (`spacing` tokens dropped, `audio_event` tokens such as (laughter) become plan.audio_events, "
        "never caption text, and get no SFX; `speaker_id` kept); SRT; WebVTT (inline word timestamps honoured). "
        "Each speaker gets its own edge colour and a caption card never mixes speakers.")
    )] = None,
    script: Annotated[str | None, Field(description=(
        "The intended text. With a transcript: replaces the ASR text (restores ! and ?, fixes misheard words) "
        "while keeping ASR timing. With audio_path only: timed by silence detection. Alone: timed at a reading rate.")
    )] = None,
    audio_path: Annotated[str | None, Field(description=(
        "Narration audio. Used to trim word timings to actual speech and detect silences; transcribed "
        "automatically when no transcript/script is given (needs the [transcribe] extra).")
    )] = None,
    language: Annotated[Literal["auto", "ko", "ja"], Field(description="Text language; auto-detected.")] = "auto",
    preset: Annotated[Literal["auto", "kr-variety", "kr-reaction", "jp-variety", "jp-anime-impact"], Field(
        description="Style preset; auto = kr-variety for Korean, jp-variety for Japanese.")] = "auto",
    emphasis: Annotated[list[EmphasisHint] | None, Field(description=(
        "Your direction: words to emphasise / restyle / silence. Applied after the rules; caller hints are never "
        "dropped by the density limit."))] = None,
    sfx_cues: Annotated[list[CueHint] | None, Field(description="Extra SFX cues to add.")] = None,
    keywords: Annotated[dict[str, list[str]] | None, Field(description=(
        "Extra lexicon regexes per category, e.g. {'exclaim': ['^레게노'], 'failure': ['^나락']}. A leading ^ "
        "anchors at the start of a word."))] = None,
    disable_rules: Annotated[list[str] | None, Field(description="Categories the rules must not assign.")] = None,
    emphasis_density: Annotated[Literal["off", "low", "normal", "high"], Field(
        description="How many emphasised words per sentence the rules keep (off/1/2/4, more for long sentences).")
    ] = "normal",
    sfx_density: Annotated[Literal["off", "low", "normal", "high"], Field(
        description="How busy the SFX track is (rule cues only; your sfx_cues are always kept).")] = "normal",
    width: Annotated[int, Field(ge=240, le=4096, description="Canvas width (9:16 default).")] = 1080,
    height: Annotated[int, Field(ge=240, le=4096, description="Canvas height.")] = 1920,
    fps: Annotated[int, Field(ge=12, le=120)] = 30,
    max_chars_per_line: Annotated[float | None, Field(ge=3, le=40, description=(
        "Line width in full-width characters (Hangul/kanji = 1, Latin ~0.6). Default from canvas and font size."))
    ] = None,
    max_lines: Annotated[int, Field(ge=1, le=4, description="Lines per caption card.")] = 2,
    preroll_ms: Annotated[int, Field(ge=0, le=1000, description="Show each card this much before speech.")] = 80,
    silence_gap: Annotated[float, Field(ge=0.4, le=10, description=(
        "A pause at least this long (s) gets the silence treatment: crickets SFX, BGM duck, '(정적)'/'シーン…' card."))
    ] = 1.2,
    silence_caption: Annotated[bool, Field(description="Show the silence card during long pauses.")] = True,
    sfx_dir: Annotated[str | None, Field(description=(
        "Folder with your own sounds (wav/mp3/ogg/flac); file stem = SFX name, same names override built-ins."))
    ] = None,
    style_overrides: Annotated[dict[str, Any] | None, Field(description=(
        "Deep-merged into the preset, e.g. {'font_size': 110, 'y': 1400, 'categories': {'number': {'fill': "
        "'#00FFAA'}}, 'sfx': {'twist': 'dundun'}}."))] = None,
    output_dir: Annotated[str | None, Field(description="Where plan.json is written (default: a temp folder).")
    ] = None,
) -> dict[str, Any]:
    """Analyse a Korean or Japanese transcript and return an editable telop plan.

    The plan holds caption cards (start/end, lines of word tokens), the emphasis of each word (category,
    strength, reason), the concrete style per emphasised word (fill/outline colours, scale, animations), SFX cues
    with reasons, and BGM duck windows. Edit any of it and pass it to render_telop. `summary` is a compact text view
    ([word:category+strength] marks emphasis). Deterministic: the same input gives the same plan.
    """
    p = planmod.make_plan(
        transcript=transcript, script=script, audio_path=audio_path, language=language, preset=preset,
        width=width, height=height, fps=fps, max_chars_per_line=max_chars_per_line, max_lines=max_lines,
        preroll_ms=preroll_ms, emphasis_density=emphasis_density, sfx_density=sfx_density,
        emphasis=[h.model_dump(exclude_none=True) for h in emphasis or []],
        sfx_cues=[c.model_dump(exclude_none=True) for c in sfx_cues or []],
        keywords=keywords, disable_rules=disable_rules, silence_gap=silence_gap, silence_caption=silence_caption,
        sfx_dir=sfx_dir, style_overrides=style_overrides)
    out = _out_dir(output_dir)
    path = out / "plan.json"
    path.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
    n_emph = sum(1 for c in p["cards"] for l in c["lines"] for t in l if t.get("emphasis"))
    res = {"plan_path": str(path), "summary": planmod.summarize(p),
           "stats": {"cards": len(p["cards"]), "emphasised_words": n_emph, "sfx_cues": len(p["sfx_cues"]),
                     "ducks": len(p["ducks"]), "language": p["language"], "preset": p["preset"],
                     "duration": p["duration"], "timing_source": p["source"]["kind"]}}
    # Inline only while small: Claude Code saves text results over 50,000 chars to a file, a plan has ~580 chars of
    # JSON per second of speech, and the SDK's indented TextContent roughly doubles that (scripts/bench_speakers.py:
    # the largest inline result measured 42,982 chars). Longer plans stay in plan.json.
    size = len(json.dumps(p, ensure_ascii=False))
    if size <= 20_000:
        return {**res, "plan": p}
    if len(res["summary"]) > 30_000:
        rows = res["summary"][:30_000].rsplit("\n", 1)[0]
        res["summary"] = rows + f"\n... summary cut at 30,000 chars; every card and cue is in {path}"
    return {**res, "note": (f"plan not inline ({size:,} chars of JSON > 20,000): call render_telop with "
                            f"plan_path='{path}'. To change it, edit that file or call plan_telop again with "
                            "emphasis / sfx_cues / style_overrides.")}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True,
                                      openWorldHint=False))
@_explain_errors
def render_telop(
    plan: Annotated[dict[str, Any] | None, Field(description="The plan object from plan_telop (possibly edited).")
    ] = None,
    plan_path: Annotated[str | None, Field(description="Or: path to a plan.json.")] = None,
    output_dir: Annotated[str | None, Field(description="Output folder (default: a new temp folder).")] = None,
    audio_path: Annotated[str | None, Field(description=(
        "Narration to mix into the previews and copy into the Remotion folder (default: the plan's audio_path)."))
    ] = None,
    background: Annotated[str, Field(description=(
        "Preview background: 'auto' (generated 集中線 focus-line backdrop), 'plain:#RRGGBB', or a path to an "
        "image / video (scaled and cropped to the canvas, looped)."))] = "auto",
    bgm_path: Annotated[str | None, Field(description=(
        "Optional music bed for the previews: ducked under the voice (sidechain) and dropped during silence cues."))
    ] = None,
    preview: Annotated[bool, Field(description="Burn telop + SFX (+ narration, BGM) into preview.mp4.")] = True,
    comparison: Annotated[bool, Field(description=(
        "Also render comparison.mp4: flat auto-captions (left) vs telop (right), side by side."))] = False,
    overlay: Annotated[Literal["none", "webm", "prores"], Field(description=(
        "Also render the telop alone on a transparent background (VP9 alpha .webm or ProRes 4444 .mov) for NLEs."))
    ] = "none",
    sfx_dir: Annotated[str | None, Field(description="Folder with your own sounds (same as in plan_telop).")] = None,
    fonts_dir: Annotated[str | None, Field(description="Extra font folder for libass (e.g. downloaded OFL fonts).")
    ] = None,
    font: Annotated[str | None, Field(description="Font family to use instead of the preset's stack.")] = None,
    bgm_db: Annotated[float, Field(ge=-60, le=0, description="BGM level before ducking.")] = -18.0,
    sfx_db: Annotated[float, Field(ge=-30, le=6, description="SFX track level in the previews.")] = -2.0,
) -> dict[str, Any]:
    """Render a telop plan to files: telop.ass (libass/Aegisub/NLE), sfx.wav (timed SFX track) + cues.json,
    remotion/ (timeline.json props + assets for the bundled Remotion component), capcut/ (SRT, SFX track, cue CSV,
    import notes), and optionally preview.mp4 / comparison.mp4 / a transparent overlay. Returns file paths, the
    font actually used, and ffprobe metadata of the videos. Previews of a ~20 s clip take tens of seconds."""
    if plan is None:
        if not plan_path:
            raise ValueError("pass `plan` (object) or `plan_path`")
        plan = json.loads(Path(plan_path).expanduser().read_text(encoding="utf-8"))
    out = _out_dir(output_dir)
    t0 = time.time()
    res = rendermod.render(plan, str(out), audio_path=audio_path, background_spec=background, bgm_path=bgm_path,
                           preview=preview, comparison=comparison, overlay=overlay, sfx_dir=sfx_dir,
                           fonts_dir=fonts_dir, font=font, bgm_db=bgm_db, sfx_db=sfx_db)
    res["seconds"] = round(time.time() - t0, 1)
    res["next"] = "call preview_frames with output_dir and a few times (e.g. the emphasised words' starts) to look"
    return res


@mcp.tool(structured_output=False, annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                                               idempotentHint=True, openWorldHint=True))
@_explain_errors
def caption_video(
    video_path: Annotated[str, Field(description=(
        "The clip to caption (mp4/mov/mkv/webm...): any aspect ratio, any frame rate (29.97 stays 30000/1001), "
        "phone rotation metadata honoured. Its own frames and sound are kept; nothing is cropped or looped."))],
    script: Annotated[str | None, Field(description=(
        "The spoken text, if you have it: restores ! and ? (which drive emphasis) and fixes misheard words while "
        "keeping the ASR timing. Required for a clip without an audio stream (then timed at a reading rate)."))
    ] = None,
    transcript: Annotated[str | None, Field(description=(
        "A timed transcript (path or content: faster-whisper/whisperX JSON, SRT, WebVTT) to use instead of "
        "transcribing the clip."))] = None,
    language: Annotated[Literal["auto", "ko", "ja"], Field(description="Spoken language; auto-detected.")] = "auto",
    preset: Annotated[Literal["auto", "kr-variety", "kr-reaction", "jp-variety", "jp-anime-impact"], Field(
        description="Style preset; auto = kr-variety for Korean, jp-variety for Japanese.")] = "auto",
    emphasis: Annotated[list[EmphasisHint] | None, Field(description=(
        "Your direction, as in plan_telop: words to emphasise / restyle / silence. Read `summary` from a first "
        "call, then call again with hints; the transcript is cached, so the second call skips ASR."))] = None,
    sfx_cues: Annotated[list[CueHint] | None, Field(description="Extra SFX cues to add.")] = None,
    style_overrides: Annotated[dict[str, Any] | None, Field(description=(
        "Deep-merged into the preset. Geometry (x, y, font_size, layer bord/blur/offset) is in pixels of the "
        "1080x1920 reference canvas and is scaled to the clip, e.g. {'font_size': 110} or {'y': 1400}."))
    ] = None,
    output_dir: Annotated[str | None, Field(description=(
        "Output folder. Default: <clip folder>/<clip name>.telop/ (a temp folder if that is not writable)."))
    ] = None,
    model: Annotated[str, Field(description=(
        "faster-whisper model for transcription (needs the [transcribe] extra), e.g. 'medium', 'large-v3'."))
    ] = "medium",
    device: Annotated[Literal["auto", "cuda", "cpu"], Field(description="ASR device; auto tries CUDA first.")
    ] = "auto",
) -> list:
    """Caption your own clip in one call: probe it, transcribe it locally if needed, plan the telop at the clip's
    own size (portrait, square or a landscape lower third), and burn telop + timed SFX over its own frames, mixed
    with its own sound, at its own frame rate and length.

    Writes <name>.telop.mp4, telop.ass, sfx.wav, cues.json, plan.json and capcut/ into the output folder.
    Returns JSON (file paths, `summary` with [word:category+strength] marks, stats, `plan_path`, timings,
    `transcript_reused`) and up to 3 stills at emphasised words. The plan itself is not returned: read or edit
    plan_path and pass it to render_telop for a comparison video, a transparent overlay or Remotion props.
    Time grows with clip length: a 68 s 1080p clip took 22 s with CUDA ASR and 30 s with CPU ASR (model
    'medium', 20-core Linux desktop, RTX 5070); a repeat call reuses the transcript (`transcript_reused`). Long
    clips can run from a terminal instead: telop-mcp caption clip.mp4."""
    from . import video

    res = video.caption_clip(
        video_path, script=script, transcript=transcript, language=language, preset=preset,
        emphasis=[h.model_dump(exclude_none=True) for h in emphasis or []],
        sfx_cues=[c.model_dump(exclude_none=True) for c in sfx_cues or []],
        style_overrides=style_overrides, output_dir=output_dir, model=model, device=device)
    items: list = [json.dumps(res, ensure_ascii=False, indent=1)]
    items += [Image(path=p) for p in res["files"]["frames"]]
    return items


@mcp.tool(structured_output=False, annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                                               idempotentHint=True, openWorldHint=False))
@_explain_errors
def preview_frames(
    output_dir: Annotated[str, Field(description="A render_telop output folder.")],
    times: Annotated[list[float], Field(min_length=1, max_length=8, description="Seconds to grab (max 8).")],
    source: Annotated[Literal["preview", "comparison"], Field(description="Which video to grab from.")] = "preview",
    width: Annotated[int, Field(ge=160, le=1080, description="Width of the returned images.")] = 432,
) -> list:
    """Return still frames of a rendered preview as images (and save them as PNG in output_dir), so you can check
    colours, sizes, line breaks and positions before handing the result over."""
    paths = rendermod.frames(output_dir, times, source, width)
    items: list = [f"{len(paths)} frame(s): " + ", ".join(str(p) for p in paths)]
    items += [Image(path=str(p)) for p in paths]
    return items


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False))
@_explain_errors
def list_styles(
    sfx_dir: Annotated[str | None, Field(description="Include sounds from this folder.")] = None,
) -> dict[str, Any]:
    """List style presets (fonts resolved on this machine, colours and animations per category), emphasis
    categories with their default rules (rule_lexicons, plus rule_guards: when a stem is ignored on purpose, e.g.
    落ち in 落ち着く), animation names, and the SFX library (built-in CC0 sounds + sfx_dir)."""
    from . import fonts

    presets = {}
    lacking = set()
    for name in styles.PRESETS:
        p = styles.get_preset(name)
        fc = fonts.resolve(p["fonts"])
        if fc.family.casefold() != p["fonts"][0].casefold():
            lacking.add(p["language"])
        presets[name] = {"description": p["description"], "language": p["language"], "font": fc.family,
                         "font_installed": fc.installed, "font_source": fc.source,
                         "font_stack": p["fonts"], "font_size": p["font_size"],
                         "anchor": p["anchor"], "reveal": p["reveal"], "base": p["base"],
                         "categories": p["categories"], "sfx_map": p["sfx"]}
    lib = load_library(sfx_dir)
    out = {
        "presets": presets,
        "categories": rules.CATEGORY_DOC,
        "rule_lexicons": rules.LEXICON,
        "rule_guards": rules.GUARD_NOTES,
        "animations": styles.ANIMS,
        "sfx": {k: {kk: v[kk] for kk in ("ko", "ja", "use", "seconds", "anchor", "gain_db", "license", "builtin")
                    if kk in v} for k, v in lib.items()},
    }
    if lacking:
        langs = sorted(lacking)
        out["fonts_hint"] = (f"the first-choice display fonts of the {'/'.join(langs)} presets are not installed, so "
                             "captions fall back to the next font in each stack. To get them, call fetch_fonts with "
                             f"language={langs[0] if len(langs) == 1 else 'all'!r} once (free OFL fonts, about 1.9 MB "
                             "for ko and 11.3 MB for ja); render_telop then finds them by itself.")
    return out


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True,
                                      openWorldHint=True))
@_explain_errors
def transcribe_audio(
    audio_path: Annotated[str, Field(description="Audio or video file.")],
    language: Annotated[Literal["auto", "ko", "ja"], Field(description="Spoken language.")] = "auto",
    model: Annotated[str, Field(description=(
        "faster-whisper model name or local CTranslate2 path, e.g. 'medium', 'large-v3', "
        "'kotoba-tech/kotoba-whisper-v2.0-faster' (Japanese)."))] = "medium",
    device: Annotated[Literal["auto", "cuda", "cpu"], Field(description="auto tries CUDA, falls back to CPU.")
    ] = "auto",
    output_path: Annotated[str | None, Field(description="Where to write the JSON (default: next to a temp dir).")
    ] = None,
) -> dict[str, Any]:
    """Transcribe locally with faster-whisper (word timestamps) and write faster-whisper JSON that plan_telop
    accepts. Needs the [transcribe] extra; models download from Hugging Face on first use unless cached."""
    from . import transcribe as tr

    out = Path(output_path).expanduser().resolve() if output_path else _out_dir(None) / "transcript.json"
    data = tr.transcribe_to_file(audio_path, str(out), language=language, model=model, device=device)
    return {"transcript_path": str(out), "language": data["language"], "duration": data["duration"],
            "device": data["device"], "model": data["model"], "fallback_reason": data.get("fallback_reason"),
            "text": " ".join(s["text"].strip() for s in data["segments"]),
            "words": sum(len(s["words"]) for s in data["segments"])}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True,
                                      openWorldHint=True))
@_explain_errors
def fetch_fonts(
    language: Annotated[Literal["ko", "ja", "all"], Field(description=(
        "Which display fonts: 'ko' = Black Han Sans + Do Hyeon (about 1.9 MB), 'ja' = Dela Gothic One + "
        "Rounded Mplus 1c ExtraBold + Mochiy Pop One (about 11.3 MB), 'all' = both."))] = "all",
) -> dict[str, Any]:
    """Download the free (SIL OFL 1.1) display fonts the presets ask for, each with its OFL.txt, into the user's
    telop font cache. Files come from github.com/google/fonts at a pinned commit and are sha256-checked; files
    already present are not downloaded again. Call this once when list_styles reports a `fonts_hint` or a render
    warns that a font was not found: render_telop and list_styles find cached fonts by themselves (no fonts_dir
    needed). Rendering never downloads; besides this tool, only transcription uses the network (transcribe_audio,
    or caption_video / plan_telop when they must transcribe; once, to fetch the Whisper model). Returns the cache
    folder and one entry per font."""
    from . import fonts

    return fonts.fetch(language)


def main(argv: list[str] | None = None) -> int:
    """No arguments: run the stdio server. `telop-mcp <name> ...` runs telop_mcp.cli_<name>.main(argv)."""
    import importlib
    import pkgutil
    import re

    import telop_mcp

    def usage() -> str:
        cmds = []
        for m in sorted(pkgutil.iter_modules(telop_mcp.__path__), key=lambda m: m.name):
            if m.name.startswith("cli_"):
                try:
                    doc = (importlib.import_module(f"telop_mcp.{m.name}").__doc__ or "").strip().splitlines()
                except Exception as e:  # a command whose optional dependency is missing is still listed
                    doc = [f"(unavailable: {type(e).__name__})"]
                cmds.append(f"  telop-mcp {m.name[4:]:<11} {doc[0] if doc else ''}")
        return "\n".join([
            f"telop-mcp {__version__}: Korean/Japanese variety telop + SFX, as an MCP server.",
            "",
            "  telop-mcp             start the MCP server on stdio (what MCP clients run)",
            *cmds,
            "  telop-mcp --version   print the version",
            "",
            "`telop-mcp <command> --help` lists a command's options. See the README for client setup."])

    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv:
        mcp.run("stdio")
        return 0
    cmd = argv[0]
    if cmd in ("--version", "-V"):
        print(__version__)
        return 0
    if cmd in ("--help", "-h", "help"):
        print(usage())
        return 0
    if not re.fullmatch(r"[a-z][a-z0-9_]*", cmd):
        print(f"telop-mcp: unknown option {cmd!r}\n\n{usage()}", file=sys.stderr)
        return 2
    try:
        mod = importlib.import_module(f"telop_mcp.cli_{cmd}")
    except ModuleNotFoundError as e:
        if e.name != f"telop_mcp.cli_{cmd}":
            raise
        print(f"telop-mcp: unknown command {cmd!r}\n\n{usage()}", file=sys.stderr)
        return 2
    return int(mod.main(argv[1:]) or 0)


if __name__ == "__main__":
    sys.exit(main())
