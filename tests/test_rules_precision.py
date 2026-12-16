"""One regression test per emphasis / SFX rule bug found on the held-out set (docs/features/rules-precision.md).

Script-only plans, no media. Every test fails on f90e6d2 (checked with PYTHONPATH pointing at an export of it).
"""

from telop_mcp.plan import make_plan


def emph(text: str, lang: str, **kw) -> dict[str, str]:
    plan = make_plan(script=text, language=lang, **kw)
    return {t["text"]: t["emphasis"]["category"] for c in plan["cards"] for line in c["lines"] for t in line
            if t["emphasis"]}


def sfx(text: str, lang: str) -> list[str]:
    return [q["sfx"] for q in make_plan(script=text, language=lang)["sfx_cues"]]


# ---- the five probe false positives (reconciler, f90e6d2)


def test_futsuu_ni_adverb_is_not_failure():
    assert emph("普通に美味しいです。", "ja") == {} and sfx("普通に美味しいです。", "ja") == []
    assert emph("普通でした。", "ja") == {"普通でした。": "failure"}


def test_ochitsuku_is_not_failure():
    assert emph("落ち着いて食べてください。", "ja") == {} and sfx("落ち着いて食べてください。", "ja") == []
    assert emph("面接に落ちた。", "ja")["落ちた。"] == "failure"


def test_owatte_kara_is_not_failure():
    assert emph("終わってから行きます。", "ja") == {} and sfx("終わってから行きます。", "ja") == []
    assert list(emph("今度こそ終わった。", "ja").values()) == ["failure"]


def test_bun_man_particle_is_not_money():
    assert emph("10분만 기다려 주세요.", "ko") == {} and sfx("10분만 기다려 주세요.", "ko") == []


def test_kkumieosseumyeon_conditional_is_not_failure():
    assert emph("꿈이었으면 좋겠다.", "ko") == {} and sfx("꿈이었으면 좋겠다.", "ko") == []
    assert emph("사실 꿈이었어요.", "ko")["꿈이었어요."] == "failure"


# ---- filler policy: a sentence-initial 근데 / でも needs a payoff


def test_lone_connective_without_payoff_gets_no_twist():
    assert "근데" not in emph("근데 오늘 뭐 먹지?", "ko") and sfx("근데 오늘 뭐 먹지?", "ko") == []
    assert emph("でも、それでいいと思う。", "ja") == {}
    assert emph("근데 알고 보니 당첨이었어.", "ko")["근데"] == "twist"
    # でも split off by a pause looks at the next sentence
    srt = "1\n00:00:00,000 --> 00:00:00,600\nでも、\n\n2\n00:00:01,600 --> 00:00:03,000\n{}\n"
    lone = lambda s: [t for c in make_plan(transcript=srt.format(s), language="ja")["cards"]  # noqa: E731
                      for line in c["lines"] for t in line if t["text"] == "でも、"][0]["emphasis"]
    assert lone("味は普通だった。")["category"] == "twist"
    assert lone("まあいいか。") is None


# ---- other rule bugs found on the dev split (the last two were found on the test split, after the frozen run)


def test_polite_ending_is_not_elongation():
    assert emph("오늘은 기분이 좋아요.", "ko") == {}
    assert emph("어제 친구를 만났어요.", "ko") == {}


def test_closing_tilde_is_not_elongation():
    assert emph("잘 다녀오세요~", "ko") == {} and emph("お疲れ〜", "ja") == {}


def test_clock_date_age_floor_and_only_n_are_not_news():
    assert emph("4시에 출발해요.", "ko") == {} and emph("3월 1일은 쉬어요.", "ko") == {}
    assert emph("동생은 아홉 살이에요.", "ko") == {} and emph("사무실은 7층이에요.", "ko") == {}
    assert emph("8時に起きた。", "ja") == {} and emph("3個だけ買った。", "ja") == {}
    assert emph("4시에 출발이야!", "ko") == {"4시에": "number"}  # an exclamation still counts


def test_tokorode_topic_change_is_not_twist():
    assert emph("ところで、昼ごはんは？", "ja").get("ところで、") is None


def test_sasil_noun_is_not_twist():
    assert emph("그 말은 사실이 아니야.", "ko") == {}


def test_byeollo_before_negative_is_not_failure():
    assert emph("별로 안 비싸요.", "ko") == {}
    assert emph("서비스는 별로였어요.", "ko")["별로였어요."] == "failure"


def test_wa_verb_is_not_exclaim():
    assert emph("얼른 와!", "ko") == {"와!": "shout"}


def test_jinjja_noun_is_not_exclaim():
    assert emph("진짜 주소가 어디야?", "ko") == {"어디야?": "question"}


def test_stem_inside_longer_word_is_not_exclaim():
    assert emph("神戸に住んでいる。", "ja") == {}
    assert emph("制限を超えた。", "ja") == {}


def test_katte_is_not_success():
    assert emph("勝手に決めないで。", "ja") == {}


def test_dame_prohibition_is_not_failure():
    assert emph("触ったらダメだよ。", "ja") == {}


def test_greeting_interjection_is_not_exclaim():
    assert sfx("ありがとう！", "ja") == []


def test_conditional_or_wish_success_is_not_success():
    assert emph("합격하면 여행 가자.", "ko") == {} and emph("꼭 합격하고 싶어요.", "ko") == {}
    assert emph("優勝したら泣くと思う。", "ja") == {}


def test_lone_intensifier_gets_no_sfx():
    assert sfx("超眠い！", "ja") == [] and sfx("すごく寒い。", "ja") == []
    assert emph("진짜 대박이다!", "ko")["진짜"] == "exclaim"


def test_counter_after_a_noun_in_the_same_bunsetsu_is_found():
    assert emph("毎晩9時に寝る。", "ja") == {}


def test_counter_does_not_chain_onto_a_dependent_noun():
    assert emph("문제는 월세가 50만 원이라는 거야.", "ko") == {"50만": "number", "원이라는": "number"}
