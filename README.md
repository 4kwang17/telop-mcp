# telop-mcp

Korean and Japanese variety-show **telop** (emphasis captions) and **SFX auto-direction** as an MCP server.
Your model reads the transcript and decides what to stress. telop-mcp turns those decisions into animated `.ass`
captions, a timed SFX track, Remotion props and a CapCut-friendly bundle. When the model gives no direction,
built-in deterministic rules choose for it.

**Korean.** Left: plain sentence captions from Whisper. Right: telop-mcp. ([MP4 with sound](docs/demo_kr_comparison.mp4))

![Korean demo: plain Whisper captions vs telop](docs/demo_kr_comparison.gif)

**Japanese, same pipeline.** ([MP4 with sound](docs/demo_jp_comparison.mp4))

![Japanese demo: plain Whisper captions vs telop](docs/demo_jp_comparison.gif)

**What produced these:** one prompt to an MCP client. In the demo, [`scripts/make_demo.py`](scripts/make_demo.py)
played the client and made the same calls over stdio with the official MCP SDK:

> *"Caption kr_narration.wav as a Korean variety short. The script is in kr.txt. Add SFX and render a plain-vs-telop comparison."*

```text
transcribe_audio {"audio_path": "kr_narration.wav", "language": "ko"}            # faster-whisper medium, CUDA
plan_telop      {"transcript": "whisper.json", "script": "<kr.txt>", "audio_path": "kr_narration.wav"}
render_telop    {"plan": <plan>, "audio_path": "kr_narration.wav", "bgm_path": "bgm.wav", "comparison": true}
```

`plan_telop` returned this summary. Words in `[word:category+strength]` are emphasised; `s*` lines are SFX cues:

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

The four presets on the same moment: `kr-variety`, `kr-reaction`, `jp-variety`, `jp-anime-impact`:

![presets](docs/presets.jpg)

## Why

Most short-video caption tools come from English workflows: Whisper segments, every sentence in the same white text.
Korean and Japanese shorts hold viewers with something else. A twist word turns red and bounces, a price slams in
with a ding, and an awkward pause gets crickets plus a `(정적)` / `シーン…` card. telop-mcp does that direction
from a transcript. Your MCP client's model can override any of its choices.

## What it does

- **Inputs.** faster-whisper or whisperX JSON with word timestamps, SRT, WebVTT (inline word timestamps are used),
  a plain script with audio (timed by silence detection), or a script alone (timed by reading rate). With the
  `[transcribe]` extra it runs faster-whisper locally.
- **Script alignment.** When you pass both a transcript and the script, the script's text and punctuation replace
  the ASR text, and the ASR timing is kept. In the demo, Whisper dropped every `!` and wrote `1등`/`20억원`. The
  script brought back `일등 당첨!` and `이십억 원!`, and the `!` marks feed the emphasis rules.
- **Speech-aware timing.** Each word is trimmed to the speech it overlaps, using ffmpeg `silencedetect`. Whisper
  tends to stretch the last word of a segment into the next pause; trimming it exposes the silence.
- **Language analysis.** Korean is split into eojeol and tagged with kiwipiepy morphemes. Japanese is split into
  bunsetsu built from fugashi + unidic-lite tokens.
- **Emphasis rules** (regex lexicons plus POS, all listed by `list_styles`):

  | category | examples | default style (kr-variety) | default SFX |
  |---|---|---|---|
  | twist | 근데, 사실, 알고 보니 / 実は, まさか, なんと | red, bounce | scratch (KR) / ズーン (JP) |
  | exclaim | 대박, 미쳤다, 헐 / ヤバい, マジ, すごい | pink, bounce + wiggle | 띠용 boing (ドドン in jp-anime-impact) |
  | number | 20억 원, 1등 / 三千円 (money is strength 3) | red, slam + white flash | ding; drum roll before a big reveal |
  | failure | 망했다, 실패 / 終わった, 普通 | pale blue, flips down | 와장창 crash |
  | success | 당첨, 합격 / 優勝, 最高 | mint, pop + flash | キラキラ sparkle |
  | laugh | ㅋㅋㅋ, 하하 / www, 笑 | lime, wiggle | pop |
  | elongation | 진짜아아, すごーい, !!! | orange, stretch | whoosh |
  | question / shout | sentence ends in ? / ! | tilt / bounce | pop / none |
  | long pause (≥1.2 s) | | `(정적)` / `シーン…` card | crickets + BGM duck |

- **9:16 line breaking.** A dynamic program over word units chooses break points. Lines may break after
  particles, endings and punctuation. A determiner or adnominal ending stays with its noun, a number stays with
  its counter (`이십억 원`), and a Japanese particle stays with its word. Emphasised words count at their larger
  size when line width is measured.
