# telop-mcp

Korean and Japanese variety-show captions (**telop**) with timed sound effects, for any MCP client: your model
directs, telop-mcp renders, locally and for free.

![Korean demo: a flat Whisper-style burn-in (left) next to telop-mcp (right)](docs/demo_kr_comparison.gif)

Left: the raw Whisper text burned in as flat sentences, the [auto-subtitle](https://github.com/m1guelpf/auto-subtitle)
kind of output, drawn by telop-mcp for comparison. Right: telop-mcp. The GIF is silent; **[the MP4 has the SFX and
ducked BGM](docs/demo_kr_comparison.mp4)** (0.6 MB download).

```bash
# once: install + self-test (53 s here with a cold uv cache; Claude Code waits only 30 s)
uvx --from "telop-mcp[transcribe] @ git+https://github.com/4kwang17/telop-mcp" telop-mcp doctor
# then register it
claude mcp add telop -- \
  uvx --from "telop-mcp[transcribe] @ git+https://github.com/4kwang17/telop-mcp" telop-mcp
```

Then ask your client something like *"Caption ~/clips/take3.mp4 as a Korean variety short."*: the server's
instructions point the model at `caption_video`, which needs only the clip's path.

<details>
<summary>What produced the clip above</summary>

[`scripts/make_demo.py`](scripts/make_demo.py) started the server and made these calls over stdio with the official MCP
SDK client, the way an MCP host would (no Claude session was involved). The inputs are in [`docs/demo/`](docs/demo).

```bash
uv sync --extra cuda && uv run telop-mcp fonts all                       # GPU ASR, OFL display fonts
mkdir -p demo-work && uv run python scripts/demo_bgm.py demo-work/bgm.wav     # the seeded CC0 music bed
uv run python scripts/make_demo.py --audio docs/demo/kr_narration.flac --script docs/demo/kr.txt --name kr \
  --lang ko --preset kr-variety --bgm demo-work/bgm.wav --media docs --gif-from 4.6
```

From a fresh clone on Linux with an NVIDIA GPU, these commands rebuilt the committed MP4 and GIF byte for byte.
With CPU transcription (`--extra transcribe`) some word times move by a few hundred ms, so the summary differs
slightly.

```text
transcribe_audio {"audio_path": "kr_narration.flac", "language": "ko"}           # faster-whisper medium, CUDA
plan_telop      {"transcript": "whisper.json", "script": "<kr.txt>", "audio_path": "kr_narration.flac"}
render_telop    {"plan": <plan>, "audio_path": "kr_narration.flac", "bgm_path": "bgm.wav", "comparison": true}
```

`plan_telop` returned this summary (excerpt). `[word:category+strength]` marks an emphasised word; `s*` lines are
SFX cues:

```text
  c3   4.26-  6.90  [근데:twist3] [알고:twist3] [보니:twist3] / [일등:number3] [당첨!:success3]
  c4   6.90-  8.50  무려 [이십억:number3] [원!:number3]
  c5   8.50-  9.32  [대박!:exclaim3]
  q1  11.19- 12.58  (정적)
  c7  12.60- 14.53  [사실:twist2] [꿈이었어요.:failure2]
  s1   4.34  sfx scratch (-4.5 dB)  twist: '근데' (twist word '근데' + '!')
  s4   7.60  sfx drumroll (-6.5 dB)  build-up before a big number (roll ends on the word)
  s5   8.58  sfx boing (-2.5 dB)  exclaim: '대박!' (exclaim word '대박' + '!')
  s6  11.09  sfx crickets (-10.5 dB)  1.8s of silence after '미쳤다!'
duck  10.94- 12.68  -20 dB  long silence: drop the BGM so the pause lands
```

Whisper heard `1등` and `20억원` and dropped every `!`. Passing the script brought back `일등 당첨!` and `이십억 원!`,
and the `!` marks feed the emphasis rules. The display fonts (Black Han Sans, Dela Gothic One) were fetched with
`telop-mcp fonts all`.
</details>

## What it does

- **Your clip in, captioned clip out.** `caption_video` probes the clip, transcribes it locally, plans the telop at the
  clip's own size (portrait, square, or a lower third on landscape), and burns telop + timed SFX over its own frames
  and sound. It keeps the displayed size, the exact frame rate (29.97 stays 30000/1001) and the frame count.
- **Language-aware.** Korean is split into eojeol with kiwipiepy morphemes; Japanese into bunsetsu from fugashi +
  UniDic. Lines break after particles and endings, a number stays with its counter (`이십억 원`), a Japanese
  particle stays with its word.
- **Directed by your model.** Every decision is a parameter: `emphasis` hints (word, category, strength, colours,
  scale, animation, SFX), extra `sfx_cues`, `keywords`, `style_overrides`, or an edit of the plan JSON. When the
  model gives no direction, deterministic rules decide.
- **Variety-show idiom.** A twist word turns red and bounces, a price slams in with a ding after a drum roll, a
  letdown flips down with a crash, and a long pause gets crickets, a `(정적)` / `シーン…` card and a BGM duck.
- **Script alignment.** Pass the script with an ASR transcript: its text and punctuation replace the ASR text while
  the ASR word timing is kept.
- **Outputs.** Animated `.ass` (layered double outlines, `\t` bounces, flashes, wiggle, 3D flip), `sfx.wav` +
  `cues.json`, a burned MP4, a plain-vs-telop comparison, a transparent overlay (VP9 `.webm` or ProRes 4444 `.mov`),
  Remotion props, and a CapCut import bundle.
- **No keys, no LLM calls, no paid APIs** inside the server. 12 SFX synthesised with numpy (CC0).

## Gallery

**Your own 16:9 clip, one call.** Footage: Conway's Game of Life from ffmpeg's `lavfi` source, made for this demo,
with the Japanese narration. ([MP4 with sound](docs/demo_game_16x9.mp4))

![A 16:9 clip captioned by one caption_video call](docs/demo_game_16x9.gif)

```text
caption_video {"video_path": "game_clip.mp4"}
→ 1280x720 @ 30000/1001 in and out, 356 of 356 frames
→ 6.2 s for an 11.9 s clip (5.0 s of it local ASR on CUDA)
  c2   3.58-  5.58  [実は:twist3] [なんと:twist3] [3000円!:number3]
  c3   5.58-  6.93  [マジで:exclaim3] [ヤバい!:exclaim3]
  q1   6.98-  8.44  シーン…
  c4   8.46-  9.64  [でも、:twist2]
  c5   9.64- 11.20  味は [普通でした:failure2]
```

**Directing it.** The model read that summary and called again. The transcript was cached, so the second call took
1.2 s:

```json
caption_video {"video_path": "game_clip.mp4",
  "emphasis": [{"text": "普通でした", "category": "failure", "strength": 3, "sfx": "dodon",
                "reason": "the punchline: make the letdown land"},
               {"text": "でも", "category": "none"}],
  "sfx_cues": [{"sfx": "whoosh", "at_text": "ラーメン", "offset": -0.15}]}
```

```text
transcript_reused: true
  c4   8.46-  9.64  でも、
  c5   9.64- 11.20  味は [普通でした:failure3]
  s1   0.39  sfx whoosh (-5.5 dB)  caller cue
  s6  10.24  sfx dodon (-2.5 dB)  failure: '普通でした' (the punchline: make the letdown land)
```

**Japanese, same pipeline** (`jp-variety`). ([MP4 with sound](docs/demo_jp_comparison.mp4))

![Japanese demo: flat burn-in vs telop](docs/demo_jp_comparison.gif)

**Four presets on the same moment**, each still cropped to its caption (`kr-reaction` sits near the top of the
frame, the others in the lower half; [`scripts/make_presets.py`](scripts/make_presets.py)):

![The four presets: kr-variety, kr-reaction, jp-variety, jp-anime-impact](docs/presets.jpg)

More prompts that map onto the tools:

> *"Here is the whisperX JSON of our two-person podcast clip (diarized). Make Korean variety captions, give 민수
> (SPEAKER_00) yellow edges and 지아 (SPEAKER_01) sky blue, and render it over clip.mp4."*
> ([transcript inputs](docs/features/transcript-inputs.md))

> *"Caption this narration with jp-anime-impact, don't stress the questions, and give me a transparent overlay
> for my editor."* (`preset`, `disable_rules: ["question"]`, `overlay: "prores"`)

The first prompt uses `style_overrides: {"speakers": {"SPEAKER_00": {"name": "민수", "color": "#FFE45C"}}}`; these
two prompts are illustrations of the parameters, not recorded sessions.

## Quickstart

**1. Requirements.**

- [uv](https://docs.astral.sh/uv/): `curl -LsSf https://astral.sh/uv/install.sh | sh` (macOS/Linux) or
  `powershell -c "irm https://astral.sh/uv/install.ps1 | iex"` (Windows). `uvx` installs from GitHub, so it also
  needs `git`.
- ffmpeg **with libass**. Linux: `sudo apt install ffmpeg fonts-noto-cjk` (Debian/Ubuntu builds include libass).
  macOS: `brew install ffmpeg-full` (the core `ffmpeg` formula has no libass). Windows: `winget install Gyan.FFmpeg`.
  On macOS and Windows a bundled ffmpeg with libass (imageio-ffmpeg) is installed anyway and used when needed
  (untested on those systems); on Linux, add it with the `[ffmpeg]` extra.

**2. Pre-warm once.** The first run downloads and builds the environment, including two dictionary packages of
146 MB. Here, with a fresh uv cache, that took **53 s** (1.7 GB cache) for the `[transcribe]` install; an earlier
run on a slower connection took 175 s. Claude Code gives a server 30 s to start, so run the doctor first:

```bash
uvx --from "telop-mcp[transcribe] @ git+https://github.com/4kwang17/telop-mcp" telop-mcp doctor
```

It checks ffmpeg/libass, fonts and transcription, renders a 3 s self-test clip, prints its path and ends with `OK`
or a one-line fix. Afterwards the server starts in about 0.4 s. (Alternatively start Claude Code with a longer
timeout: `MCP_TIMEOUT=300000 claude`.)

**3. Optional display fonts** (13.2 MB, SIL OFL, into your user cache, never into a repo):

```bash
uvx --from "telop-mcp[transcribe] @ git+https://github.com/4kwang17/telop-mcp" telop-mcp fonts all
```

Without them the presets fall back to Noto Sans CJK (Linux) or the OS's own CJK fonts. Your model can also call
`fetch_fonts`.

**4. Add it to your client.** Use the same `--from` spec as in step 2 so uv reuses the warm environment.
Replace `[transcribe]` with `[cuda]` for NVIDIA GPU transcription on Linux, or drop it if you always pass
transcripts or scripts.

Claude Code:

```bash
claude mcp add telop -- \
  uvx --from "telop-mcp[transcribe] @ git+https://github.com/4kwang17/telop-mcp" telop-mcp
```

Claude Desktop (`claude_desktop_config.json`) and Cursor (`~/.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "telop": {
      "command": "uvx",
      "args": ["--from", "telop-mcp[transcribe] @ git+https://github.com/4kwang17/telop-mcp",
               "telop-mcp"]
    }
  }
}
```

Cursor one-click: [install telop in Cursor](https://cursor.com/install-mcp?name=telop&config=eyJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyItLWZyb20iLCJ0ZWxvcC1tY3BbdHJhbnNjcmliZV0gQCBnaXQraHR0cHM6Ly9naXRodWIuY29tLzRrd2FuZzE3L3RlbG9wLW1jcCIsInRlbG9wLW1jcCJdfQ%3D%3D).
VS Code:

```bash
code --add-mcp '{"name":"telop","type":"stdio","command":"uvx","args":["--from","telop-mcp[transcribe] @ git+https://github.com/4kwang17/telop-mcp","telop-mcp"]}'
```

These snippets follow each client's documented format. The server itself was tested over stdio with the official MCP
SDK client, including when installed by `uvx`; it was not attached to Claude Code, Claude Desktop, Cursor or VS Code
during testing.

**From a terminal**, without an MCP client:

```bash
uvx --from "telop-mcp[transcribe] @ git+https://github.com/4kwang17/telop-mcp" \
  telop-mcp caption clip.mp4
# -> clip.telop/clip.telop.mp4, telop.ass, sfx.wav, cues.json, plan.json, capcut/
```

## Tools

| tool | what it does | returns |
|---|---|---|
| `caption_video` | your clip → burned telop + SFX at its own size, rate and length; local ASR when needed (cached); optional `script`, `transcript`, `emphasis`, `sfx_cues`, `style_overrides` | JSON (paths, `summary`, stats, timings, `plan_path`, `transcript_reused`) + up to 3 stills |
| `plan_telop` | transcript / script / audio → an editable plan: cards, lines, word tokens with emphasis and style, SFX cues with reasons, duck windows, layout. Takes `emphasis`, `sfx_cues`, `keywords`, `disable_rules`, densities, `style_overrides`, canvas size, line limits | `summary`, `stats`, `plan_path`, and the plan inline when its JSON is at most 20,000 chars |
| `render_telop` | plan (or `plan_path`) → `telop.ass`, `sfx.wav`, `cues.json`, `remotion/`, `capcut/`; optional preview MP4, comparison MP4, `overlay` (`webm` / `prores`); background `auto` / `plain:#hex` / image / video; optional BGM with ducking; `font`, `fonts_dir`, `sfx_dir` | file paths, the font actually used, media metadata |
| `preview_frames` | stills from a render | MCP image content + PNG paths |
| `list_styles` | presets with the font found on this machine, categories, rule lexicons and guards, animations, SFX library | JSON |
| `transcribe_audio` | local faster-whisper with word timestamps; tries CUDA, falls back to CPU | faster-whisper JSON path, text |
| `fetch_fonts` | downloads the OFL display fonts the presets name (sha256-checked) into the user cache | cache folder, one entry per font |

**Accepted transcripts:** faster-whisper JSON, whisperX JSON (diarized or not), ElevenLabs Scribe JSON as cached by
[video-use](https://github.com/browser-use/video-use), SRT, WebVTT (inline word timestamps are used), or a plain
script (timed by silence detection with audio, or by reading rate without). Script lines may start with a speaker
(`A:`, `민수:`, `ボケ：`); each speaker gets its own edge colour and a card never mixes speakers.

**CLI:** `telop-mcp` (the stdio server), `telop-mcp doctor`, `telop-mcp fonts [ko|ja|all]`,
`telop-mcp caption clip.mp4`, `telop-mcp --version`.

Optional environment: `TELOP_GPU_LOCK=/path/to/gpu.lock` makes CUDA transcription hold an exclusive `flock` on that
file (for shared GPUs); `TELOP_FFMPEG` picks an ffmpeg; `TELOP_FONT_CACHE` moves the font cache.

## How it decides what to stress

Without hints, a small set of lexicon + part-of-speech rules picks the words. They are listed by `list_styles`.

| category | examples | default look (kr-variety) | default SFX |
|---|---|---|---|
| twist | 근데 알고 보니, 사실 / 実は, まさか, なんと (a lone sentence-initial 근데 / でも only with a payoff) | red, bounce | scratch (KR) / ズーン (JP) |
| exclaim | 대박, 미쳤다, 헐 / ヤバい, マジ, すごい | pink, bounce + wiggle | 띠용 boing (ドドン in jp-anime-impact) |
| number | 20억 원, 1등 / 三千円 (money is strength 3; clock times, dates, ages are not news) | red, slam + white flash | ding; drum roll before a big reveal |
| failure | 망했다, 실패 / 終わった, 普通でした | pale blue, flips down | 와장창 crash |
| success | 당첨, 합격 / 優勝, 最高 | mint, pop + flash | キラキラ sparkle |
| laugh | ㅋㅋㅋ, 하하 / www, 笑 | lime, wiggle | pop |
| elongation | 진짜아아, すごーい, !!! | orange, stretch | whoosh |
| question / shout | sentence ends in ? / ! | tilt / bounce | pop / none |
| long pause (≥1.2 s) | | `(정적)` / `シーン…` card | crickets + BGM duck |

**How good are the defaults?** On 157 held-out Korean and Japanese sentences, written and labelled for this repo
before the rules were changed, the rules as frozen before scoring reached **89.5%** emphasis precision and **86.1%**
SFX-cue precision (0.1.0: 53.4% and 48.1%), with recall unchanged at 88.7%. Two code bugs seen in that split were
fixed afterwards; the shipped rules score 91.3% and 87.3% on it, which is no longer a held-out number. One person
wrote the sentences and the rules, so treat this as a check of known traps (普通に, 落ち着く, 終わってから, 10분만,
-으면), not of real broadcast speech.
Details: [docs/features/rules-precision.md](docs/features/rules-precision.md). Irony and context are your model's
job, through `emphasis` hints.

## Performance

Measured on one Linux desktop (20 cores, RTX 5070, ffmpeg 8) at a load average of 1-5. Times depend on the machine
and its load.

| job | wall time |
|---|---|
| `render_telop` of the 16.8 s README hero: preview + comparison + BGM | 6.5 s |
| `caption_video`, 11.9 s 1280x720 clip, first call (local ASR 5.0 s on CUDA) | 6.2 s |
| the same clip, directed second call (transcript reused) | 1.2 s |
| `caption_video`, 68 s 1920x1080 @ 29.97 clip: CUDA ASR / CPU ASR / repeat call | 22.2 s / 30.1 s / 14.0 s |
| cold `uvx ... [transcribe] ... telop-mcp doctor` with an empty uv cache | 53.1 s |
| server start once installed (`initialize` over stdio) | 0.4 s |
| full test suite (63 tests) | 9.6 s |

MCP hosts limit how long a tool call may run. Claude Code documents a 30-minute limit for a stdio tool call that
sends no response or progress ([MCP docs](https://code.claude.com/docs/en/mcp)); other hosts were not checked. For
long clips, use `telop-mcp caption` from a terminal.

## Why this exists

Korean and Japanese shorts lean on telop: the twist word turns red, the price slams in, the awkward pause gets
crickets. Many open caption pipelines burn the same white sentence for everything; several tools do emphasise single
words (below). telop-mcp's claim is the combination: among the tools we could find, it is the only
MIT-licensed, local, no-API-key pipeline that applies Korean/Japanese morphology-aware line breaking plus rule-based
per-word emphasis and timed SFX to a transcript, with every choice overridable by the calling model over MCP. Each
piece on its own exists elsewhere:

| project | stars | licence | what it is (from its README) |
|---|---:|---|---|
| [auto-subtitle](https://github.com/m1guelpf/auto-subtitle) | 2,303 | MIT | one command: Whisper subtitles generated and burned into a video (white text on a translucent box) |
| [short-video-maker](https://github.com/gyoridavid/short-video-maker) | 1,542 | MIT | short videos for TikTok / Reels / Shorts over MCP and REST; its README says the voiceover is English only; archived |
| [pycaps](https://github.com/francozanardi/pycaps) | 238 | MIT | animated subtitles with Python and CSS templates; animations and effects including sound effects |
| [tscaps](https://github.com/francozanardi/tscaps) | 156 | AGPL-3.0 | browser video editor for animated captions; an agent drives it through its local MCP server; on-device Whisper, music and SFX placed on words |
| [MakeMyClip editor](https://github.com/MakeMyClip/editor) | 109 | MIT | AI video editor for MCP clients: silence and retake removal, local whisper.cpp, captions with word highlight, export to Final Cut Pro / Resolve / Premiere |
| [CapForge](https://github.com/FRSname/CapForge) | 49 | MIT | subtitle generator with word-by-word alignment and styled rendering, plus an MCP server for Claude Desktop / Code |
| Submagic, Vrew | | commercial | hosted (Submagic) and desktop (Vrew, made in Korea) video editors with automatic captions; not checked further |

Stars, licences, archive status and descriptions from the GitHub API and each README on 2026-12-17. Of these
READMEs, only MakeMyClip's mentions Korean or Japanese (its word highlight supports those scripts). None of these
tools was run here, so this table does not compare output quality. If you need an editable NLE timeline, MakeMyClip exports one and
telop-mcp does not.

## Exports

- **ASS.** Plays with its animations in mpv (checked here); other libass players such as VLC and Aegisub should
  too (not tested). Burn it in with `ffmpeg -i in.mp4 -vf subtitles=telop.ass out.mp4`. The animations are ASS
  override tags that libass renders. Expect video editors (Premiere, Resolve, CapCut) to drop them (none was tested
  here), so for an editor use the burned MP4 or the transparent overlay.
- **Overlay.** `render_telop` with `overlay: "webm"` (VP9 with alpha) or `"prores"` (ProRes 4444 `.mov`): the fully
  animated telop on a transparent background. Alpha was checked by compositing with ffmpeg only.
- **Remotion.** [`remotion/`](remotion) holds a component that plays `remotion/timeline.json` with the same
  keyframes, the video or image background, the SFX track and the BGM with its duck windows:

  ```bash
  cd remotion && npm install
  npx remotion render src/index.ts Telop out.mp4 \
    --props=<render dir>/remotion/timeline.json --public-dir=<render dir>/remotion
  # Remotion downloads its own headless Chrome; to use an installed one add --browser-executable=/usr/bin/google-chrome
  ```

  Remotion text is about 1.4x larger than the libass render (CSS sizes a font by its em, libass by its line height),
  and the preview's voice-keyed BGM compression is not reproduced.
- **CapCut.** Recent CapCut desktop builds store drafts encrypted and change the schema between releases
  ([pyCapCut](https://github.com/GuanYixuan/pyCapCut)), so telop-mcp writes an import bundle instead of a draft:
  `capcut/telop.srt` (one cue per card, unstyled), the timed `sfx.wav`, `cues.csv` + `sfx/`, and the overlay when
  requested. CapCut import was not tested.

## FAQ

**Does it call an LLM or need an API key?** No. Your MCP client's model reads the `summary` and passes direction
back as parameters. Without direction, the rules decide.

**Does it use the network?** Only to install, when you run `fetch_fonts` / `telop-mcp fonts`, and when the first
transcription with a model downloads it from Hugging Face. Later transcriptions load the cached model without
contacting Hugging Face. Rendering never downloads anything.

**Other languages?** Korean and Japanese only. Text in another language is planned as Korean, so its emphasis
rules do not mean much.

**My own fonts and sounds?** `font` / `fonts_dir` pick the typeface (they now win over the preset's stack).
`sfx_dir` adds sounds; a file named like a built-in sound replaces it.

**macOS / Windows?** Expected to work but not run: see Limitations.

**Why is the Korean demo audio non-commercial?** It was synthesised with Raon-Speech-9B, whose licence is
CC-BY-NC-4.0. The code is MIT; see License notes.

## Limitations

- **Linux only, verified.** Nothing was run on macOS or Windows. Their support rests on the configure strings of the
  bundled imageio-ffmpeg builds (`--enable-libass --enable-fontconfig`) and on unit tests of the OS font-folder scan
  and the Windows lock.
- **No real MCP host was attached.** All tests and demos used the official SDK client over stdio.
- **Footage was synthetic.** `caption_video` was measured on lavfi test patterns and the Game-of-Life clip above,
  not on phone footage (variable frame rate, HDR, edit lists). HDR input is converted to 8-bit without tone mapping.
- **Line widths are estimated** from character classes, not measured from the font; lines estimated too wide are
  scaled down. On the benchmarked scripts, rendered ink was never wider than the estimate (largest ratio 0.816).
- **The default rules are a small lexicon** with part-of-speech guards (precision above). They miss irony and
  context.
- **Editors do not keep ASS animation**, CapCut import and overlay alpha in editors were not tested, and Remotion
  text is about 1.4x larger than the libass render.
- **The SFX are procedural**: the variety-show idiom, not studio-library quality. Add your own with `sfx_dir`.
- **Script-only timing** (script + audio, no ASR) spreads sentences over detected speech, which is approximate.

## License notes

- Code: MIT, © 2026 Kwanghee Choi. SFX in `src/telop_mcp/sfx/`: CC0-1.0, generated by this repo's code.
- Demo media in `docs/`: the Korean narration is [KRAFTON Raon-Speech-9B](https://huggingface.co/KRAFTON/Raon-Speech-9B),
  default voice, **CC-BY-NC-4.0**, so `docs/demo_kr_comparison.*` and `docs/demo/kr_narration.flac` are for
  non-commercial use with credit to KRAFTON. The Japanese narration is
  [Qwen3-TTS-12Hz-1.7B-VoiceDesign](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign) (Apache-2.0).
  Backgrounds, BGM and the 16:9 footage are generated by this repo's code or ffmpeg. Glyphs in the media are drawn
  with SIL OFL fonts (Black Han Sans, Dela Gothic One) and Noto Sans CJK; no font files are committed.
  See [`docs/demo/README.md`](docs/demo/README.md).
- Fetched at your request: Black Han Sans, Do Hyeon, Dela Gothic One, M PLUS Rounded 1c, Mochiy Pop One (SIL OFL
  1.1, from github.com/google/fonts at a pinned commit, each with its `OFL.txt`).
- Installed by uv: `mcp` (MIT), `kiwipiepy` and its model (Apache-2.0), `fugashi` (MIT/BSD-3), `unidic-lite` (MIT
  package, UniDic data BSD), `numpy` (BSD). `imageio-ffmpeg` (macOS/Windows, or the `[ffmpeg]` extra) ships an ffmpeg
  binary that includes x264 (GPL); it is installed by pip, never committed here.
- Optional: `faster-whisper` / `ctranslate2` (MIT); Whisper weights from Hugging Face (`Systran/faster-whisper-*`,
  MIT); NVIDIA CUDA wheels under NVIDIA's licence.
- Remotion is **not** MIT: free for individuals and small companies, a company licence above that (remotion.dev/license).
  The component in `remotion/` is ours (MIT); installing Remotion is your choice.

## Development

```bash
uv sync --extra transcribe
uv run pytest -q                               # 63 tests: one per rule or bug, plus one stdio end-to-end test
uv run python scripts/bench_rules.py --baseline-rev f90e6d2   # rule precision/recall on the held-out set
uv run python scripts/bench_canvas.py static   # caption anchors on 9 canvases
uv run python -m telop_mcp.sfx_synth src/telop_mcp/sfx         # regenerate the CC0 SFX (deterministic)
```

Measurements behind this README: [`docs/features/`](docs/features). Changes: [`CHANGELOG.md`](CHANGELOG.md).
Contributing: [`CONTRIBUTING.md`](CONTRIBUTING.md).

---

## 한국어

**telop-mcp**는 한국어·일본어 예능 자막(텔롭)과 효과음 연출을 맡는 MCP 서버입니다. 호출하는 모델이 연출을 정하고,
telop-mcp가 내 컴퓨터에서 무료로 렌더링합니다. API 키도, 서버 안의 LLM 호출도 없습니다.

- **영상 하나, 호출 한 번.** `caption_video`에 클립 경로만 주면 로컬에서 받아쓰고(faster-whisper), 클립 크기 그대로
  (세로·정사각형, 가로 영상은 하단 3분의 1) 자막과 효과음을 입힙니다. 해상도, 프레임레이트(29.97 포함), 프레임 수가
  그대로 유지됩니다. 두 번째 호출부터는 받아쓰기를 재사용하므로, 모델이 `summary`를 읽고 `emphasis`로 다시 연출하면
  약 1초면 됩니다.
- **연출 규칙.** 반전어(근데 알고 보니·사실)는 빨갛게 튀고, 금액은 드럼롤 뒤에 딩과 함께 박히고, 실패어(망했다)는
  와장창과 함께 뒤집히고, 긴 침묵에는 `(정적)` 자막과 귀뚜라미 소리를 넣고 BGM을 낮춥니다. 한국어는 kiwipiepy 형태소로
  어절을 나눠 조사·어미 뒤에서만 줄을 바꾸고 숫자와 단위를 붙여 둡니다.
- **기본 규칙의 정확도.** 규칙을 고치기 전에 써 둔 한국어·일본어 문장 157개(평가용)에서, 채점 전에 고정한 규칙의 강조
  정밀도는 89.5%, 효과음 정밀도는 86.1%(0.1.0은 53.4%, 48.1%), 재현율은 88.7%로 그대로입니다. 문장과 규칙을 한
  사람이 만들었으므로 실제 방송 말투에 대한 수치는 아닙니다.
- **설치.** 먼저 `uvx --from "telop-mcp[transcribe] @ git+https://github.com/4kwang17/telop-mcp" telop-mcp doctor`를 한
  번 실행하세요(첫 설치는 여기서 53초, Claude Code의 서버 시작 제한은 30초). 그다음 `claude mcp add`. 예능 폰트(Black Han
  Sans 등, OFL)는 `telop-mcp fonts all`로 받습니다. 터미널에서는 `telop-mcp caption clip.mp4`.
- **한계.** Linux에서만 검증했고 macOS·Windows는 실행해 보지 않았습니다. 실제 Claude 앱에 연결해 시험하지 않았고(공식
  SDK 클라이언트로만 시험), Premiere·Resolve·CapCut은 ASS 애니메이션을 유지하지 않으니 입힌 MP4나 투명 오버레이를 쓰세요.
- 데모 한국어 음성은 KRAFTON Raon-Speech-9B 기본 목소리로 만들었습니다(CC-BY-NC-4.0, 비상업적 이용만 가능).

## 日本語

**telop-mcp** は韓国語・日本語のバラエティ風テロップと効果音演出を行う MCP サーバーです。演出は呼び出し側のモデルが決め、
telop-mcp が手元のマシンで無料でレンダリングします。API キーも、サーバー内の LLM 呼び出しもありません。

- **動画ひとつ、呼び出し一回。** `caption_video` にクリップのパスを渡すだけで、ローカルで文字起こし(faster-whisper)し、クリップの解像度のまま(縦・正方形、横長は画面下部)テロップと効果音を焼き込みます。解像度、フレームレート(29.97 も 30000/1001 のまま)、フレーム数は変わりません。2 回目以降は文字起こしを再利用するので、モデルが `summary` を読んで `emphasis` で演出し直しても約 1 秒です。
- **演出ルール。** 「実は・まさか・なんと」は色が変わって弾み、金額はドラムロールのあとチーンと叩きつけ、「普通でした」のようなオチはガシャーンと共に裏返り、長い間には「シーン…」と虫の声を入れて BGM を下げます。日本語は fugashi + UniDic で文節にまとめるので、助詞の前で改行しません。
- **既定ルールの精度。** ルールを変える前に用意した評価用の韓国語・日本語 157 文で、採点前に固定したルールの強調の適合率は 89.5%、効果音の適合率は 86.1%(0.1.0 は 53.4%、48.1%)、再現率は 88.7% のままです。文とルールは同じ一人が作ったので、実際の放送音声での数字ではありません。
- **導入。** まず `uvx --from "telop-mcp[transcribe] @ git+https://github.com/4kwang17/telop-mcp" telop-mcp doctor` を一度実行してください(初回インストールはここで 53 秒、Claude Code のサーバー起動待ちは 30 秒)。その後 `claude mcp add`。テロップ向けフォント(Dela Gothic One など、OFL)は `telop-mcp fonts all` で取得します。ターミナルからは `telop-mcp caption clip.mp4`。
- **制限。** 検証は Linux のみで、macOS・Windows では実行していません。実際の Claude アプリには接続しておらず(公式 SDK クライアントのみで試験)、Premiere・Resolve・CapCut は ASS のアニメーションを保持しないので、焼き込み MP4 か透過オーバーレイを使ってください。
- デモの日本語音声は Qwen3-TTS-12Hz-1.7B-VoiceDesign(Apache-2.0)でテキストから設計した声、韓国語音声は Raon-Speech-9B の標準ボイス(CC-BY-NC-4.0)です。
