"""One test per rule. Plans are built from scripts (reading-rate timing), so no audio or ASR is needed."""

from telop_mcp import rules, timeline, units
from telop_mcp.plan import make_plan


def emph(text: str, lang: str) -> dict[str, str]:
    sents = units.build(timeline.script_timeline(text), lang)
    found = rules.analyse(sents, lang)
    return {u.text: found[id(u)].category for s in sents for u in s.units if id(u) in found}


def tokens(plan: dict) -> list[dict]:
    return [t for c in plan["cards"] for line in c["lines"] for t in line]


def test_twist_markers_ko_and_ja():
    assert emph("근데 알고 보니 거짓말이었다.", "ko")["근데"] == "twist"
    assert emph("実は、私も知らなかった。", "ja")["実は、"] == "twist"


def test_exclamations():
    assert emph("대박 이건 몰랐다.", "ko")["대박"] == "exclaim"
    assert emph("マジでヤバい。", "ja")["ヤバい。"] == "exclaim"


def test_money_is_strongest_number_and_idioms_are_not_numbers():
    sents = units.build(timeline.script_timeline("가격이 무려 3만 원이래."), "ko")
    found = rules.analyse(sents, "ko")
    money = [found[id(u)] for s in sents for u in s.units if u.text.startswith("3만")]
    assert money and money[0].category == "number" and money[0].strength == 3
    assert "一杯食べた。" not in emph("一杯食べた。", "ja")


def test_failure_words():
    assert emph("시험에 완전 망했다.", "ko")["망했다."] == "failure"


def test_laughter_is_not_elongation():
    assert emph("ㅋㅋㅋ 웃기다.", "ko")["ㅋㅋㅋ"] == "laugh"


def test_elongation_but_not_trailing_dots():
    found = emph("진짜아아 맛있다... 그치?", "ko")
    assert found["진짜아아"] == "elongation"
    assert "맛있다..." not in found


def test_question_and_shout_marks():
    assert emph("이거 얼마게?", "ko")["얼마게?"] == "question"
    assert emph("드디어 도착했다!", "ko")["도착했다!"] == "shout"


def test_line_breaks_keep_number_with_counter_and_particle_with_word():
    plan = make_plan(script="어제 편의점에서 복권을 한 장 샀는데 무려 이십억 원이 당첨됐어요!", max_chars_per_line=7)
    for c in plan["cards"]:
        for line in c["lines"]:
            assert line[0]["text"] not in ("원이", "장")  # never starts a line with a dependent counter
    ja = make_plan(script="このラーメンは駅前の小さなお店で食べました。", max_chars_per_line=6, language="ja")
    assert all(not line[0]["text"].startswith(("は", "の", "で")) for c in ja["cards"] for line in c["lines"])


def test_script_alignment_restores_punctuation_and_keeps_asr_timing():
    asr = [{"start": 0.0, "end": 2.0, "text": "대박 진짜 미쳤다",
            "words": [{"word": " 자아", "start": 0.0, "end": 0.6}, {"word": " 진짜", "start": 0.7, "end": 1.2},
                      {"word": " 미쳤다", "start": 1.3, "end": 2.0}]}]
    import json
    tl = timeline.align_script("대박! 진짜 미쳤다!", timeline.words_to_timeline(
        timeline.parse_whisper_json(json.loads(json.dumps(asr))), "t"))
    assert tl.text == "대박! 진짜 미쳤다!"
    i = tl.text.index("미")
    assert abs(tl.starts[i] - 1.3) < 1e-6
    assert abs(tl.starts[0] - 0.0) < 1e-6  # misheard '자아' -> '대박' keeps the ASR time


def test_word_end_is_trimmed_to_speech():
    words = [timeline.Word("미쳤다", 9.9, 11.9)]
    timeline.clamp_to_speech(words, [(9.4, 10.8), (12.7, 14.2)])
    assert abs(words[0].end - 10.85) < 1e-6


def test_long_silence_gets_crickets_duck_and_card():
    srt = "1\n00:00:00,000 --> 00:00:01,500\n대박!\n\n2\n00:00:03,500 --> 00:00:05,000\n사실 꿈이었어.\n"
    plan = make_plan(transcript=srt)
    assert any(q["sfx"] == "crickets" for q in plan["sfx_cues"])
    assert plan["ducks"] and plan["ducks"][0]["start"] < 3.5
    assert any(c["kind"] == "silence" for c in plan["cards"])


def test_money_reveal_gets_drumroll():
    plan = make_plan(script="오늘 산 복권 결과를 공개합니다. 당첨금은 무려 이십억 원!")
    names = [q["sfx"] for q in plan["sfx_cues"]]
    assert "drumroll" in names


def test_caller_hints_override_rules():
    plan = make_plan(script="근데 이거 진짜 맛있다!", emphasis=[
        {"text": "근데", "category": "none"},
        {"text": "맛있다", "category": "success", "strength": 3, "fill": "#00FFAA", "sfx": "dodon"}])
    toks = {t["text"]: t for t in tokens(plan)}
    assert toks["근데"]["emphasis"] is None
    assert toks["맛있다!"]["style"]["fill"] == "#00FFAA"
    assert [q["sfx"] for q in plan["sfx_cues"]] == ["dodon"]


def test_webvtt_inline_word_timestamps():
    vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\n<00:00:01.000>대박 <00:00:02.000>진짜\n"
    words = timeline.parse_subtitles(vtt)
    assert [(w.text.strip(), w.start) for w in words] == [("대박", 1.0), ("진짜", 2.0)]


def test_sfx_anchor_lands_on_cue_time():
    from telop_mcp.sfx import SR, load_library, mix

    lib = load_library()
    track, placed = mix([{"time": 3.0, "sfx": "drumroll", "gain_db": 0}], 6.0, lib)
    assert abs(placed[0]["file_start"] - (3.0 - lib["drumroll"]["anchor"])) < 1e-6
    hit = int(3.0 * SR)
    assert abs(track[hit:hit + SR // 10]).max() > 0.3  # the final hit is at the cue time
