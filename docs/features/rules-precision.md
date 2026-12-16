# Default emphasis rules: precision on a held-out KR/JP set

> **Merged into `main` for 0.2.0 (2026-12-17).** The numbers below were measured on the feature branch before the merge. After the merge the integrator re-ran the full suite (62 tests) and the README hero check (identical `telop.ass`, summaries and decoded video streams versus `f90e6d2`); see `CHANGELOG.md`.

When the calling model passes no `emphasis` hints, `plan_telop` picks the emphasised words and the sound effects
with the rules in `src/telop_mcp/rules.py`. On f90e6d2 those rules carried phrases fitted to the README demo
(`^꿈이었`, `^普通`), stems without a word boundary (`落ち`, `終わ`) and the particle 만 in the money pattern.
On ordinary speech they produced false emphasis, and a crash or ding sound with it. This page records how the rules
were measured and changed, and what the measurement does not show.

**Result (held-out test split, KR+JP, 157 sentences, rules frozen at 7117b58 before the split was scored):**

- Emphasis micro-precision went from 53.4 to 89.5. The paired bootstrap 95% interval of the gain is +29.3 to
  +43.2 points.
- SFX-cue precision went from 48.1 to 86.1 (interval +30.5 to +46.8 points).
- Recall is unchanged in every category, overall (88.7) and for each language. The share of sentences that
  should get a sound and do get one is also unchanged (87.0).
- The KR and JP hero plans are byte-identical to f90e6d2, and so are `telop.ass`, `preview.mp4` and
  `comparison.mp4`.

The claim is only relative to f90e6d2, on sentences written and labelled by the person who also changed the rules.
No other caption tool was run on this set, so this page says nothing about how telop-mcp compares with them.

## How it was measured

```sh
# before (f90e6d2) vs after (this tree), dev and test splits, with paired bootstrap intervals
uv run python scripts/bench_rules.py --baseline-rev f90e6d2 --bootstrap 2000

# the frozen rules that the held-out claim is about
mkdir -p ../frozen-7117b58 && git archive 7117b58 src | tar -x -C ../frozen-7117b58
PYTHONPATH=../frozen-7117b58/src uv run python scripts/bench_rules.py --baseline-rev f90e6d2 --bootstrap 2000

# while changing rules: dev split only, with the list of wrong words
uv run python scripts/bench_rules.py --split dev --misses
```

Each sentence goes through `make_plan(script=sentence)` with the default preset (`kr-variety` / `jp-variety`) and
the default densities, exactly what a caller gets without hints. Scoring is per caption unit (Korean eojeol,
Japanese bunsetsu):

- **Emphasis:** the final category of a unit, after the per-sentence density limit, is compared with its label.
  Micro-precision is the share of emphasised units that have the right category.
- **SFX cues:** a cue lands on the unit that starts at its time. It counts as correct only if that word is
  labelled "SFX wanted"; a cue on any other word is a false positive. Sentence SFX recall is the share of
  sentences that want a sound and get at least one on a wanted word.
- **Intervals:** units of one sentence are not independent, so the bootstrap resamples whole sentences, with the
  before and after runs paired.

The scorer gives question and shout labels to the last unit of a span only. That is how the annotation guide in
the fixture header defines them, and no label was edited after the rules changed.

Run time: the whole bench (315 sentences, both trees, 2000 bootstrap resamples) took 3.3 s on CPU. The full test suite went from 16 tests
in 5.48 s to 38 tests in 5.23 s.

## The held-out set

`tests/fixtures/rules_heldout_ko.tsv` and `rules_heldout_ja.tsv` hold sentences written for this repository (MIT):
not copied from TV, streams, subtitles or any transcript, and not the demo scripts. Every row has an id, a split,
a trap kind (empty for ordinary sentences), the text, and labels. A label is `span=category`, with a trailing `!`
when a sound effect on that word is wanted. Units that overlap no span are labelled none, with no SFX. The
annotation guide is in the header of each file.

The order of commits is the evidence that the labels came first:

| commit | what |
|---|---|
| 4f34c66 | fixtures and annotation guide, before any change to `rules.py` |
| 2dc3d33 | `scripts/bench_rules.py` |
| 7117b58 | rules changed using the dev split only, frozen; then the test split was scored once |
| a55fa3b | two defects seen in the test-split error list fixed afterwards (see below) |

Rows alternate dev / test, so every trap kind appears in both halves. All rule changes were designed from the dev
split's error list, which means the test items resemble the dev items in kind. The test split therefore shows how
the fixes generalise within these trap kinds, not to phenomena the set does not contain.

