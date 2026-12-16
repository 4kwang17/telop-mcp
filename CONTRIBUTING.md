# Contributing

Thanks for helping. telop-mcp is small on purpose: a rule-based default plus structured parameters, so that the
calling model does the judging. Contributions that keep it that way are the easiest to merge.

## Set up

```bash
git clone https://github.com/4kwang17/telop-mcp && cd telop-mcp
uv sync                      # add --extra transcribe (or --extra cuda) to work on transcription
uv run telop-mcp doctor      # checks ffmpeg/libass, fonts and transcription; renders a 3 s self-test
uv run pytest -q
```

You need ffmpeg built with libass (Debian/Ubuntu: `sudo apt install ffmpeg fonts-noto-cjk`; macOS:
`brew install ffmpeg-full`) or the `[ffmpeg]` extra.

## Tests

The suite needs ffmpeg with libass and a CJK font. It needs no GPU and no network: it passes with the network
namespace unshared and `CUDA_VISIBLE_DEVICES=` empty. If you add a test that does need one, mark it
`@pytest.mark.gpu` or `@pytest.mark.network`; CI runs `pytest -m "not gpu and not network"`.

The tests are lean by design:

- one test per rule;
- one regression test per bug, named after the bug (`test_ochitsuku_is_not_failure`), which fails on the code before
  the fix;
- no tests of labels or pixel geometry beyond what a rule needs;
- one end-to-end test (`tests/test_e2e.py`) that starts the server over stdio with the MCP SDK client.

## Changing the emphasis rules

`src/telop_mcp/rules.py` is checked against hand-labelled sentences in `tests/fixtures/rules_heldout_*.tsv`.

1. Add the sentence that shows the problem to the **dev** split of the fixture first (keep rows alternating
   dev / test, and follow the annotation guide in the file header). Sentences must be written for this repository:
   no transcripts of TV shows, streams or subtitles.
2. Change the rule, using the morphemes already on each unit (kiwipiepy for Korean, UniDic for Japanese).
3. Run `uv run python scripts/bench_rules.py --split dev --misses`, then the full bench, and put the before/after
   numbers in the pull request. Do not tune on the test split.
4. Add the bug-named regression test.

## Pull requests

- Say what you measured and how (the command and its output). Claims in code comments, docs or the README must not
  go beyond what was measured.
- Keep committed media small (under 4 MB a file). Do not commit fonts, game or stream footage, commercial music,
  Live2D/Spine models or anything else you do not have the rights to; scripts that fetch assets with a clear licence
  note are fine.
- Do not add calls to paid APIs or LLMs inside the server.
- Never name a new module, tool or concept "Atlas".

## Releases

Changes go under "Unreleased" in `CHANGELOG.md`.
