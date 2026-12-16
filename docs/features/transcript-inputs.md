# Transcript inputs: whisperX Korean, Scribe / video-use, inline JSON, speakers, plan size

> **Merged into `main` for 0.2.0 (2026-12-17).** The numbers below were measured on the feature branch before the merge. After the merge the integrator re-ran the full suite (62 tests) and the README hero check (identical `telop.ass`, summaries and decoded video streams versus `f90e6d2`); see `CHANGELOG.md`.

Branch `alpha/transcript-inputs`, built on `f90e6d2`. This is a correctness pass on inputs the README already
promised. Every number below comes from a command listed next to it. "f90e6d2" means the code before this
branch, and "branch" means the code after it.

## What changed for a user

- **whisperX Korean keeps its word spacing.** whisperX strips the spaces off its words, so `f90e6d2` glued a
  Korean segment into one caption token.
- **Single-line JSON works inline.** You can paste a transcript as a one-line JSON string. `f90e6d2` raised
  `OSError [Errno 36] File name too long`.
- **ElevenLabs Scribe JSON is understood.** This is also the raw `transcripts/<stem>.json` that
  [video-use](https://github.com/browser-use/video-use) caches:
  - `spacing` tokens become word spacing;
  - `audio_event` tokens such as `(laughter)` go to `plan.audio_events`, never into the captions;
  - `speaker_id` is kept.
- **Speakers.** whisperX `speaker`, Scribe `speaker_id` and script line prefixes (`A:`, `민수:`, `ボケ：`) label
  every word:
  - a change of speaker always ends the sentence, and so the caption card;
  - each speaker gets its own edge colour;
  - the summary names the speaker on every card.
- **Long plans stay out of the chat.** `plan_telop` returns the plan inline only while its JSON is at most 20,000
  chars. Longer plans come back as `plan_path` + `summary` + `stats` + a `note` saying to pass `plan_path` to
  `render_telop`. Claude Code saves any text result over 50,000 chars to a file instead of showing it
  ([docs](https://code.claude.com/docs/en/mcp#mcp-output-limits-and-warnings)).
- **Unchanged without the new inputs.** With faster-whisper input, the README hero plan, its `telop.ass` and the
  e2e SRT plan are byte-identical to `f90e6d2` (see Evidence).

Example prompts:

> *"Here is the whisperX JSON of our two-person podcast clip (diarized). Make Korean variety captions, give 민수
> (SPEAKER_00) yellow edges and 지아 (SPEAKER_01) sky blue, and render it over clip.mp4."*

> *"video-use already transcribed this take with Scribe: edit/transcripts/take3.json. Caption it in jp-variety and
> put a pop on each laugh it found."* The model reads `plan.audio_events` and passes them as `sfx_cues`, because
> telop-mcp adds no sound of its own for an event (see Audio events).

## Accepted inputs

Pass `transcript` as a file path or as the content itself. Content is recognised before anything is treated as a
path. Text starting with `{` or `[` that parses as JSON is content. So is text containing `-->` and a newline
(SRT/WebVTT). Anything else is tried as a file path.

**faster-whisper** (what `transcribe_audio` writes). Words carry a leading space. Unchanged.

```json
{"segments": [{"start": 0.0, "end": 2.6, "text": " 근데 알고 보니",
  "words": [{"word": " 근데", "start": 0.0, "end": 0.4}, {"word": " 알고", "start": 0.5, "end": 0.8},
            {"word": " 보니", "start": 0.85, "end": 1.2}]}]}
```

**whisperX, no diarization.** Words have no spaces: `alignment.py` splits non-ja/zh text on `" "` and strips
every word. The spacing is restored from the segment `text`, which is the same convention whisperX's own SRT
writer follows (`utils.py` joins words with `" "` except for ja/zh). Japanese and Chinese words are single
characters and stay glued. If the words do not spell out the segment text exactly, they are left as they are.
Without a segment `text` (a bare `word_segments` list), non-CJK words are joined with spaces.

```json
{"language": "ko", "segments": [{"start": 0.0, "end": 2.6, "text": " 근데 알고 보니 일등 당첨이래요",
  "words": [{"word": "근데", "start": 0.0, "end": 0.4, "score": 0.9}, {"word": "알고", "start": 0.5, "end": 0.8},
            {"word": "보니", "start": 0.85, "end": 1.2}, {"word": "일등", "start": 1.3, "end": 1.7},
            {"word": "당첨이래요", "start": 1.75, "end": 2.6}]}]}
```

**whisperX, diarized** (`whisperx.assign_word_speakers`). `speaker` sits on the words and on the segments.
whisperX leaves a word or a segment unlabelled when no diarization turn overlaps it (`fill_nearest=False`).
Such a word takes the segment's speaker, or failing that its neighbour's, so it never splits a sentence.

```json
{"segments": [{"text": " 어제 복권 샀는데 진짜 대박", "speaker": "SPEAKER_00", "words": [
  {"word": "어제", "start": 0.0, "end": 0.3, "speaker": "SPEAKER_00"},
  {"word": "샀는데", "start": 0.35, "end": 1.1, "speaker": "SPEAKER_00"},
  {"word": "진짜", "start": 1.15, "end": 1.4, "speaker": "SPEAKER_01"},
  {"word": "대박", "start": 1.45, "end": 1.8, "speaker": "SPEAKER_01"}]}]}
```

**ElevenLabs Scribe / video-use** (`words` with `type` = `word` | `spacing` | `audio_event`):

- a `spacing` token becomes the leading space of the next word;
- an `audio_event` becomes `{time, end, label}` in `plan.audio_events`;
- phrases (the flat captions of `comparison.mp4`) break on a speaker change, on a pause of 0.5 s or more (the
  threshold video-use's `pack_transcripts.py` uses), and after sentence-final punctuation;
- the multichannel response (`transcripts: [...]`) is not read.

```json
{"language_code": "kor", "text": "진짜 웃겨 (laughter) 대박!", "words": [
  {"text": "진짜", "type": "word", "start": 0.0, "end": 0.4, "speaker_id": "speaker_0"},
  {"text": " ", "type": "spacing", "start": 0.4, "end": 0.45, "speaker_id": "speaker_0"},
  {"text": "웃겨", "type": "word", "start": 0.45, "end": 0.9, "speaker_id": "speaker_0"},
  {"text": "(laughter)", "type": "audio_event", "start": 1.0, "end": 2.6, "speaker_id": "speaker_0"},
  {"text": "대박!", "type": "word", "start": 2.7, "end": 3.2, "speaker_id": "speaker_1"}]}
```

**SRT and WebVTT.** Unchanged, including inline WebVTT word timestamps (`<00:00:01.200>`).

**Script speaker prefixes.** In `script`, lines starting with a label and `:` or `：` set the speaker, and the
prefix is removed from the text:

- a label is up to 12 characters with no spaces or sentence punctuation;
- a line without a prefix continues the previous speaker;
- prefixes count only when at least two lines carry one, so a single `주의: ...` line in a narration stays text;
- times (`10:30`) and URLs (`https://`) are never labels.

With a transcript, script prefixes win over diarization. Without prefixes, the transcript's speakers are carried
through the script alignment. Each run of letters between spaces or punctuation (a Korean eojeol, a Japanese
clause) takes its majority speaker, so a fuzzy alignment at a turn never splits a word.

```text
민수: 어제 편의점에서 복권을 한 장 샀거든.
지아: 그래서 결과는 어떻게 됐는데?
```

## Speakers in the plan

- `plan.speakers = {label: {"name", "color", "edge"}}`, in order of first appearance. Every speech card gets
  `"speaker": label`. Both keys exist only when the input has speakers.
- **Edge per preset.** The edge that carries the speaker colour is:
  - `outline` (the coloured inner edge, the 縁 of Japanese telop) for `jp-variety`, `jp-anime-impact` and
    `kr-reaction`;
  - `outline2` (the outer rim) for `kr-variety`, whose dark inner edge is the contrast edge for its yellow type.
- **Palette.** The first speaker keeps the preset's own edge colour, so a single-speaker video looks unchanged.
  Later speakers take colours from a fixed list. A colour is skipped when it is closer than 100 ('redmean' RGB
  distance) to a category colour on the same edge or to a colour already given out. Without that rule, speaker 2
  in `jp-variety` got `#1E6BFF`, which is 54 from the twist category's `#1E50FF`, so a twist word by speaker 1
  would read as speaker 2's line. Resulting order:
  - `kr-variety`: white, `#5AC8FF`, `#FF8AD8`, `#7CFF6B`, …
  - `jp-variety`: orange, purple `#8E2DE2`, `#E6007E`, …
  - Colours repeat once the list is used up: after 8 speakers on `kr-variety`, after 9 on `jp-variety`.
- **Emphasised words keep their whole category style.** The speaker colour replaces only the preset's base edge
  colour, on every word that is not emphasised.
- **Overrides.** Use `style_overrides: {"speakers": {"SPEAKER_01": {"name": "지아", "color": "#00E5FF"}}}`.
  Overridden colours are reserved before the palette runs.
- The colours are written into each word's `style`. Editing `plan.speakers` afterwards does not recolour the
  words: re-plan with the override, or edit the word styles.

## Audio events

`plan.audio_events = [{"time", "end", "label"}]` lists non-speech sounds the transcript found. They are:

- never caption text;
- never an automatic SFX cue (the clip already contains that sound);
- never a silence: a pause filled by an event gets no crickets, BGM duck or `(정적)`/`シーン…` card.

The summary lists them (`ev 11.92- 12.38 (laughter) in the audio: no caption, no SFX`). To mark a laugh, pass a
cue yourself, e.g. `sfx_cues: [{"sfx": "pop", "time": 11.92}]`.

## Evidence

### Claims, baselines and results

**1. whisperX Korean keeps its word spacing.**
- f90e6d2: the 5-word segment `근데/알고/보니/일등/당첨이래요` becomes 1 token, `근데알고보니일등당첨이래요`.
  On the demo-derived whisperX-KR fixture: 5 tokens for 20 whitespace-separated words.
- Branch: 5 tokens matching the segment's spacing; 20 tokens for 20 words.
- Command: `tests/test_transcripts.py::test_whisperx_korean_words_keep_spaces`; `scripts/bench_speakers.py`.

**2. Japanese per-character whisperX output is unchanged.**
- f90e6d2: cards `実は なんと 三千円！ / マジで ヤバい`; cues `zun@0.0`, `boing@1.04`.
- Branch: identical.
- Command: same test (expected tokens recorded on f90e6d2).

**3. Single-line inline JSON parses.**
- f90e6d2: `OSError [Errno 36]` on a 386-char / 438-byte compact JSON. The critic reported 373 / 413 bytes.
- Branch: parses, 5 tokens.
- Command: `test_inline_single_line_json_transcript`.

**4. Scribe audio events are never caption text.**
- f90e6d2: `c1 [진짜:exclaim2] 웃겨 / (laughter) [대박!:exclaim3]`, with one card mixing `speaker_0` and
  `speaker_1`. On the bench fixtures: 2 event tokens each for Scribe-KR and Scribe-JA.
- Branch: 0 event tokens. `plan.audio_events` holds the event, and there is no cue, duck or silence card inside it.
- Command: `test_scribe_audio_event_not_rendered_as_text`; bench.

**5. Diarized inputs give 0 mixed-speaker cards.**
- f90e6d2, mixed cards per fixture: whisperX-KR 1, whisperX-JA 0, whisperX-JA clauses 2, Scribe-KR 3,
  Scribe-JA 1, Scribe-JA clauses 2.
- Branch: 0 on all 6 fixtures (30 turns in total).
- Command: `test_card_never_mixes_speakers`; bench.

**6. One edge colour per speaker.**
- f90e6d2: 1 distinct edge colour on every fixture.
- Branch: with every word unemphasised (`emphasis_density="off"`), 2 distinct colours on all 6 fixtures and
  exactly 1 colour per speaker. With default emphasis: 2 on the JA fixtures but 1 on the KR fixtures, because
  every word the second KR speaker says is emphasised (근데 알고 보니 / 일등 당첨 / 대박 / 사실 꿈이었어요) and
  keeps its category style.
- Command: bench.

**7. Script speaker prefixes are stripped and assigned.**
- f90e6d2: `A:` stays in the caption text.
- Branch: prefixes stripped; cards are `A, B, B, A`; the override name and colour are applied; a single `주의:`
  line and a `10:30` line stay text.
- Command: `test_script_speaker_prefix_stripped_and_assigned`.

**8. `plan_telop` text result stays under 50,000 chars.**
- f90e6d2 (script-only KR plans, reading-rate timing):
  - 87.5 s: 108,727 chars;
  - 109.2 s: 135,823 chars;
  - 260.9 s: 326,171 chars;
  - JA 167.1 s: 195,352 chars.
  - Planner-measured on its own scripts: 89,689 chars for 89 s and 276,415 for 261 s.
- Branch: 6,621 / 8,108 / 18,513 / 11,766 chars (plan not inline).
- Command: bench; `test_long_plan_result_under_50k_chars` (87.5 s: 6,565 chars).

**9. Worst-case inline result stays under 50,000.**
- f90e6d2 has no cap.
- Branch, for the largest plan that is still inline:
  - KR, 22 sentences, 36.3 s: plan JSON 19,815 chars, result 42,982 chars;
  - JA, 21 sentences, 38.1 s: plan JSON 19,648 chars, result 42,918 chars.
- Command: bench.

**10. The hero result is unchanged and still inline.**
- f90e6d2: 15,796 chars, inline.
- Branch: 15,796 chars, inline.
- Command: bench with `--demo-dir`.

"Text chars" is the length of `pydantic_core.to_json(result, indent=2)`, which is exactly the `TextContent` the
MCP SDK (2.3.0) sends for a dict result. The plan JSON is about 580 chars per second of script (50,303 chars for
87.5 s, 151,856 for 260.9 s). The SDK's indented form is about 2.2× that.

### Commands

The KR/JP demo transcripts are embedded in `scripts/bench_speakers.py`. `--demo-dir` needs the narration WAVs,
which are not in the repo: the README demo folder `kr/whisper.json`, `kr.txt`, `kr_narration.wav`.

```bash
git archive f90e6d2 src | tar -x -C /tmp/f90          # the old tree
uv run python scripts/bench_speakers.py --src /tmp/f90/src --demo-dir DEMO   # f90e6d2 numbers
uv run python scripts/bench_speakers.py --demo-dir DEMO                      # branch numbers
uv run pytest -q tests/test_transcripts.py
```

Bench output on the branch (f90e6d2 values in the claims above):

```text
fixture                tokens cards turns mixed event txt  edges/spk distinct distinct, emphasis off
whisperX-KR                20     8     6     0         0        [1]        1                      2
whisperX-JA                13     6     3     0         0     [1, 1]        2                      2
whisperX-JA clauses        13     7     6     0         0     [1, 1]        2                      2
Scribe-KR                  20     8     6     0         0        [1]        1                      2
Scribe-JA                  13     6     3     0         0     [1, 1]        2                      2
Scribe-JA clauses          13     7     6     0         0     [1, 1]        2                      2
whisperX-KR: 20 tokens for 20 whitespace words in the segment texts
plan_telop result                     dur s text chars plan json  inline
hero KR (transcript+script+audio)      16.8     15,796     7,250  True
KR script x8                           87.5      6,621    50,303  False
KR script x10                         109.2      8,108    62,912  False
KR script x24                         260.9     18,513   151,856  False
JA script x24                         167.1     11,766    90,087  False
largest inline KR plan (22 sents)      36.3     42,982    19,815  True
largest inline JP plan (21 sents)      38.1     42,918    19,648  True
```

How the fixtures are built:

- every ASR word of the demo transcript is aligned (difflib) to the demo script;
- alternate script sentences are labelled `SPEAKER_00` / `SPEAKER_01`. In KR this puts two turns inside ASR
  segments, with no punctuation and no pause;
- in the JA demo every sentence is its own ASR segment, so sentence-level turns cannot discriminate: f90e6d2
  already has 0 mixed cards on whisperX-JA. The "clauses" rows label alternate clauses (split at 、 too) to put
  turns mid-segment;
- the truth for every metric is the fixture's word labels, matched to plan tokens by time overlap.

### Core no-harm check

The README hero calls run over the SDK stdio client: `plan_telop{kr/whisper.json, kr.txt, kr_narration.wav}`
→ `render_telop{audio_path, bgm_path: bgm.wav, comparison: true}`, plus JP and the e2e SRT plan. A scratch
harness mirrors `scripts/make_demo.py` without the transcription step. `bench_speakers.py --demo-dir` repeats
the md5 part.

- **plan.json md5** (identical on both):
  - KR `01e8f01f3e64c0095f55d612fa7fe7df`;
  - JP `6c92227369f18700bffb0c568aec1513`;
  - e2e SRT `c8a1185210958c9f9fb73eda55cd3956`.
- **telop.ass md5** (identical on both): KR `1faa34fcda1582b31479d32ea22d9b17`, JP
  `37d26954370ae4d6f9782203697a99d5`.
- **Summary**: identical; all 10 rows of the README block appear in it unchanged.
- **Inline plan in the result**: KR, JP and SRT on both.
- **Warm `make_plan` time for the hero.** Median of 8 calls; three interleaved rounds per tree:
  - f90e6d2: 0.272 / 0.206 / 0.245 s;
  - branch: 0.221 / 0.258 / 0.255 s;
  - no measurable change. The cold stdio timings (plan 2.8–6.0 s, render 12–43 s) were taken while the shared
    machine's load average rose from 13 to 124, so they measure the load, not the code. The render code is
    untouched and its output md5-identical.
- **`uv run pytest -q`**:
  - f90e6d2: 16 passed in 9.48 s (load not recorded; the critic measured 6.66 s);
  - branch: 22 passed in 44.74 s, at load average 78. The 6 new tests alone take 4.36 s, of which 3.46 s is
    the one-off kiwi model load.

Every new test fails on f90e6d2 for its own reason (checked with `PYTHONPATH=<f90 tree>`):

- glued token;
- Errno 36;
- `(laughter)` token;
- a card with 2 speakers;
- `:` in the caption;
- 108,678 chars of result.

### Rendered check

`plan_telop` → `render_telop` → `preview_frames` over stdio on two-speaker dialogue scripts with prefixes
(`민수:`/`지아:`, `ボケ：`/`ツッコミ：`) shows:

- KR: white rim vs sky-blue rim;
- JP: orange 縁 vs purple 縁, with the question word keeping its own cyan.

The stills are kept outside the repo for the integrator.

## Prior art, and what is (not) new

Star counts and push dates are from the GitHub API on 2026-12-17.

- [m-bain/whisperX](https://github.com/m-bain/whisperX) (26,862★, BSD-2, pushed 2026-11-21). It produces the
  diarized word JSON ingested here, and its own SRT writer re-joins words with spaces. Restoring Korean spacing
  is a correctness fix that follows whisperX's convention, not an invention.
- [browser-use/video-use](https://github.com/browser-use/video-use) (32,417★, MIT, pushed 2026-10-08). It
  caches raw Scribe JSON as its "Layer 1" transcript, and its `pack_transcripts.py` keeps `(laughter)` in the
  phrase text for the editing agent. telop-mcp instead keeps events out of burned-in captions, which is a
  different use of the same data.
- [francozanardi/tscaps](https://github.com/francozanardi/tscaps) (154★, AGPL-3.0, pushed 2026-12-10) and
  [ColinGPT9/clips-studio](https://github.com/ColinGPT9/clips-studio) (877★, Apache-2.0, pushed 2026-12-14)
  style captions per speaker. **Per-speaker caption styling is not novel.**

What this branch adds, as measured above:

- these input formats now plan correctly in a KR/JP telop planner;
- a deterministic palette that avoids the preset's own category colours;
- a hard rule that a card never mixes speakers;
- plan results sized for MCP clients.

## Limits

- **No diarization model is bundled.** pyannote's diarization models are gated on Hugging Face. Speakers come
  only from a diarized transcript or from script prefixes.
- **The Scribe fixtures are hand-built** from the public API response description and video-use's reader. They
  are not real ElevenLabs output: no ElevenLabs account or API was used.
- **The colour convention is unmeasured.** One edge colour per cast member is domain knowledge from Japanese and
  Korean variety telop. No viewer study backs it.
- **Distance threshold.** The 'redmean' distance and its threshold of 100 are a cheap perceptual approximation,
  not a CIEDE2000 measurement.
- **Emphasised words show no speaker colour.** A card made only of emphasised words (a one-word `대박!`) shows
  no speaker colour.
- **Script alignment snaps turns to word or clause boundaries.** With a script but no prefixes, turns land on
  script word boundaries (KR) or clause boundaries (JA). A Japanese turn inside one unpunctuated clause is lost:
  put turns on their own lines, or use prefixes.
- **Size cap and summary cut.** The 20,000-char inline cap is on `json.dumps(plan, ensure_ascii=False)`; the
  measured worst-case result is 42,982 chars. Separately, the `summary` is cut at 30,000 chars (never reached in
  these measurements; a 260.9 s plan's whole result is 18,513 chars).
- **Not tested:** Scribe multichannel responses (`transcripts: [...]`), and transcripts above 261 s.

## Deviations from the plan

- **Emphasised words keep their category edges.** The plan said "category fill colours stay", implying speaker
  colours on every word's edge. In `kr-variety` most categories invert the edges (white inner, dark rim), so
  painting the rim gave speaker 1's twist words a white inner edge plus a white rim, with no dark contrast edge
  at all.
- **Palette distance rule.** Added after the first JP still showed speaker 2's blue next to the twist and
  question blues.
- **Summary cut at 30,000 chars** when the plan is not inline, so a very long transcript cannot push the result
  past 50,000 through the summary alone.
- **Summary shows speakers and events** (`c3 … 지아: …`, `ev …`). These rows exist only when the input has
  speakers or events.