| | KO dev | KO test | JA dev | JA test |
|---|---:|---:|---:|---:|
| sentences | 80 | 79 | 78 | 78 |
| trap sentences | 34 | 34 | 32 | 29 |
| sentences that want an SFX | 33 | 32 | 33 | 37 |
| labelled units: twist | 11 | 7 | 9 | 8 |
| exclaim | 12 | 11 | 9 | 8 |
| number | 12 | 17 | 6 | 8 |
| failure | 8 | 8 | 11 | 13 |
| success | 4 | 4 | 6 | 4 |
| laugh | 1 | 3 | 2 | 2 |
| elongation | 1 | 1 | 1 | 1 |
| question | 15 | 7 | 9 | 2 |
| shout | 3 | 0 | 2 | 2 |

Trap kinds:

- **Korean:** casual 근데 / 그런데 / 하지만, 10분만 / 하나만, routine numbers, -으면 and other conditionals,
  wish forms, 사실 as a noun, 별로 안, 와 as a verb, 진짜 as a noun, 실화 / 충격 inside other words, physical
  떨어지다, and a closing `~`.
- **Japanese:** casual でも / しかし, ところで, 普通に / 普通の / 普通は / 普通じゃない, 微妙に, 落ち着く, 落ち葉,
  physical 落ちる, 終わってから / 終わったら / 終わった後, 終わる as a schedule, routine numbers, 神社 / 神様 /
  すごろく / 超える / 嘘をつく, 勝手, ダメ as a prohibition, conditionals, and a closing `〜`.

## Results

### Test split, frozen rules (7117b58), held out

**KR+JP (157 sentences)**

| category | labelled units | precision before → after (false) | recall before → after | F1 before → after |
|---|---:|---:|---:|---:|
| twist | 15 | 44.4 → 100.0 (15 → 0) | 80.0 → 80.0 | 57.1 → 88.9 |
| exclaim | 19 | 73.9 → 81.0 (6 → 4) | 89.5 → 89.5 | 81.0 → 85.0 |
| number | 25 | 54.3 → 82.6 (16 → 4) | 76.0 → 76.0 | 63.3 → 79.2 |
| failure | 21 | 57.1 → 90.9 (15 → 2) | 95.2 → 95.2 | 71.4 → 93.0 |
| success | 8 | 61.5 → 88.9 (5 → 1) | 100.0 → 100.0 | 76.2 → 94.1 |
| laugh | 5 | 100.0 → 100.0 (0 → 0) | 100.0 → 100.0 | 100.0 → 100.0 |
| elongation | 2 | 7.4 → 100.0 (25 → 0) | 100.0 → 100.0 | 13.8 → 100.0 |
| question | 9 | 100.0 → 100.0 (0 → 0) | 100.0 → 100.0 | 100.0 → 100.0 |
| shout | 2 | 100.0 → 100.0 (0 → 0) | 100.0 → 100.0 | 100.0 → 100.0 |
| **micro** | 106 | **53.4 → 89.5** (82 → 11) | 88.7 → 88.7 | 66.7 → 89.1 |
| **SFX cues** | 69 sentences | **48.1 → 86.1** (62 of 129 → 62 of 72 cues correct) | sentence recall 87.0 → 87.0 | |

By language:

| test split | emphasis micro-precision | micro recall | SFX precision | SFX sentence recall |
|---|---:|---:|---:|---:|
| KO (79 sentences) | 50.0 → 89.8 | 91.4 → 91.4 | 42.6 → 85.3 (29/68 → 29/34) | 87.5 → 87.5 |
| JA (78 sentences) | 58.6 → 89.1 | 85.4 → 85.4 | 54.1 → 86.8 (33/61 → 33/38) | 86.5 → 86.5 |

On the 63 trap sentences of the test split, 60 had a false emphasis or a false cue before and 10 after.

### Dev split (used to design the changes, so optimistic)

| dev split, KR+JP (158 sentences) | before | after (7117b58 and a55fa3b) |
|---|---:|---:|
| emphasis micro-precision | 56.3 | 96.6 |
| emphasis micro-recall | 91.0 | 93.4 |
| SFX precision | 47.3 (62/131) | 93.9 (62/66) |
| SFX sentence recall | 93.9 | 93.9 |
| twist recall | 100.0 | 95.0 (one miss: でも、味は全然違った。 has no lexicon payoff) |

### After the two post-freeze fixes (a55fa3b), not held out