- **Two-step API.** `plan_telop` returns an editable plan JSON: cards, lines, word tokens with emphasis and the
  concrete style of each word, SFX cues with reasons, and duck windows. `render_telop` renders whatever plan it is
  given.
- **Outputs.**
  - `telop.ass`: layered double outlines, `\t` scale bounces, pop-in `\move`, colour flashes, wiggle, 3D flip, glow.
  - `sfx.wav` and `cues.json`.
  - `remotion/timeline.json` with its assets, for the bundled Remotion component.
  - `capcut/` (see the CapCut section).
  - Optional `preview.mp4`: libass burn-in plus a mix of narration, SFX and BGM. The BGM is sidechain-ducked
    under the voice and dropped during silences.
  - Optional `comparison.mp4`: plain captions next to the telop.
  - Optional transparent overlay (`.webm` with VP9 alpha, or ProRes 4444 `.mov`).
- **SFX library.** 12 sounds synthesised by [`sfx_synth.py`](src/telop_mcp/sfx_synth.py) with numpy and released
  under **CC0**: boing (띠용), whoosh, pop, ding, crash (와장창), scratch, crickets (정적), dodon (ドドン taiko),
  zun (ズーン low drop), sparkle (キラキラ), drumroll, dundun (뚜둥). Pass `sfx_dir` to add your own sounds;
  a file named like a built-in sound replaces it.

No network calls, no paid APIs and no LLM calls happen inside the server. Your MCP client's model does the
judging.

## Quickstart

Requirements:

- Python 3.12 or 3.13. `uv` handles this for you.
- `ffmpeg` built with libass (most distro builds are).
- fontconfig and a CJK font. Noto Sans CJK works. Better fonts are listed under Fonts below.

Run the server directly from GitHub:

```bash
uvx --from git+https://github.com/4kwang17/telop-mcp telop-mcp
# with local transcription (faster-whisper):
uvx --from "telop-mcp[transcribe] @ git+https://github.com/4kwang17/telop-mcp" telop-mcp
# NVIDIA GPU transcription on Linux (pulls the CUDA 12 cuBLAS/cuDNN wheels):
uvx --from "telop-mcp[cuda] @ git+https://github.com/4kwang17/telop-mcp" telop-mcp
```

**Claude Code**

```bash
claude mcp add telop -- uvx --from "telop-mcp[transcribe] @ git+https://github.com/4kwang17/telop-mcp" telop-mcp
```

