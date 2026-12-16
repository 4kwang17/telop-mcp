# Works first try: the requested font applies, any ffmpeg, a pre-warm step

> **Merged into `main` for 0.2.0 (2026-12-17).** The numbers below were measured on the feature branch before the merge. After the merge the integrator re-ran the full suite (62 tests) and the README hero check (identical `telop.ass`, summaries and decoded video streams versus `f90e6d2`); see `CHANGELOG.md`.
>
> Since the merge, `caption_video` and `transcribe_audio` also carry `openWorldHint: true`, because their first transcription downloads the Whisper model.

![Config c, fonts_dir holding Black Han Sans. Top: f90e6d2 ignores the folder and draws Noto Sans CJK KR Black. Bottom: this branch draws Black Han Sans.](first-try-fonts-ffmpeg.png)

*Both frames come from the same `render_telop` call: `fonts_dir` = a folder holding only Black Han Sans, the system
ffmpeg, an empty telop font cache. They are crops at t = 4.689 s of the bench's `preview.mp4`, configuration c below.
Top: f90e6d2. Bottom: this branch.*

All numbers below were measured on one Linux machine (Ubuntu, ffmpeg 8.0.1-3ubuntu2, 20 cores, Python 3.12/3.13)
on 2026-12-17. macOS and Windows were **not run**. See "macOS and Windows" for what does back them.

## What a user gets

- **The font you ask for is the font that renders.** `font` and `fonts_dir` used to be ignored whenever fontconfig
  already knew a font in the preset's stack. Fonts are now looked up in this order:
  1. `fonts_dir`;
  2. the telop font cache;
  3. fontconfig;
  4. only when fontconfig reports nothing (no `fc-list`), the OS font folders.

  Files are matched by the names stored inside them: the sfnt `name` table, which libass matches too. The chosen file
  is then linked into `<output>/telop_fonts` and passed to libass as a **relative** `fontsdir`.
  - A font name found nowhere gives a warning that names it.
  - When telop found the file itself (`fonts_dir`, cache or OS folder), characters it has no glyph for are listed in
    `font.missing_glyphs` and in a warning.
- **Any ffmpeg works for decoding, and the burn-in finds one with libass.** telop uses, in order: `TELOP_FFMPEG`, the
  PATH ffmpeg if its `-filters` list has `subtitles`, then the static build from imageio-ffmpeg. imageio-ffmpeg is a
  default dependency on macOS and Windows and the `[ffmpeg]` extra on Linux. Without ffprobe, media info comes from the
  `ffmpeg -i` header.
- **Errors say how to fix them.** With no usable ffmpeg, the error message gives a one-line install command for each
  OS.
- **`telop-mcp doctor`** shows:
  - the ffmpeg in use, where it came from, and whether it has libass;
  - whether ffprobe and fontconfig are present;
  - the font each preset resolves to;
  - whether transcription will run on CUDA or the CPU.

  It then renders a 3 s Korean self-test, checks that caption pixels are visible, and asks libass which font files it
  really opened for Korean and Japanese. It prints the clip's path. Exit status is 0 when captions render; otherwise it
  is 1 and the `FAIL:` line names the fix.
- **`telop-mcp fonts [ko|ja|all]` and the `fetch_fonts` tool** download the five SIL OFL display fonts the presets name.
  Each comes with its OFL.txt, from google/fonts at a pinned commit, sha256-checked, into the user cache. A second call
  downloads nothing. Rendering never downloads.
- **Windows-safe details.**
  - `transcribe` no longer imports `fcntl` unconditionally. Windows locks with `msvcrt`.
  - No absolute path, drive colon or backslash ever enters a filtergraph.
  - Child processes' output is decoded as UTF-8.
- **OS CJK fonts as a last resort.** The KR stack now ends with Apple SD Gothic Neo and Malgun Gothic. The JP stack
  ends with Hiragino Sans, Hiragino Kaku Gothic ProN, Yu Gothic and Meiryo. All come after the Noto entries, so Linux
  output is unchanged (see the hero check below).