Two of the test-split errors were defects in code rather than missing knowledge, so they were fixed afterwards,
each with a regression test. The first bug came with the new routine-number check. The second was already in
f90e6d2. Because they were found on the test split, the numbers below are not a held-out result:

- emphasis micro-precision 91.3 (number precision 90.5);
- SFX precision 87.3 (62/71);
- recall unchanged in every category;
- bootstrap interval of the gain: +31.4 to +45.0 points for emphasis precision, +31.5 to +47.8 for SFX precision.

### The reconciler's probe

The nine sentences of the review probe, `make_plan(script=sentence)` on each tree:

| sentence | f90e6d2 | now |
|---|---|---|
| 普通に美味しいです。 | 普通に failure + crash | nothing |
| 普通でした。 | failure + crash | failure + crash (kept) |
| 落ち着いて食べてください。 | 落ち着いて failure + crash | nothing |
| 終わってから行きます。 | failure + crash | nothing |
| でも、それでいいと思う。 | でも twist + zun | nothing |
| 10분만 기다려 주세요. | 10분만 number 3 ("money") + ding | nothing |
| 근데 오늘 뭐 먹지? | 근데 twist + scratch, 먹지? question | 먹지? question only, no SFX |
| 사실 꿈이었어요. | 사실 twist + scratch, 꿈이었어요 failure | unchanged |
| 꿈이었으면 좋겠다. | failure + crash | nothing |

## What changed in `rules.py`, and why

The lexicons are still plain regexes, so a caller can read them (`list_styles`) and extend them (`keywords`).
Some built-in patterns now have a guard that reads the morphemes already attached to each unit: kiwipiepy tags
for Korean, UniDic POS and conjugation form for Japanese. `GUARD_NOTES` in `rules.py` lists every guard. Caller
keywords stay unguarded.

