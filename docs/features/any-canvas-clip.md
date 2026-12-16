# Any canvas, your own clip: `caption_video`, canvas-relative layout and the Remotion background/BGM fix

> **Merged into `main` for 0.2.0 (2026-12-17).** The numbers below were measured on the feature branch before the merge. After the merge the integrator re-ran the full suite (62 tests) and the README hero check (identical `telop.ass`, summaries and decoded video streams versus `f90e6d2`); see `CHANGELOG.md`.
>
> Since the merge, `telop-mcp caption clip.mp4` is the CLI entry point, and `caption_video` probes through `toolchain.media_info`, so it no longer needs ffprobe.

Branch `alpha/any-canvas-clip`, on top of `main` at `f90e6d2`. Everything below was measured on Linux: one 20-core
desktop with an RTX 5070, ffmpeg 8, Python 3.12, Remotion 4.0.550 driven by `/usr/bin/google-chrome`. Nothing was run
on macOS or Windows.

## What changed

**Captions stay on screen at any canvas size.** On `f90e6d2` every preset placed captions at fixed 1080x1920 pixel
positions (`y = 1500`, `x = 540`), so on a 720x1280, 1920x1080, 1280x720 or 1080x1080 canvas the captions were drawn
below the frame or off to the side, and the render quietly showed none. Preset geometry is still written for a
1080x1920 reference canvas, and `src/telop_mcp/layout.py` now maps it onto the real canvas:

- **Portrait and square (W <= H).** Every size scales with `W / 1080`. x keeps its share of the width and y its share
  of the height. A 9:16 canvas of any size breaks lines exactly like 1080x1920 (see `test_layout_is_scale_invariant`).
- **Landscape (W > H): a lower third.** Type is 0.066-0.082 H, depending on the preset. Bottom-anchored captions stand
  on 0.90 H and top-anchored ones (`kr-reaction`) hang from 0.10 H. The silence card is centred, and lines may use
  0.70 W.
- **Overrides.** Geometry in `style_overrides` (`x`, `y`, `font_size`, layer `bord`/`blur`/`offset`) stays in
  reference pixels and is scaled the same way.
- **Editable layout.** The plan now carries a `layout` key, `{x, y, anchor, font_size, scale}`, in this canvas's
  pixels. `render_telop` reads it, so editing it moves the captions. A plan without the key, such as one written by
  an older version, is resolved from its canvas.

At 1080x1920 the reference geometry is the identity, so existing 9:16 output does not change: the README hero `telop.ass`
files are byte-identical. Details are in the evidence section below.

**`caption_video`: one MCP call for your own clip.** The tool takes one required parameter, `video_path`.

```json
{"tool": "caption_video", "arguments": {"video_path": "/path/to/clip.mp4"}}
```

It runs these steps:

1. Probe the clip: displayed size after phone rotation metadata, exact frame rate (30000/1001 stays 30000/1001),
   duration and audio.
2. Transcribe it locally with faster-whisper. This needs the `[transcribe]` extra, and the transcript is cached in the
   output folder.
3. Plan the telop at the clip's own size.
4. Burn the telop and timed SFX over the clip's own frames, mixed with its own sound. Nothing is cropped, scaled,
   looped or re-timed.

It writes `<name>.telop.mp4`, `telop.ass`, `sfx.wav`, `cues.json`, `plan.json`, `transcript.json` and `capcut/` to
`<clip folder>/<name>.telop/`, or to `output_dir`. It returns JSON plus up to 3 stills at emphasised words. The JSON
holds the paths, the `summary` with `[word:category+strength]` marks, stats, timings, `plan_path` and
`transcript_reused`. The plan is never returned inline. To direct the result, call again with `emphasis`,
`sfx_cues` or `style_overrides`: the second call reuses the transcript and skips ASR. `script` (the spoken text) or
`transcript` (SRT/VTT/whisper JSON) can be passed instead of ASR. A clip without an audio stream needs one of them,
and without them the call fails with an error that names both.

**The same pipeline from a terminal.**

```
python -m telop_mcp.cli_caption clip.mp4 [--script kr.txt] [--transcript subs.srt] [--preset kr-variety] [--out DIR]
```