Additive API changes:
- `render_telop`'s `font` gains `source` (`fonts_dir`, `cache`, `system`, `os_folder` or null) and `file`.
- `list_styles` gains `font_source` per preset, plus a `fonts_hint` when display fonts are missing.
- There is a new tool, `fetch_fonts` (`openWorldHint: true`).

## Claim, baseline, result

**Falsifiable claim.** On Linux, captions are visible and drawn in the requested display font in 5 of 5 toolchain
configurations, against 1 of 5 on f90e6d2.

**Configurations** (`scripts/bench_toolchain.py`). Each one starts a fresh stdio server with the official MCP SDK
client and calls `plan_telop` (Korean transcript, script and narration WAV, `kr-variety`), then `render_telop`
(`background: plain:#202020`, `preview: true`).

| | setup |
|---|---|
| a | the system ffmpeg, ffprobe and fontconfig; an empty font cache (the no-change reference) |
| b | no ffmpeg or ffprobe on PATH (the bundled imageio-ffmpeg); an empty fontconfig config; fetched fonts in the cache |
| c | the system ffmpeg; an empty cache; `fonts_dir` = a folder holding only Black Han Sans |
| d | a fake `ffmpeg` first on PATH that lacks the `subtitles` filter (like Homebrew's core formula); fetched fonts |
| e | no `fc-list` on PATH (ffmpeg and ffprobe only); fetched fonts |

**Pass criteria.**
- b-e: the ASS `Telop` style names Black Han Sans, **and** libass's own fontselect log shows it opened a Black Han Sans
  file. The log comes from re-running the same ffmpeg binary on the output ASS. In addition, there are no glyph-fallback
  failures, and the mean |frame - background| inside the caption box the plan predicts is > 10.
- a: visible, plus `telop.ass` and the decoded frame are md5-identical to f90e6d2's configuration a.

**Commands.** The work folder is a scratch dir, and the fonts come from `telop-mcp fonts all`:

```
.venv/bin/python scripts/bench_toolchain.py --fonts <cache> --work <work> --server-python <f90e6d2 venv>/bin/python \
    --label f90e6d2 --transcript demo/kr/whisper.json --script demo/kr.txt --audio demo/kr_narration.wav
.venv/bin/python scripts/bench_toolchain.py ... --server-python .venv/bin/python --label final \
    --reference <work>/report-f90e6d2.json
.venv/bin/python scripts/bench_toolchain.py ... --label final-offline --offline --configs b   # bwrap --unshare-net
```

**Result** (re-run 2026-12-17 on 62f327b; later commits change only the `fetch_fonts` description and docs. The reports
are kept outside the repo because they hold machine paths):

| | f90e6d2 | this branch |
|---|---|---|
| a | PASS (Noto Sans CJK KR Black, the reference) | PASS, `telop.ass` and frame md5-identical to f90e6d2 |
| b | FAIL: `plan_telop` raised `FileNotFoundError: 'ffprobe'` | PASS: Black Han Sans, libass opened `BlackHanSans-Regular` |
| c | FAIL: the ASS names Noto Sans CJK KR Black and `fonts_dir` is ignored | PASS: Black Han Sans from `fonts_dir` |
| d | FAIL: `No such filter: 'subtitles'` | PASS: it falls back to imageio-ffmpeg; Black Han Sans |
| e | FAIL: the ASS names Black Han Sans but libass substituted `NotoSans-Regular.ttf` and `NotoSansCJK-Regular.ttc` | PASS: Black Han Sans from the cache |
| | **1/5** (bench wall 42.0 s) | **5/5** (bench wall 23.5 s) |

- **Offline.** Configuration b under `bwrap --unshare-net` passes (1/1). The same bwrap sandbox fails `urlopen` with
  a name-resolution error, so the network really was cut. Render never downloads.
- **Caption visibility.** Box difference: 33.4 for b-e, 35.9 for a (threshold 10).
- **Speed.** Render took 2.5-2.9 s per configuration for the 16.84 s preview.
- **Reproducibility.** The previous run of this branch, archived before the out-of-memory event, gave the same 1/5 and
  5/5.

**New on this pass:** the OS-folder path (no fc-list and an **empty** cache) was checked with a real render. `telop-mcp
doctor` with PATH = ffmpeg and ffprobe only reported:
- `fc-list not found (fine: telop reads the OS font folders instead: 369 font files in /usr/share/fonts, ...)`;
- every preset resolved to Noto Sans CJK KR/JP Black from `os_folder`;
- libass opened `NotoSansCJKkr-Black` and `NotoSansCJKjp-Black` through the staged link (exit 0, 3.08 s).

On f90e6d2, the same setup names Black Han Sans, which is not installed (`styles.resolve_font` returns
`('Black Han Sans', False)`).

## No harm to the core

The README hero runs through the SDK stdio client (`plan_telop` on the KR demo transcript, script and narration, then
`render_telop` with `comparison: true` and the BGM). It uses an **empty** telop font cache and the system ffmpeg. The
inputs are the archived demo inputs.

| | f90e6d2 | this branch |
|---|---|---|
| telop.ass | 1faa34fcda1582b31479d32ea22d9b17 | identical |
| plain.ass, telop_labeled.ass, summary.txt | c923dbbf..., 0cfada23..., df5b6f39... | identical |
| plan.json | d7f8d2e13ca72701ac030fd12e4a017f | identical |
| preview.mp4 | a0f43c54a7aed5249639079e2d442a90 | identical |
| comparison.mp4 | 792b8531b2a3ce9cbaae14d3ead2a309 | identical |
| 3 preview frames + 3 comparison frames (t = 4.6, 7.7, 11.8 s) | raw-RGB md5 | 6/6 identical |
| plan / render wall time | 1.40 s / 6.48 s | 1.18 s / 6.18 s |
| `uv run pytest -q` | 16 passed in 6.76 s | 26 passed in 6.69 s (full suite, run once at the end) |

- **Fonts.** The OS font names were appended to the stacks before this check. They change nothing on Linux, because
  fontconfig finds a Noto entry first.
- **Timing.** The wall times are single runs. Earlier runs of the same hero ranged from 12.7 s to 59.3 s under load,
  with identical md5s, so they show no speed-up or slow-down, only no regression.

## Cold start and the pre-warm step

Claude Code gives an MCP server 30 s to start (`MCP_TIMEOUT`, "Timeout in milliseconds for MCP server startup
(default: 30000, or 30 seconds)", code.claude.com/docs/en/env-vars, read 2026-12-17). A cold `uvx` must download and
build the environment before the server can answer.

The setup for these measurements:
- a clean `git clone` of this branch (62f327b);
- `uvx --from git+file://<clone>`;
- a fresh `UV_CACHE_DIR` on the scratch disk, deleted afterwards;
- the uv-managed CPython 3.13.18, already installed (uv keeps interpreters outside the cache, so a machine without a
  suitable Python downloads one more).

On Linux, imageio-ffmpeg is excluded by its platform marker, so it is not downloaded.

| measurement | result |
|---|---|
| cold `uvx ... telop-mcp doctor` (install, then the doctor) | **28.29 s** wall, max RSS 706 MB; the doctor's own part 2.4 s |
| cold first connect: spawning `uvx ... telop-mcp` until MCP `initialize` returns (2nd fresh cache) | **23.94 s** |
| cache size after the cold install | **1,474 MB** (`sdists-v10` 879 MB, `archive-v0` 517 MB) |
| warm `uvx ... telop-mcp --version` | 0.46 / 0.43 / 0.43 s |
| warm spawn until `initialize` | 0.42 / 0.37 / 0.38 s |
| warm `uvx ... telop-mcp doctor` | 2.81 / 2.65 s |
| the scout's earlier cold `uvx --from git+https://github.com/... telop-mcp --version` | 174.8 s, 1.4 GB cache, 1.32 s warm |

**Why 24-28 s here but 174.8 s before.**
- Most of the install is downloading two dependencies that ship only as sdists: kiwipiepy-model 0.26.0 (98,317,614 B)
  and unidic-lite 1.0.8 (47,356,746 B). They are built locally.
- Today, curl fetched them in 11.8 s and 5.4 s (about 8.5 MB/s). The scout measured 43.6 s and 19.4 s for the same
  files (about 2.3 MB/s).
- So the cold start is network-bound. At today's speed the first connect fits under 30 s with about 6 s to spare. At
  the scout's speed it did not.
- This is a difference in conditions, not a fix: the install itself did not get smaller.

**Pre-warm.** After one `telop-mcp doctor` run, the server answers `initialize` in about 0.4 s.

**imageio-ffmpeg wheel sizes**, 0.8.2 on PyPI, uploaded 2026-11-27: the extra download that a macOS or Windows default
install, or the Linux `[ffmpeg]` extra, adds. Their cold start was not measured.

| wheel | size | ffmpeg binary inside |
|---|---|---|
| macosx_12_0_arm64 | 22.6 MB | 52.1 MB |
| macosx_10_13_x86_64 | 27.0 MB | 80.8 MB |
| win_amd64 | 38.9 MB | 105.4 MB |
| win_arm64 / win32 | 37.5 MB / 19.7 MB | (not inspected) |
| manylinux_2_28_x86_64 / aarch64 | 68.0 MB / 61.0 MB | (the x86_64 one was run in configuration b) |

Also verified: `uvx --from "telop-mcp[ffmpeg] @ git+file://<clone>" telop-mcp doctor` (the command the install hint
prints) works on a PATH with no ffmpeg or ffprobe:
- it uses the bundled `n9.0.2-17-g2a571b6068-20260930`;
- libass opened Black Han Sans and Dela Gothic One from the cache;
- exit 0, 2.92 s warm.

`uvx` needs `git` on PATH for `git+` URLs. Without it, uv stops with "Git executable not found".

### Suggested README text (for the integrator)

> **Before adding it to a client, run the doctor once.** The first run downloads and builds the environment. Two
> dictionary packages alone are 146 MB. That took 24-28 s on a fast line here and 175 s on a slower one, and Claude
> Code gives a server only 30 s to start.
>
> ```
> uvx --from git+https://github.com/4kwang17/telop-mcp telop-mcp doctor
> ```
>
> The doctor checks ffmpeg/libass and fonts, renders a 3 s self-test clip, prints its path, and ends with `OK` or a
> one-line fix. After that the server starts in about 0.4 s. Then run `claude mcp add ...` as below. If you skip this
> step, start Claude Code with a longer startup timeout instead: `MCP_TIMEOUT=300000 claude`. `uvx` needs `git`.
>
> **Optional display fonts:** `uvx --from git+https://github.com/4kwang17/telop-mcp telop-mcp fonts all` downloads
> Black Han Sans, Do Hyeon, Dela Gothic One, M PLUS Rounded 1c ExtraBold and Mochiy Pop One. That is 13.2 MB of SIL
> OFL fonts with their licences, into your user cache. You can also ask the model to call `fetch_fonts`. Without them,
> the presets use Noto Sans CJK (Linux) or the OS's own CJK fonts.
>
> **No ffmpeg with libass?** Homebrew's `ffmpeg` formula has none (use `brew install ffmpeg-full`). Alternatively, add
> the bundled build: `uvx --from 'telop-mcp[ffmpeg] @ git+https://github.com/4kwang17/telop-mcp' telop-mcp`. On
> macOS and Windows it is installed by default.

## `telop-mcp fonts all`

Run with `TELOP_FONT_CACHE=<fresh scratch dir>`, so the user's real cache stayed untouched:

| | result |
|---|---|
| first run | 5 fonts + 5 OFL.txt, **13,201,148 bytes** (fonts 13,179,236 B, licences 21,912 B), 9.28 s inside, 9.73 s wall |
| second run | `cached` for all 5, 0 bytes, 0.01 s inside, **0.41 s wall** (process start-up) |
| sha256 | 5/5 fonts and 5/5 OFL.txt match the pinned hashes (rechecked independently with hashlib) |
| layout | `<cache>/<family>/<Font>.ttf` with `OFL.txt` next to each font |
| repo | `git status --porcelain` identical before and after; nothing is written into the checkout |
| MCP | `tools/list` from the SDK client: `fetch_fonts` has `openWorldHint: true`, the only tool with it on the branch (see the note at the top) |

A checksum mismatch writes nothing: see `test_fetch_rejects_checksum_mismatch`.

## `telop-mcp doctor`

| case | result |
|---|---|
| warm, system ffmpeg, empty font cache | exit 0, 2.90 s / 2.96 s; prints `self-test ... -> <out>/preview.mp4`, then `OK` |
| cold via `uvx` (fresh cache) | 28.29 s including the install (see above) |
| a no-libass `ffmpeg` on PATH (a fake one), `IMAGEIO_FFMPEG_EXE` pointing nowhere | **exit 1** in 0.48 s; `FAIL: the ffmpeg on PATH (...) has no libass 'subtitles' filter ... Fix: Linux: sudo apt install ffmpeg ...; macOS: brew install ffmpeg-full ...; Windows: winget install Gyan.FFmpeg; or any OS: ... [ffmpeg] extra ...` |
| no ffmpeg at all | **exit 1**; `FAIL: ffmpeg was not found (not on PATH, no bundled build). Fix: ...` |
| no fc-list, empty cache | exit 0; Noto Sans CJK from `os_folder`, staged as a symlink, opened by libass |

## macOS and Windows: what backs them

Nothing was run on macOS or Windows. The support rests only on the following.

1. **The bundled binaries are configured for captions.** The configure strings read from the binaries inside the
   PyPI wheels; the wheels were downloaded and sha256-checked against PyPI, and not executed:
   - macosx_12_0_arm64: `--enable-gpl --enable-libx264 --enable-libvpx --enable-libass --enable-libfreetype
     --enable-fontconfig --enable-libharfbuzz`
   - macosx_10_13_x86_64: `--enable-fontconfig --enable-gpl --enable-libass --enable-libfreetype --enable-libharfbuzz
     --enable-libvpx --enable-libx264 --enable-libxml2 --enable-version3`
   - win_amd64: `--enable-gpl --enable-version3 --disable-w32threads --disable-autodetect --enable-fontconfig
     --enable-libxml2 --enable-libx264 --enable-libvpx --enable-libass --enable-libfreetype --enable-libfribidi
     --enable-libharfbuzz`
   - Linux x86_64 (`-buildconf`, executed): `--enable-gpl --enable-version3 --enable-fontconfig --enable-libharfbuzz
     --enable-libfreetype --enable-libfribidi --enable-libass --enable-libx264`
2. **Homebrew.** formulae.brew.sh, read 2026-12-17: `ffmpeg` 9.1 has 11 dependencies and neither libass nor
   fontconfig; `ffmpeg-full` 9.1 has 47, including both. This is why the install hint names `ffmpeg-full`, and why
   macOS gets imageio-ffmpeg by default.
3. **Unit tests that run anywhere** (`tests/test_toolchain.py`, no font files from disk and no network):
   - `test_os_font_dir_found_without_fc_list`: an in-memory sfnt named Malgun Gothic in a `TELOP_OS_FONT_DIRS` folder,
     with no fc-list on PATH, is chosen for `kr-variety` (`os_folder`, no missing Hangul) and staged.
   - `test_filtergraph_has_no_absolute_fontsdir`: with a fonts folder named `C:\Users\me\fonts` and an output folder
     named `D:\out`, all three `subtitles=` filters (preview and both halves of the comparison) carry only
     `filename=...:fontsdir=telop_fonts`. On f90e6d2 they carried `fontsdir='<absolute path>'`.
   - `test_transcribe_imports_without_fcntl`: with `sys.modules['fcntl'] = None`, `telop_mcp.transcribe` imports and
     `_gpu_lock` runs. On f90e6d2: `ImportError: import of fcntl halted`.

Still unverified on those systems:
- the OS-folder face names (Hiragino and Yu Gothic face naming differs between OS versions);
- whether the static fontconfig inside the bundled binary finds any system font for glyph fallback;
- the `msvcrt` lock;
- `CREATE_NO_WINDOW`;
- path handling with a real drive letter.

Staging an OS font falls back to a symlink and then to a copy. On Linux that avoided copying the 19.6 MB
`NotoSansCJK-Black.ttc` into every output folder (Linux refuses hard links to root-owned files). On macOS and Windows
this is untested.

## Licences

- **imageio-ffmpeg.** The Python wrapper is BSD-2-Clause. The ffmpeg binary it ships is built with `--enable-gpl
  --enable-libx264`, so that binary is GPL. pip or uv install it from PyPI on the user's machine (a default dependency
  on macOS and Windows, the opt-in `[ffmpeg]` extra on Linux). This repository never commits or redistributes it;
  telop-mcp only runs it as a separate process.
- **Fonts.** Black Han Sans, Do Hyeon, Dela Gothic One, M PLUS Rounded 1c ExtraBold and Mochiy Pop One are SIL OFL 1.1.
  `fetch_fonts` and `telop-mcp fonts` fetch them, with their OFL.txt, into the user cache (`TELOP_FONT_CACHE`, else the
  OS cache dir + `telop-mcp/fonts`). They are never committed. The image at the top of this page shows rendered pixels
  of Noto Sans CJK and Black Han Sans, both OFL.

## What is not new

- **Bundling ffmpeg through a pip wheel.** imageio-ffmpeg (github.com/imageio/imageio-ffmpeg, 311 stars, since 2019,
  BSD-2) is the package used here, and static-ffmpeg (github.com/zackees/static_ffmpeg, 75 stars, since 2021, MIT) does
  the same.
- **Fetching Google Fonts at a pinned commit.** github.com/google/fonts, 20,904 stars.
- **Driving ffmpeg from Python.** ffmpeg-python, 11,030 stars.

What this package adds to telop-mcp is engineering, not a new idea:
- fonts matched by their sfnt names across `fonts_dir`, the cache, fontconfig and the OS folders, and handed to libass
  by a relative `fontsdir`;
- a check that the chosen ffmpeg actually has the `subtitles` filter;
- probing without ffprobe;
- a self-test that asks libass which font files it opened.

The only claim is the measured 1/5 to 5/5 on this repo's own bench.

## Limits of the evidence

- **One machine, one OS.** The bench and the hero check ran on Linux only. The five configurations simulate the
  macOS/Windows situations (no fc-list, no ffprobe, an ffmpeg without libass); they do not reproduce those systems.
- **The bench checks one family, Black Han Sans, and one preset, kr-variety.** Japanese coverage is the doctor's
  libass check (Dela Gothic One / Noto Sans CJK JP opened, no glyph failures), not a bench configuration.
- **"Visible" is a mean pixel difference in the predicted caption box.** It is not OCR.
- **The cold-start numbers are network-bound and machine-specific:** n = 2 cold, n = 2-3 warm. A slower line can
  exceed 30 s again: the scout's run took 174.8 s.
- **Nothing was attached to a real MCP host** (Claude Desktop or Claude Code). The SDK client stood in for them.