| change | why (dev evidence) | regression test |
|---|---|---|
| 普通 / 微妙 count only as a verdict: followed by だ / です / でした / だった, or ending the sentence | 普通に美味しかった, 普通の会社員, 普通じゃない, 微妙に色が違う fired failure + crash | `test_futsuu_ni_adverb_is_not_failure` |
| 落ち counts only for the verb 落ちる in perfective (落ちた, 落ちました, 落ちてしまった) or terminal form | 落ち着いて, 落ち着いている, 落ち葉 fired | `test_ochitsuku_is_not_failure` |
| 終わ counts only for the verb 終わる in perfective (終わった) or terminal form; not 終わってから, 終わったら, 終わった後 (adnominal), 終わり, 終わります | 授業が終わったら, 三時に終わります, もう終わり？ fired | `test_owatte_kara_is_not_failure` |
| Korean 만 is money only as the numeral (NR: 3만, 오십만, 만 원), not the particle after a counter (JX: 10분만, 하나만) | 하나만, 1시간만, 3번만 were "money" strength 3 + ding | `test_bun_man_particle_is_not_money` |
| failure / success skip conditional, purpose and wish forms: -면 / -으면 / -려면 / -다면, -ㄹ (합격할 수), -고 싶다; 〜たら / 〜れば (仮定形), 〜ば, 〜ても | 꿈이었으면, 탈락하면, 최악이면, 당첨되면, 우승하고 싶어요, 합격할 수 있을까, 優勝できたら fired | `test_kkumieosseumyeon_conditional_is_not_failure`, `test_conditional_or_wish_success_is_not_success` |
| A sentence-initial 근데 / 그런데 / 하지만 / 그러나 / でも / しかし / だが is a twist only with a payoff: another emphasised word (not a question, shout or light intensifier) in the sentence, or in the next sentence if the connective stands alone after a pause | 11 of 11 casual connectives on dev fired a twist + scratch / zun. The JP hero's でも、 is its own sentence (pause) and keeps its zun because the next sentence has 普通でした | `test_lone_connective_without_payoff_gets_no_twist` |
| Routine numbers are not emphasised: clock (시, 時), date (월, 月, and 일 / 日 next to a month or before 에 / に), age (살, 歳), floor, room, exit / platform labels, and "only N" / "every N" (만, 마다, だけ, しか, おき). Not when the sentence ends with "!" or after 무려 / なんと / たった; money is never routine | 12 of 13 dev routine-number sentences fired number + ding | `test_clock_date_age_floor_and_only_n_are_not_news` |
| Korean elongation needs a syllable followed by two or more bare vowels that repeat its own vowel (진짜아아). The old `[가-힣][아어오우으이에애야요]{2,}` also matched common polite endings (좋아요, 었어요, 이에요) | 20 of 80 KO dev sentences (가게였어요, 맑아요, 재미있어요 ...) got elongation, 8 of them with a whoosh | `test_polite_ending_is_not_elongation` |
| One `~` / `〜` closing a sentence is a sing-song tone, not a stretched sound (`~~` and a mid-sentence `~` still count) | 안녕하세요~, 맛있게 드세요~, おはよう〜 fired elongation + whoosh | `test_closing_tilde_is_not_elongation` |
| ところで removed from the twist lexicon (it changes the topic) | both dev ところで sentences fired | `test_tokorode_topic_change_is_not_twist` |
| 사실 is a twist only as the adverb (MAG) or 사실은 | 사실이 아니에요, 사실 확인 fired | `test_sasil_noun_is_not_twist` |
| 별로 is failure only as a predicate (별로였어요) or at the end of the sentence | 별로 안 멀어요 fired failure + crash | `test_byeollo_before_negative_is_not_failure` |
| 와 is exclaim only as an interjection (IC), not the verb 오다 | 빨리 와! got exclaim + boing | `test_wa_verb_is_not_exclaim` |
| 진짜 is exclaim only as the adverb (MAG) | 진짜 이름, 진짜야 가짜야 fired | `test_jinjja_noun_is_not_exclaim` |
| A Japanese exclaim stem must be a whole word, or start an adjective, interjection, adverb or prefix | 神社に, すごろくで, 超えてしまった fired | `test_stem_inside_longer_word_is_not_exclaim` |
| 勝 counts only as the verb 勝つ (or 勝利, 勝ち) | 勝手に fired success + sparkle | `test_katte_is_not_success` |
| ダメ after a conditional or て(は) form is a prohibition, not a failure | 走ったらダメだよ fired | `test_dame_prohibition_is_not_failure` |
| Greeting interjections (ありがとう, おはよう, 네 ...) are not exclaim | ありがとうございます！ got exclaim + boing | `test_greeting_interjection_is_not_exclaim` |
| A light intensifier (진짜, 本当に, めっちゃ, 超, now also すごく) is raised by "!" only when the sentence has a stronger emphasised word | 超美味しい！, すごく眠い got a boing | `test_lone_intensifier_gets_no_sfx` |
| (a55fa3b) the counter of a number is the morpheme right after the numeral, not the first non-numeral of the bunsetsu | 毎朝7時に (test split) was still emphasised | `test_counter_after_a_noun_in_the_same_bunsetsu_is_found` |
| (a55fa3b) only the numeral's own unit takes a separate counter unit | 30만 원이라는 거예요 (test split) made 거예요 a number; already wrong in f90e6d2 | `test_counter_does_not_chain_onto_a_dependent_noun` |

`^꿈이었` is still in the lexicon: the README hero needs it (사실 꿈이었어요). It also fires on "가수가 꿈이었어요"
("being a singer was my dream"). The rules cannot tell the two meanings apart, and the set has no such sentence,
so that case is unmeasured.

### Connective policy, measured on dev

The criterion was fixed before measuring: highest emphasis micro-F1, with SFX precision not lower. Each line is
`rules._LONE_CONNECTIVE` set to that policy, scored on the dev split (KR+JP, 158 sentences):

| policy for a connective without payoff | twist P / R | micro P / R / F1 | SFX precision | SFX sentence recall |
|---|---|---|---|---|
| keep (f90e6d2 behaviour, twist 2 + SFX) | 64.5 / 100.0 | 88.5 / 94.3 / 91.3 | 80.8 (63/78) | 95.5 |
| light (twist 1: coloured, no SFX) | 64.5 / 100.0 | 88.5 / 94.3 / 91.3 | 93.9 (62/66) | 93.9 |
| **drop** (no emphasis) | 100.0 / 95.0 | 96.6 / 93.4 / **95.0** | 93.9 (62/66) | 93.9 |

`drop` is the default. Twist recall on dev falls by 5.0 points (one sentence). On the test split it does not
fall. A connective with a payoff, such as the KR hero's 근데 알고 보니 and its scratch, is unaffected.

## Core baseline: no regression

All runs used the same scratch harness, driving the server over the SDK stdio client like `scripts/make_demo.py`.

