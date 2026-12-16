# Changelog

## Unreleased (0.2.0)

The version in `pyproject.toml` is 0.2.0; no tag has been made. Every fix below has the regression test named next to
it, and that test fails on 0.1.0 (`f90e6d2`). The measurements are in [`docs/features/`](docs/features).

### Added

- **`caption_video`**: your own clip in, the captioned clip out, in one call with one required parameter
  (`video_path`). It keeps the clip's displayed size, exact frame rate (30000/1001 stays 30000/1001), frame count and
  sound, transcribes locally when needed, and caches the transcript so a second, directed call skips ASR.
  ([any-canvas-clip](docs/features/any-canvas-clip.md))
- **CLI**: `telop-mcp doctor` (checks ffmpeg/libass, fonts and transcription, renders a 3 s self-test),
  `telop-mcp fonts all` (downloads the five OFL display fonts the presets name, sha256-checked, into the user
  cache), `telop-mcp caption clip.mp4` (the `caption_video` pipeline from a terminal).
- **`fetch_fonts`** tool, and `list_styles` now reports `font_source`, a `fonts_hint` when display fonts are missing,
  and `rule_guards` (why a stem was not matched on purpose).
- **Transcript inputs**: whisperX JSON (diarized or not), ElevenLabs Scribe JSON as cached by video-use (audio events
  go to `plan.audio_events`, never into captions), single-line JSON pasted inline, and speaker prefixes in a script
  (`A:`, `민수:`, `ボケ：`). A caption card never mixes speakers. ([transcript-inputs](docs/features/transcript-inputs.md))
- `[ffmpeg]` extra: a bundled static ffmpeg with libass (imageio-ffmpeg). It is installed by default on macOS and
  Windows, where it is used when the PATH ffmpeg is missing or has no libass. ([first-try-fonts-ffmpeg](docs/features/first-try-fonts-ffmpeg.md))
- Held-out labelled KR/JP sentences (`tests/fixtures/rules_heldout_*.tsv`, 315 sentences) and
  `scripts/bench_rules.py`, plus `scripts/bench_canvas.py`, `scripts/bench_toolchain.py` and
  `scripts/bench_speakers.py`.
- `server.json` for the MCP registry, CI on GitHub Actions, issue templates, `CONTRIBUTING.md`.

### Fixed

- Captions were drawn off screen on every canvas except 1080x1920 (0 of 24 Korean anchors on screen at 720x1280,
  1920x1080, 1280x720 and 1080x1080). Preset geometry is now mapped onto the canvas, with a lower third on landscape.
  `test_non_reference_canvases_keep_captions_on_screen`, `test_layout_is_scale_invariant`
- A relative `background` path pointed nowhere, because ffmpeg runs inside the output folder.
  `test_relative_background_path_renders`
- Preview audio ran 5 ms behind the picture (uncompensated limiter look-ahead).
  `test_preview_audio_not_delayed_by_limiter_lookahead`
- The Remotion export put video backgrounds in `<Img>` and dropped the BGM and its duck windows.
  `test_remotion_props_carry_video_background_and_bgm`
- `font` and `fonts_dir` were ignored whenever fontconfig already knew a font from the preset's stack.
  `test_fonts_dir_family_wins_over_system_stack`, `test_unknown_requested_font_warns_by_name`,
  `test_missing_glyphs_are_named`
- An ffmpeg without libass, a missing ffmpeg and a missing ffprobe failed with raw errors.
  `test_ffmpeg_without_libass_falls_back`, `test_missing_ffmpeg_error_has_install_hint`,
  `test_media_info_without_ffprobe_matches_ffprobe`
- Windows: `import fcntl` broke transcription, and an absolute `fontsdir` with a drive colon broke the filtergraph.
  Fonts are found in the OS font folders when there is no `fc-list`. (Static fixes; nothing was run on Windows or
  macOS.) `test_transcribe_imports_without_fcntl`, `test_filtergraph_has_no_absolute_fontsdir`,
  `test_os_font_dir_found_without_fc_list`
- Probing took an audio file's embedded cover art for footage (found while merging).
  `test_cover_art_is_not_a_video_stream`
- Every transcription asked huggingface.co for the Whisper model's latest revision, even with the model cached,
  although the server instructions say transcription uses the network once, to download the model (found in the
  launch review). A cached model now loads without a request; a model that is not cached downloads as before.
  `test_cached_whisper_model_loads_without_hub_check`
- whisperX Korean words lost their spaces, so a whole segment became one caption token (5 of 20 words right before,
  20 of 20 after). `test_whisperx_korean_words_keep_spaces`, `test_inline_single_line_json_transcript`,
  `test_scribe_audio_event_not_rendered_as_text`, `test_card_never_mixes_speakers`,
  `test_script_speaker_prefix_stripped_and_assigned`
- Long plans were returned inline (326,171 chars for a 261 s script). `plan_telop` now returns the plan inline only
  up to 20,000 chars, otherwise `plan_path`. `test_long_plan_result_under_50k_chars`
- The default rules carried demo phrases and loose stems that fired emphasis plus a crash or ding on ordinary speech
  (普通に, 落ち着いて, 終わってから, 10분만, 꿈이었으면). On the held-out test split, emphasis precision went from
  53.4 to 89.5 and SFX-cue precision from 48.1 to 86.1, with recall unchanged.
  ([rules-precision](docs/features/rules-precision.md)) `tests/test_rules_precision.py` (22 tests, one per defect,
  e.g. `test_futsuu_ni_adverb_is_not_failure`, `test_ochitsuku_is_not_failure`, `test_owatte_kara_is_not_failure`,
  `test_bun_man_particle_is_not_money`, `test_kkumieosseumyeon_conditional_is_not_failure`)

### Changed

- The plan has a `layout` key (`x`, `y`, `anchor`, `font_size`, `scale` in canvas pixels); `render_telop` reads it.
  Plans without it are resolved from their canvas.
- A sentence-initial 근데 / でも without a payoff, routine numbers (times, dates, ages, floors) and polite endings
  such as 좋아요 no longer get emphasis or a sound. Outputs on such text have fewer cues than in 0.1.0.
- Remotion `timeline.json` gains `bgm`, `bgmDb`, `ducks`, `duckRampSeconds`, `sfxDb`, `backgroundIsVideo` and media
  lengths; the SFX track plays at `sfx_db` (-2 dB) like the preview.
- `caption_video` and `transcribe_audio` declare `openWorldHint: true`: their first transcription downloads the
  Whisper model. `fetch_fonts` downloads fonts on request. Rendering never uses the network.
- `telop-mcp doctor` reports the device transcription will really use. With an NVIDIA GPU and only the
  `[transcribe]` extra it printed `device: CUDA`, but cuBLAS 12 is missing there and every run falls back to CPU;
  it now says CPU and names the `[cuda]` extra.
- The README comparison GIFs start their loop on the first twist card (`make_demo.py --gif-from`); the frames and
  the MP4s are unchanged. `docs/presets.jpg` is now built by `scripts/make_presets.py`: a 2x2 grid, each still
  cropped to its caption and labelled with its preset.
- On 9:16 input, the README hero output is unchanged: `telop.ass`, plan summaries and the decoded video streams are
  byte-identical to 0.1.0. The preview audio moves 4.98 ms earlier (the fix above).
- README demo media re-rendered in the OFL display fonts; demo inputs are in `docs/demo/`.