It exits 0 and prints the summary and the output path. On any error it exits 1 with one line on stderr. A `telop-mcp
caption` subcommand was not wired into the `telop-mcp` entry point on this branch; it is since the merge.

**Remotion export.** Two bugs are fixed:

- `Telop.tsx` put every background, videos included, in `<Img>`, so a video background failed. Video backgrounds now
  play muted in `<OffthreadVideo>`, looped like the preview's `-stream_loop`.
- `remotion/timeline.json` had no BGM and no duck windows. The BGM is now copied into `remotion/`, and
  `timeline.json` gains `bgm`, `bgmDb`, `ducks`, `duckRampSeconds`, `sfxDb` and the media lengths. The component
  applies the preview's duck curve to the looped BGM.

The voice-keyed sidechain compression in the ffmpeg preview is not reproduced. The roughly 1.4x text-size gap between
Remotion and libass is still there (measured below). It is not fixed.

**Smaller fixes, each with a regression test:**

- A relative `background` path now works. ffmpeg runs inside the output folder, where the path used to point nowhere.
- The preview's limiter look-ahead is compensated. Every preview's audio used to run 5 ms behind the frames.

## What is new and what is not

- **One-command captioning of your own clip is not new.** [auto-subtitle](https://github.com/m1guelpf/auto-subtitle)
  (MIT, 2,303 stars, last push 2024-07-12) burns Whisper subtitles into a video with one command, through ffmpeg's
  `subtitles` filter over the source file. That path keeps the source size and frame rate by default; auto-subtitle
  itself was not run here. "Keeps the clip's shape" is therefore a fix measured against telop-mcp's own two-call flow
  on `f90e6d2`. It is not a claim against prior art.
- **Per-word animated captions exist elsewhere.**
  - [tscaps](https://github.com/francozanardi/tscaps): 155 stars. It describes itself as agent-friendly and puts SFX
    on words.
  - [pycaps](https://github.com/francozanardi/pycaps): MIT, 238 stars.
  - [short-video-maker](https://github.com/gyoridavid/short-video-maker): MIT, 1,542 stars, with MCP.
  - Commercial products: Submagic and Vrew.

  Star counts are from `gh api repos/<owner>/<repo>` on 2026-12-17. None of these tools was run on Korean or Japanese
  input here, so this document makes no claim about how they handle it.
- **What this branch adds to telop-mcp:** the Korean/Japanese, rule-directed telop and timed SFX it already made for
  1080x1920 scripts now land on screen at any canvas size, directly on the user's own footage, locally, without a paid
  service, in one call with one required parameter. Every choice can still be overridden by the calling model.

## Evidence

Every number below comes from the command next to it. `$WORK` is a scratch folder. "Base" means the same command run
against `f90e6d2`, either with `PYTHONPATH=<f90e6d2 checkout>/src` and the working directory set there, or, for the
MCP benches, with a stdio server that inherits that environment. Clips are synthetic: a lavfi `testsrc2` picture with
the README hero's Korean narration (16.56 s, Raon-Speech-9B default voice, not committed; any speech WAV works).

### Core features unchanged (README hero over the SDK stdio client)

This is the README hero `plan_telop` + `render_telop` (KR with BGM and comparison), the e2e SRT and the JP hero, driven
over the MCP stdio client.

| | `f90e6d2` | this branch |
|---|---|---|
| KR `telop.ass` md5 | `1faa34fcda1582b31479d32ea22d9b17` | identical |
| JP `telop.ass` md5 | `37d26954370ae4d6f9782203697a99d5` | identical |
| SRT `telop.ass` md5 | `d4b81d1e6bb76f860bd79ca8f613e1f0` | identical |
| plan / summary | | plan identical except the added `layout` key; summary identical (KR, JP, SRT) |
| KR preview / comparison video stream (decoded `-f md5`) | `40a9f2d0...` / `61eb6c67...` | identical |
| KR preview audio | | differs on purpose: the 5 ms limiter delay is gone |
| KR plan / render wall time | 1.32 s / 6.77 s (load 2.0) | 1.36 s / 6.94 s (load 2.8-3.8) |
| `uv run pytest -q` | 16 passed in 5.81 s | 23 passed in 7.05 s (16 existing + 7 new) |

Wall times depend on the machine's load; all runs here were at a 1-minute load average of 2-4 on 20 cores. Two runs
of this branch's code (the interrupted WIP commit and the final one) took 6.67 s and 6.94 s for the KR render, so
the 2.5% difference from base is within run-to-run variation.

### 1. Anchors and estimated line boxes on 9 canvases

Command: `uv run python scripts/bench_canvas.py static`. It uses the KR and JP README hero scripts as script-only
plans. A caption counts as on screen when every `\pos`/`\move` anchor is inside PlayRes and every estimated line box is
inside [0.05 W, 0.95 W] x [0, H]. Each `\move` is checked at both ends.

| canvas | KR anchors, boxes: base -> branch | JP anchors, boxes: base -> branch |
|---|---|---|
| 1080x1920 | 24/24, 60/60 -> 24/24, 60/60 | 15/15, 48/48 -> 15/15, 48/48 |
| 720x1280 | 0/24, 0/90 -> 24/24, 60/60 | 0/15, 0/60 -> 15/15, 48/48 |
| 1920x1080 | 0/21, 0/48 -> 21/21, 48/48 | 0/12, 0/30 -> 12/12, 30/30 |
| 1280x720 | 0/21, 0/54 -> 21/21, 48/48 | 0/15, 0/48 -> 12/12, 30/30 |
| 1080x1080 | 0/24, 0/60 -> 24/24, 60/60 | 0/15, 0/48 -> 15/15, 48/48 |
| 240x426 | 0/30, 0/108 -> 24/24, 60/60 | 0/18, 0/66 -> 15/15, 48/48 |
| 4096x2304 | 21/21, 12/42 -> 21/21, 48/48 | 12/12, 0/24 -> 12/12, 30/30 |
| 240x4096 | 0/30, 0/108 -> 24/24, 60/60 | 0/18, 0/66 -> 15/15, 48/48 |
| 4096x240 | 0/21, 0/42 -> 21/21, 42/42 | 0/12, 0/24 -> 12/12, 24/24 |

The branch reaches 100% on all 9 canvases. Card counts differ from base on non-reference canvases because lines now
break at a width relative to the canvas.

What this check does not show: line widths are estimated from character classes and each word's resting
`\fscx`, not measured from the font. The rendered check below is the measured one. The resolved geometry for every
preset and canvas is printed by `uv run python scripts/bench_canvas.py layout`.

### 2. Rendered pixels

Command: `uv run python scripts/bench_canvas.py pixels --presets all [--canvases WxH ...]`. It renders `preview.mp4` on
`plain:#202020` and grabs 3 emphasised-word times per preset and canvas. For each grab it checks:

- (a) the mean |diff| against the bare background inside the predicted caption box is above 10 (0-255 scale);
- (b) no pixel in the outer 2% of the frame differs by more than 10;
- (c) the ratio of the measured ink width to the estimated width.

| scope | base (a) / (b) | branch (a) / (b) | max ink/estimate |
|---|---|---|---|
| auto presets (KR, JP) x 720x1280, 1920x1080, 1280x720, 1080x1080 x 3 | 2/24, 22/24 | | |
| 4 presets x the same 4 canvases x 3 | 17/48, 42/48 | **48/48, 48/48** | 0.807 |
| 4 presets x 240x426, 4096x2304, 240x4096, 4096x240 x 3 | | **48/48, 48/48** | 0.816 |

The smallest (a) margin is 13.2, for `kr-reaction`'s first emphasised word at 4096x240. Ink was never wider than the
estimate (largest ratio 0.816), so the estimate errs on the safe side on these scripts. The slowest single render was
4096x2304 at 7.85 s.

### 3. `caption_video` on 5 clip shapes, one MCP call each

Command:

```
TELOP_GPU_LOCK=$WORK/gpu.lock uv run python scripts/bench_canvas.py clips --work $WORK/clips \
  --narration kr_narration.wav --cli-check "16x9 tagged rot90"
```

Each 16.83 s clip is captioned by one `caption_video` call over the SDK stdio client, with ASR (faster-whisper medium,
CUDA). Base runs `--flow two-call` (`plan_telop` + `render_telop`) on `f90e6d2`.

| shape | displayed size | r_frame_rate | packets src/out | duration src/out (s) | A/V offset | 1 call, wall |
|---|---|---|---|---|---|---|
| 9:16 @ 30 | base ok -> ok | ok -> ok | 505/514 -> 505/505 | 16.833/17.133 -> 16.833/16.833 | 5.0 -> 0.0 ms | 8.4 s* |
| 16:9 @ 24 | ok -> ok | ok -> ok | 404/411 -> 404/404 | 16.833/17.133 -> equal | 5.0 -> 0.0 ms | 5.2 s |
| 9:16 @ 60 (720x1280) | ok -> ok | ok -> ok | 1010/1028 -> 1010/1010 | 16.833/17.133 -> equal | 5.0 -> 0.0 ms | 5.3 s |
| 16:9 @ 30000/1001 | ok -> ok | **30/1** -> 30000/1001 | 505/515 -> 505/505 | 16.85/17.166 -> equal | 5.0 -> 0.0 ms | 5.9 s |
| 16:9 stored, rotation 90 (shown 1080x1920) | **1920x1080** -> 1080x1920 | ok -> ok | 505/514 -> 505/505 | 16.833/17.133 -> equal | 5.0 -> 0.0 ms | 5.8 s |

\* The first call includes loading the ASR model.

How the columns were measured:

- The A/V offset is the lag of the output audio against the source audio, found by cross-correlation (positive means
  late).
- Every branch output has an audio stream and caption pixels at one emphasised word: 29,226 to 66,080 pixels differ
  by more than 40 from the source frame.
- A band at the top of the frame that never holds captions differs from the source by a mean of 0.06-0.11. That is
  encode noise: the footage is not cropped or shifted.

A clip with no audio and no `script`/`transcript` returns a tool error (`is_error` true):

```
Error executing tool caption_video: ValueError: the clip has no audio stream, so there is nothing to transcribe:
pass `script` (the text to caption, timed at a reading rate) or `transcript` (SRT/VTT/whisper JSON)
```

**Call count.** In the tool schemas from `list_tools`, `caption_video` requires 1 parameter. The base flow for the
same task is 2 calls (`plan_telop`, then `render_telop`), with `width`, `height` and `fps` probed by the caller, plus
`background` and `audio_path` set by hand: at least 5 hand-set parameters.

### 4. A long clip with real ASR

Command:

```
TELOP_GPU_LOCK=... uv run python scripts/bench_canvas.py clips --only "16x9@30000/1001" --repeat 2 \
  --narration kr_x4.wav
```

`kr_x4.wav` is the hero narration 4 times with 0.6 s gaps, 67.96 s. The clip is 1920x1080 at 30000/1001, 68.27 s,
2,046 frames. The private GPU lock was held inside the shared heavy-job lock.

| call | wall | ASR | plan | render | RTF (wall / clip) | `transcript_reused` |
|---|---|---|---|---|---|---|
| 1st (CUDA, medium) | 22.2 s | 6.99 s | 1.25 s | 13.25 s | 0.325 | false |
| 2nd, same clip | 14.0 s | 0 (skipped) | 0.11 s | 13.17 s | 0.205 | **true** |
| 1st with `--device cpu` (int8, 8 threads) | 30.1 s | 14.8 s | 1.35 s | 13.26 s | 0.441 | false |

- Output: 2,046 of 2,046 frames, rate 30000/1001, A/V offset 0.0 ms.
- Result: 6,488 characters of text and 3 images. The plan is never inline.
- All runs stayed under 60 s.
- CPU and CUDA ASR produce different transcripts, so their `telop.ass` files differ.

For much longer clips, run the CLI rather than an MCP call. MCP hosts apply tool time limits that were not measured
here.

### 5. CLI and MCP produce the same file

`python -m telop_mcp.cli_caption "16x9_tagged_rot90.mp4" --out <dir>` on the rotation-tagged clip:

- It exits 0 in 8.9 s, including its own ASR run.
- Its `telop.ass` md5 is `e1d3310e574e9bc0a82c28a5189db116`, the same as the MCP call on the same clip.
- A missing input exits 1 with one stderr line: `telop-mcp caption: video not found: <path>`.

The bench runs this check with `--cli-check`.

### 6. Remotion

Commands are run in `remotion/`. The export is the KR hero planned at 1920x1080, with `background=<1920x1080 testsrc2
clip>.mp4` and `bgm_path=bgm.wav`.

```
npx tsc --noEmit                                     # passes
npx remotion still src/index.ts Telop out.png --props=<out>/remotion/timeline.json \
  --public-dir=<out>/remotion --frame=392 --scale=0.5 --browser-executable=/usr/bin/google-chrome
```

- **Base (`f90e6d2`):** the still fails with `Error loading image with src: http://localhost:3000/public/background.mp4.
  Failed 3 times`, and `timeline.json` has no `bgm` or `ducks` key.
- **Branch, still at 960x540:** the mean |diff| against the empty `#111` canvas is 227.6, so the video frame is drawn.
  Comparing it with a still rendered from the same props with `cards: []` isolates the caption ink: bbox
  [290, 426, 672, 496], 13,965 pixels, 0 pixels in the outer 2%.
- **Ducking:** `npx remotion render ... --frames=255-434 --scale=0.25` renders 6 s (8.5-14.5 s) across the duck
  window at 10.94-12.68 s. RMS was measured inside the plateau (11.09-12.53 s) and outside the window (8.50-10.89 s
  and 12.73-14.52 s):

| render | outside | inside the duck | drop |
|---|---|---|---|
| Remotion, full mix | -18.1 dBFS | -30.5 dBFS | 12.5 dB |
| Remotion, BGM only (`audio`, `sfxTrack` = null) | -36.7 dBFS | -57.3 dBFS | 20.7 dB (the plan asks for 20) |
| ffmpeg preview of the KR hero plan (same narration, BGM and ducks), the same 6 s cut and windows | -18.1 dBFS | -30.5 dBFS | 12.4 dB |

The 20 s BGM did not loop in this 17 s timeline, so the looped-volume path (`loopVolumeCurveBehavior="extend"`) is
type-checked but not measured.

**Size gap, still open.** At the same frame, the caption ink is 382 x 70 px in the Remotion still and 274 x 55 px in
the libass frame, both at 960x540. That is 1.39x wider in Remotion. It is the same gap as the earlier 122 px vs 84 px
measurement at 1080x1920, and this branch does not fix it.

### 7. Tests

`tests/test_canvas.py` holds one test per rule or bug:

- `test_non_reference_canvases_keep_captions_on_screen`
- `test_relative_background_path_renders`
- `test_layout_is_scale_invariant`
- `test_preview_audio_not_delayed_by_limiter_lookahead`
- `test_caption_clip_keeps_rotated_ntsc_clip_shape`
- `test_silent_clip_without_text_names_script_and_transcript`
- `test_remotion_props_carry_video_background_and_bgm` (no browser)

The full suite ran once at the end: 23 passed in 7.05 s.

## Limits

- **Linux only.** Nothing ran on macOS or Windows.
- **Synthetic footage only.** All clips are lavfi `testsrc2` pictures with TTS narration. No real phone footage was
  tested: variable frame rate, HDR/10-bit, edit lists, or audio that starts before the video. HDR input is converted
  to 8-bit yuv420p without tone mapping.
- **Odd frame sizes** are padded by 1 px for libx264, so the output is 1 px larger than the source.
- **Line widths are estimated** from character classes, not measured from the font. On the scripts above the ink was
  always narrower than the estimate, but other text and fonts can differ.
- **The A/V offset was measured** against the clip's own audio by cross-correlation of 16 kHz mono (search range
  ±500 ms in the bench, ±25 ms in the test). It shows the audio is not shifted; no lip-sync material was tested.
- **Remotion** shows text about 1.4x larger than libass, and it does not reproduce the preview's voice-keyed BGM
  compression. Only two stills (960x540) and two 6 s renders (480x270) were made.
- **Timing depends on the machine and its load.** The CPU ASR figure is for an 8-thread int8 run on a 20-core
  desktop. MCP host time limits (Claude Desktop, Claude Code) were not measured.
- **Rule-based emphasis** is unchanged on this branch. False positives are handled by a separate package.