| output | f90e6d2 | a55fa3b |
|---|---|---|
| KR hero `plan.json` | d7f8d2e13ca72701ac030fd12e4a017f | identical |
| KR hero `summary.txt` | df5b6f39f8749d2e1713b59756525862 | identical |
| KR hero `telop.ass` | 1faa34fcda1582b31479d32ea22d9b17 | identical |
| KR hero `preview.mp4` / `comparison.mp4` | a0f43c54… / 792b8531… | identical |
| JP hero `plan.json` | b41b1b07646757b751d2cdd53f85e7d0 | identical |
| JP hero `summary.txt` | 25c26a4b274302b7269002c27f06d74e | identical |
| JP hero `telop.ass` | 37d26954370ae4d6f9782203697a99d5 | identical |
| JP hero `preview.mp4` / `comparison.mp4` | 7c047b0f… / 09009e48… | identical |
| kr-reaction, jp-anime-impact and test_e2e SRT: plan, summary, ASS | | identical |

Further checks:

- `cues.json` matches once the absolute path of the bundled SFX folder (export versus worktree) is normalised.
- KR hero render time: 6.57 s before, 6.15 s after; JP: 4.79 s and 4.49 s.
- `uv run pytest -q`: 16 passed before, 38 passed after. The 16 existing tests and their files are unchanged.
- All 22 new tests fail on an export of f90e6d2 (`PYTHONPATH=<export>/src`), each on its own assertion.

## Errors that remain on the test split (frozen rules)

These need knowledge the rules do not have, so they were left alone rather than tuned on the test split:

- **Exclaim on a noun that is an argument:** 실화를 바탕으로 ("based on a true story"), 충격 흡수 ("shock
  absorption"), 嘘をつく, 神様に.
- **Physical falling:** 기온이 떨어졌어요, and on dev スマホが机から落ちた, 지갑이 떨어졌어요.
- **Plain completion or schedule:** この番組は来月で終わる. Terminal 終わる counts, as the review specified. On dev
  the same applies to やっと宿題が終わった！.
- **Quantities in requests:** 2명 예약하고 싶어요, 비빔밥 하나 주세요, and on dev 2名で予約しました.
- **Hypotheticals:** 成功するかどうか.
- **Recall gaps in the lexicon, unchanged from f90e6d2:** 驚くことに split over two bunsetsu, と思いきや,
  千人以上, 세 번이나, 두 배나, 정말, 本当に after another word, がっかりした split as がっかり|した.

## Limits of this evidence

- **One annotator,** who also wrote the rules. The guide and labels were committed before any rule change, and
  the claim uses only the test split, but the annotator's view of what deserves emphasis shaped both the labels
  and the fixes.
- **Synthetic sentences.** They were written to cover the trap kinds, not sampled from real broadcasts or
  streams, so the trap rate (about 40%) is far higher than in natural speech. Real-speech precision is unknown.
- **Small n.** Per category on the test split: twist 15, exclaim 19, number 25, failure 21, success 8, laugh 5,
  elongation 2, question 9 and shout 2 labelled units. Laugh, elongation and shout are too small to say anything
  about. The bootstrap intervals cover sampling of these sentences only, not other kinds of text.
- **Same kinds in dev and test.** Test items are alternate rows of the same trap kinds the fixes were designed
  on. The test split shows generalisation within those kinds, not to new ones.
- **Script-only timing.** The bench uses `make_plan(script=...)` with reading-rate timing and one sentence per
  plan. Pauses from real audio change sentence splits; the JP hero shows this with でも、 standing alone. The
  scorer does not test SFX caps across sentences.
- **Strength is not scored.** Strength 3 versus 2 only changes size and gain. Only the category and whether a
  cue lands on a wanted word are scored.
- **Irony and context remain the calling model's job.** These rules cannot know that "망했다" is a joke, or that
  a sentence is a quote. Callers should pass `emphasis` hints when they know better.

## Notes for the integrator

- **README rule table** (README.md:72, failure examples "終わった, 普通"): drop the bare `普通` example and use
  `普通でした`. Do not imply the lexicon is general. It is a small default checked on about 300 hand-written
  sentences, and the README should point to this page for the numbers and their limits.
- **`list_styles`** returns `rules.CATEGORY_DOC` and `rules.LEXICON`. CATEGORY_DOC now names the exceptions
  (conditionals, routine numbers, the connective rule). `rules.GUARD_NOTES` is new and not exposed;
  `server.py` could add it to the `list_styles` result so a caller sees why a stem did not fire.
- **README claims about the default rules** should quote the held-out numbers above (frozen 7117b58, test split),
  not the dev or post-fix numbers.
- **No change** to `plan.py`, `units.py`, `server.py`, styles, `pyproject.toml` or `uv.lock`.