**Claude Desktop** (`claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "telop": {
      "command": "uvx",
      "args": ["--from", "telop-mcp[transcribe] @ git+https://github.com/4kwang17/telop-mcp", "telop-mcp"]
    }
  }
}
```

Optional environment variable: `TELOP_GPU_LOCK=/path/to/gpu.lock` makes CUDA transcription hold an exclusive `flock`
on that file. Use it when other GPU jobs share the card.

## Tools

| tool | what it does | returns |
|---|---|---|
| `plan_telop` | transcript / script / audio → plan. Takes `emphasis` hints (word, category, strength, colours, scale, animations, sfx), `sfx_cues`, `keywords`, `disable_rules`, `emphasis_density`, `sfx_density`, `style_overrides`, canvas size, line limits, pre-roll | `plan`, `plan_path`, `summary`, `stats` |
| `render_telop` | plan → `telop.ass`, `sfx.wav`, `cues.json`, `remotion/`, `capcut/`; optional `preview.mp4`, `comparison.mp4`, overlay; background `auto` / `plain:#hex` / image or video path; optional BGM with ducking | file paths, font used, ffprobe metadata |
| `preview_frames` | stills from a render | MCP image content + PNG paths |
| `list_styles` | presets (with the font actually found on this machine), categories, rule lexicons, animations, SFX library | JSON |
| `transcribe_audio` | local faster-whisper with word timestamps; tries CUDA, falls back to CPU | faster-whisper JSON path, text |

### Directing the plan

```json
plan_telop {
  "transcript": "whisper.json",
  "script": "근데 이거 진짜 맛있다!",
  "emphasis": [
    {"text": "근데", "category": "none"},
    {"text": "맛있다", "category": "success", "strength": 3, "fill": "#00FFAA", "anim": ["slam", "flash"], "sfx": "dodon"}
  ],
  "sfx_cues": [{"sfx": "whoosh", "at_text": "이거", "offset": -0.2}],
  "style_overrides": {"font_size": 110, "categories": {"number": {"fill": "#00E5FF"}}}
}
```

You can also edit the returned plan directly before calling `render_telop`: change a card's text or time, a word's
`style`, or the `sfx_cues` and `ducks`.

## Exports

**ASS.** Plays in mpv/VLC and in Aegisub. ffmpeg can burn it in: `ffmpeg -i in.mp4 -vf subtitles=telop.ass out.mp4`.
Editors that import ASS without libass may drop the animations.

**Remotion.** [`remotion/`](remotion) contains a small component that plays `timeline.json`, with the same keyframes
as the ASS. To use it:

```bash
cd remotion && npm install
npx remotion render src/index.ts Telop out.mp4 \
  --props=<render dir>/remotion/timeline.json --public-dir=<render dir>/remotion
# Remotion downloads its own headless Chrome; to use an installed one add --browser-executable=/usr/bin/google-chrome
```

The text is not the same size as in the ASS render. libass sizes a font by its line height, while CSS sizes it by
its em. With Noto Sans CJK, the Remotion text is therefore about 1.4× larger. Lines that are estimated to be too wide
are shrunk by the same factor in both. The CSS-stroke edges are also a little heavier.

**CapCut.** Recent CapCut desktop and JianYing builds save their own `draft_content.json` in a non-plaintext
(encrypted) form. The draft schema also changes between releases, as documented by
[pyJianYingDraft](https://github.com/GuanYixuan/pyJianYingDraft) and [pyCapCut](https://github.com/GuanYixuan/pyCapCut).
pyCapCut reports that CapCut 8.2–9.5 still opens plaintext drafts it generates. We could not test CapCut here, so
telop-mcp does **not** write a draft. It writes `capcut/` instead:

- `telop.srt`: one cue per card, for *Text → Local captions → Import*.
- `sfx.wav`: the full, already-timed SFX track. Drop it at 00:00.
- `cues.csv` and `sfx/`: every cue and its sound file, for placing sounds by hand.
- With `overlay="prores"` or `"webm"`: the fully animated telop on a transparent background.

## Fonts

No fonts are bundled. Each preset uses the first family installed from its list. If none of them is present, it
falls back to **Noto Sans CJK**, which is what the demo above used. These free fonts (SIL OFL) give a stronger
variety look. Install them from Google Fonts, or pass a folder as `fonts_dir`:

- Korean: [Black Han Sans](https://fonts.google.com/specimen/Black+Han+Sans), [Do Hyeon](https://fonts.google.com/specimen/Do+Hyeon)
- Japanese: [Dela Gothic One](https://fonts.google.com/specimen/Dela+Gothic+One), [M PLUS Rounded 1c](https://fonts.google.com/specimen/M+PLUS+Rounded+1c), [Mochiy Pop One](https://fonts.google.com/specimen/Mochiy+Pop+One)

## Limitations

- The rules are lexicon and POS heuristics. They catch the common markers and miss irony and context; that part is
  the calling model's job, through `emphasis` hints.
- Line width is estimated from character classes, not measured from the font. An unusual font can make a line
  wider or narrower than planned. libass does not wrap lines on its own here (WrapStyle 2), and lines that are
  estimated to be too wide are scaled down.
- When only a script and audio are given, sentence timing is spread over the detected speech regions, which is
  approximate. Word timestamps from an ASR give much better timing.
- Japanese ASR words are often single characters. Pass the script so the captions get real text and punctuation.
- Transcription was verified with `Systran/faster-whisper-medium` on CUDA (RTX 5070, through the `[cuda]` wheels)
  and on CPU. Other models, including kotoba-whisper-v2.0-faster for Japanese, should work as faster-whisper models
  but were not tested.
- Remotion output was checked with `remotion still` and one full `remotion render` of an 8.6 s Japanese clip
  (video plus audio). It was not compared frame by frame with the ASS render. CapCut import was not tested. Overlay
  alpha was checked with ffmpeg compositing only.
- The SFX are procedural. They give the variety-show idiom, not studio-library quality. Add your own with `sfx_dir`.

## License notes

- Code: MIT, © 2026 Kwanghee Choi. SFX in `src/telop_mcp/sfx/`: CC0-1.0 (generated by our own code).
- Demo media in `docs/`:
  - The Korean narration was synthesised with [KRAFTON Raon-Speech-9B](https://huggingface.co/KRAFTON/Raon-Speech-9B),
    default voice (no reference audio). The model is licensed **CC-BY-NC-4.0**, so `docs/demo_kr_comparison.*` is
    for non-commercial use with credit to KRAFTON.
  - The Japanese narration was synthesised with [Qwen3-TTS-12Hz-1.7B-VoiceDesign](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign)
    (Apache-2.0), using a voice designed from a text prompt.
  - The background and the demo BGM ([`scripts/demo_bgm.py`](scripts/demo_bgm.py)) are generated by this repo's
    code.
- Runtime dependencies installed by uv: `mcp` (MIT), `kiwipiepy` and its model (Apache-2.0), `fugashi`
  (MIT/BSD-3), `unidic-lite` (MIT package; UniDic data under BSD), `numpy` (BSD).
- Optional: `faster-whisper` and `ctranslate2` (MIT). Whisper weights are downloaded from Hugging Face on first use
  (`Systran/faster-whisper-*`, MIT). NVIDIA CUDA wheels are under NVIDIA's license.
- Remotion is **not** MIT. It has its own license: free for individuals and small companies, with a company license
  required above that size (see remotion.dev/license). The component in `remotion/` is ours (MIT). Installing
  Remotion is your choice.

## Development

```bash
uv sync --extra transcribe
uv run pytest                       # rule tests + one stdio end-to-end test (renders a short preview)
uv run python -m telop_mcp.sfx_synth src/telop_mcp/sfx   # regenerate the CC0 SFX (deterministic)
```

---

## 한국어

**telop-mcp**는 한국어/일본어 예능 자막(텔롭)과 효과음 연출을 맡는 MCP 서버입니다. Whisper 자막은 모든 문장을 같은 흰 글씨로 보여 줍니다. telop-mcp는 반전어(근데·사실·알고 보니), 감탄어(대박·미쳤다), 숫자·금액, 실패어(망했다), 웃음(ㅋㅋ)을 찾아 단어마다 색, 크기, 바운스, 흔들림, 플래시를 줍니다. 효과음도 문맥에 맞춥니다: 반전에는 스크래치, 놀람에는 띠용, 숫자에는 딩과 드럼롤, 실패에는 와장창. 긴 침묵에는 귀뚜라미 소리와 `(정적)` 자막을 넣고 BGM을 줄입니다.

- 흐름: `plan_telop`가 수정 가능한 계획 JSON을 돌려줍니다. 호출하는 모델이 강조어, 색, 효과음을 고친 뒤 `render_telop`를 부릅니다.
- 출력: `.ass` 자막, 효과음 트랙 WAV와 큐 목록, Remotion 타임라인 JSON, CapCut용 번들(SRT·효과음·CSV), 미리보기 MP4, 일반 자막과 나란히 놓은 비교 영상.
- 대본을 함께 주면 Whisper가 빠뜨린 느낌표·물음표를 되살리고 잘못 들은 단어를 고칩니다. 타이밍은 Whisper 것을 그대로 씁니다.
- 효과음 12종은 numpy로 직접 합성했고 CC0입니다. 폰트는 저장소에 넣지 않았습니다. Black Han Sans나 Do Hyeon(OFL)을 설치하면 더 예능답게 보입니다.
- CapCut 데스크톱의 최신 드래프트는 암호화되어 저장되므로 드래프트 대신 가져오기용 번들을 만듭니다.
- 데모 한국어 음성은 KRAFTON Raon-Speech-9B의 기본 목소리로 만들었습니다(CC-BY-NC-4.0, 비상업적 이용만 가능).

## 日本語

**telop-mcp** は韓国語・日本語のバラエティ風テロップと効果音演出を行う MCP サーバーです。Whisper の字幕は全文が同じ白文字になります。telop-mcp は「実は・まさか・なんと」などの転換語、「ヤバい・マジ」などのリアクション語、金額や数字、「普通・失敗」のような落ちの言葉を見つけ、単語ごとに色・拡大・バウンス・揺れ・フラッシュを付けます。効果音も文脈に合わせて付けます: 転換にはズーン、驚きにはビヨーン、数字にはチーンとドラムロール、失敗にはガシャーン。長い間には虫の声と「シーン…」テロップを入れ、BGM を下げます。

- 流れ: `plan_telop` が編集できるプラン JSON を返します。呼び出し側のモデルが強調語や色、効果音を調整してから `render_telop` を呼びます。
- 出力: `.ass`(二重縁取り、`\t` アニメーション)、効果音 WAV とキュー一覧、Remotion 用 JSON、CapCut 向けバンドル、プレビュー MP4、通常字幕との比較動画。
- 日本語は fugashi + unidic-lite で文節にまとめるので、助詞の前で改行しません。
- 効果音 12 種は numpy で合成したもので、CC0 です。フォントは同梱していません。Dela Gothic One や M PLUS Rounded 1c(OFL)を入れるとよりテロップらしくなります。
- デモの日本語音声は Qwen3-TTS-12Hz-1.7B-VoiceDesign(Apache-2.0)でテキストから設計した声で、韓国語音声は Raon-Speech-9B の標準ボイス(CC-BY-NC-4.0)で作りました。
