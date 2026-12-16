"""Deterministic emphasis rules (the default 'director' when the calling model gives no cues).

Each rule tags caption units with an emphasis category. Categories are a small fixed vocabulary shared by the
styles (colour / scale / animation per preset) and the SFX mapping:

    twist       turn of the story: 근데 / 사실 / 알고 보니 / 実は / まさか / なんと
    exclaim     reaction words: 대박 / 미쳤다 / 헐 / ヤバい / マジ / すごい
    number      numbers, money, ranks (money is strongest)
    failure     things going wrong or a letdown: 망했다 / 실패 / 終わった / 普通でした
    success     wins: 성공 / 당첨 / 합격 / 優勝 / 最高
    laugh       ㅋㅋ / ㅎㅎ / 하하 / www / 笑
    elongation  stretched sounds: 진짜아아 / すごーい / ！！！
    question    a sentence ending in ?
    shout       a sentence ending in ! that has nothing stronger in it

The lexicons are plain regular expressions so a caller can read, extend (``keywords``) or switch them off
(``disable_rules``). Some built-in patterns carry a guard that reads the morphemes already attached to each unit
(kiwipiepy tags for Korean, UniDic POS / conjugation form for Japanese), so a stem only counts in the word and form
it was meant for (``GUARD_NOTES``). Caller keywords are plain regexes without guards.

These rules were checked against a small hand-labelled set (tests/fixtures/rules_heldout_*.tsv, measured with
scripts/bench_rules.py); they are a cheap default, not a general model of emphasis. Irony and context are the calling
model's job: pass ``emphasis`` hints.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .units import Sentence, Unit

CATEGORIES = ["twist", "exclaim", "number", "failure", "success", "laugh", "elongation", "question", "shout"]
CATEGORY_DOC = {
    "twist": "turn of the story (근데, 사실, 알고 보니 / 実は, まさか, なんと); a sentence-initial 근데 / でも only "
             "when the sentence (or, if it stands alone, the next one) has another emphasised word",
    "exclaim": "reaction words (대박, 미쳤다, 헐 / ヤバい, マジ, すごい); sentence-initial interjections",
    "number": "numbers, ranks; money and amounts are strength 3. Clock times, dates, ages, floors, room numbers "
              "and 'only N' (10분만, 5分だけ) are not emphasised unless the sentence ends with '!'",
    "failure": "things going wrong or a letdown (망했다, 실패 / 終わった, 普通でした); not in conditional or wish "
               "forms (실패하면, 꿈이었으면, 落ちたら)",
    "success": "wins (성공, 당첨, 합격 / 優勝, 最高); not in conditional or wish forms (합격하면, 優勝できたら)",
    "laugh": "laughter (ㅋㅋ, 하하 / www, 笑)",
    "elongation": "stretched sounds (진짜아아, すごーい, !!!); not polite endings (좋아요) or one closing '~'",
    "question": "last word of a sentence ending in ?",
    "shout": "last word of a sentence ending in ! when nothing else in it is emphasised",
}
# when a unit matches several rules the earlier category wins
PRIORITY = {c: i for i, c in enumerate(["twist", "number", "failure", "exclaim", "success", "laugh", "elongation",
                                        "question", "shout"])}


@dataclass
class Emphasis:
    category: str
    strength: int  # 1 (light) .. 3 (strongest)
    reason: str
    source: str = "rule"  # rule | caller

    def as_dict(self) -> dict:
        return {"category": self.category, "strength": self.strength, "reason": self.reason, "source": self.source}


# Patterns are matched against a unit's text with spaces and punctuation removed. A leading "^" means the match
# must start at the beginning of a unit; patterns that contain a space may span two units ("알고 보니").
LEXICON = {
    "ko": {
        "twist": [r"^근데", r"^그런데", r"^하지만", r"^그러나", r"^사실", r"^알고 ?보니", r"^알고 ?봤더니", r"^반전",
                  r"^결국", r"^갑자기", r"^의외로", r"^놀랍게도", r"^그랬더니", r"^그런데도"],
        "exclaim": [r"^대박", r"^헐$", r"^헐+[!?]*$", r"^미쳤", r"^미친", r"^레전드", r"^실화", r"^와+$", r"^우와+",
                    r"^세상에", r"^어머", r"^말도 ?안", r"^개쩔", r"^쩐다", r"^쩔어", r"^충격", r"^경악", r"^ㄷㄷ+",
                    r"^진짜"],
        # ^꿈이었 ("it was (all) a dream") is kept for the README demo; it also fires on "X가 꿈이었어요" (X was my
        # dream), which these rules cannot tell apart.
        "failure": [r"망했", r"망함", r"폭망", r"망쳤", r"^실패", r"탈락", r"떨어졌", r"틀렸", r"날렸", r"날아갔",
                    r"^꽝", r"^최악", r"ㅠㅠ", r"ㅜㅜ", r"^별로", r"^꿈이었"],
        "success": [r"성공", r"합격", r"당첨", r"우승", r"^1등", r"^일등", r"^최고", r"역대급", r"대성공"],
        "laugh": [r"[ㅋㅎ]{2,}", r"^(하|크|키|흐|히|푸)\1{1,}", r"^푸하하", r"^깔깔"],
    },
    "ja": {
        "twist": [r"^実は", r"^まさか", r"^なんと", r"^ところが", r"^しかし", r"^でも", r"^なのに", r"^結局", r"^突然",
                  r"^意外", r"^驚くことに", r"と思いきや", r"^だが"],
        "exclaim": [r"^ヤバ", r"^やば", r"^マジ", r"^まじ", r"^すご", r"^スゴ", r"^すげ", r"^えっ", r"^ええ[!！?？]",
                    r"^うそ", r"^ウソ", r"^嘘", r"^うわ", r"^わあ", r"^おお", r"^神", r"^衝撃", r"^ガチ", r"^本当に",
                    r"^ほんとに", r"^めっちゃ", r"^超"],
        "failure": [r"失敗", r"終わ", r"オワ", r"^ダメ", r"^だめ", r"落ち", r"^最悪", r"^ミス", r"ボロボロ", r"やらかし",
                    r"^残念", r"^普通", r"^微妙", r"がっかり"],
        "success": [r"成功", r"合格", r"当選", r"優勝", r"^一位", r"^1位", r"^最高", r"大当たり", r"^勝"],
        "laugh": [r"[wｗ]{2,}$", r"^笑$", r"[（(]笑[)）]", r"^草$", r"^(は|ハ){3,}", r"^あはは", r"^ふふ"],
    },
}

# what each guarded built-in pattern requires (the guards themselves are in _GUARDS below)
GUARD_NOTES = {
    "ko": {
        "^사실": "the adverb 사실 (or 사실은), not the noun in 사실이야 / 사실 확인",
        "^별로": "a predicate (별로였어요, sentence-final 별로), not the adverb in 별로 안 멀어요",
        "^와+$": "the interjection 와, not the verb in 빨리 와!",
        "^진짜": "the adverb 진짜, not the noun in 진짜 이름 / 진짜야",
        "failure, success": "not in conditional, purpose or wish forms (-면, -으면, -려면, -다면, -ㄹ, -고 싶다)",
    },
    "ja": {
        "落ち": "the verb 落ちる in perfective (落ちた, 落ちました, 落ちてしまった) or terminal (落ちる) form; "
                "not 落ち着く, 落ち葉, 落ちたら",
        "終わ": "the verb 終わる in perfective (終わった) or terminal (終わる) form; not 終わってから, "
                "終わったら, 終わった後, 終わり",
        "^普通, ^微妙": "a verdict (普通でした, 微妙だった, sentence-final 普通), not 普通に / 普通の / 普通は / "
                       "普通じゃない / 微妙に",
        "^ダメ, ^だめ": "not a prohibition after a conditional (走ったらダメ, 食べちゃダメ)",
        "^勝": "the verb 勝つ (or 勝利, 勝ち), not 勝手",
        "exclaim": "the stem must be a whole word, an adjective, interjection, adverb or prefix (すごい, 神対応, 超), "
                   "not the start of a longer noun or verb (神社, すごろく, 超える)",
        "failure, success": "not in conditional or concessive forms (〜たら, 〜れば, 〜ても)",
    },
}

MONEY = {"ko": r"(원|억|조|달러|엔|₩|\$|%|퍼센트)", "ja": r"(円|万|億|兆|ドル|％|%)"}  # ko 만: numeral only, see _is_money
RANK = {"ko": r"(등|위|배|번째)", "ja": r"(位|倍|番目)"}
ELONGATION = [r"([^.…\s。、,])\1{2,}", r"[~〜]{2,}", r"ー{2,}", r"っ{2,}", r"[!！]{2,}", r"[?？]{2,}"]

# counters / units written as a separate word after a number (이십억 원, 한 장, 3 개)
COUNTER_KO = re.compile(r"^(원|장|개|명|등|위|번|살|시간|시|분|초|배|층|점|마리|권|대|잔|병|그릇|달러|엔|킬로|키로|미터|퍼센트|%)")
# counters of clock times, dates, ages, floors, room / exit / platform numbers: routine, not news (3시에, 5월 5일)
ROUTINE_COUNTERS = {"ko": {"시", "월", "살", "세", "층", "호", "교시", "학년", "쪽"},
                    "ja": {"時", "月", "歳", "才", "階", "番線", "号室", "号車", "年生"}}
LIMITING = {"ko": {"만", "마다"}, "ja": {"だけ", "しか", "おき", "ごと"}}  # "only N", "every N"
SALIENT_BEFORE = {"ko": {"무려", "겨우", "고작", "불과", "자그마치", "단"}, "ja": {"なんと", "たった", "わずか", "実に"}}

STRENGTH = {"twist": 2, "exclaim": 2, "number": 2, "failure": 2, "success": 2, "laugh": 1, "elongation": 2,
            "question": 1, "shout": 1}
WEAK = {"진짜", "本当に", "ほんとに", "めっちゃ", "超", "すごく"}  # common intensifiers: strength 1
# general adversative connectives: a twist only when the sentence delivers something (see _connective_has_payoff)
CONNECTIVES = {"ko": {"근데", "그런데", "하지만", "그러나"}, "ja": {"でも", "しかし", "だが"}}
# what happens to a 근데 / でも with no payoff: "drop" (no emphasis), "light" (strength 1, so no SFX) or "keep".
# Chosen on the dev split by emphasis micro-F1 with SFX precision not lower (docs/features/rules-precision.md).
_LONE_CONNECTIVE = "drop"
# interjections that are greetings or back-channel, not reactions
GREETINGS = {"ko": {"네", "예", "아니요", "아뇨", "응", "음", "저기", "안녕"},
             "ja": {"ありがとう", "おはよう", "こんにちは", "こんばんは", "さようなら", "すみません", "ごめん",
                    "ごめんなさい", "はい", "いいえ", "うん", "ええと", "えーと", "あの", "おやすみ"}}


def _compact(s: str) -> str:
    return re.sub(r"[\s.,!?！？。、，…~〜\"'「」『』()（）]", "", s)


# ----------------------------------------------------------------------------- morpheme helpers


def _ja(tag: str) -> tuple[str, str, str]:
    """UniDic tag 'pos1-pos2-cForm' (cForm may itself contain '-') -> (pos1, pos2, cForm)."""
    p = tag.split("-", 2) + ["", ""]
    return p[0], p[1], p[2]


def _ja_conditional(morphs: list[tuple[str, str]], start: int = 0) -> bool:
    """〜たら / 〜れば / 〜なら (仮定形), 〜ば, 〜ても: the event is hypothetical or conceded, not asserted."""
    ms = morphs[start:]
    for k, (m, t) in enumerate(ms):
        p1, p2, cf = _ja(t)
        if cf.startswith("仮定形"):
            return True
        if p1 == "助詞" and p2 == "接続助詞" and (
                m == "ば" or (m in ("て", "で") and k + 1 < len(ms) and ms[k + 1][0] == "も")):
            return True
    return False


_KO_IRREALIS_EC = {"면", "으면", "려면", "으려면", "다면", "라면", "ㄴ다면", "는다면"}


def _ko_irrealis(units: list[Unit], i: int) -> bool:
    """-면 / -으면 / -려면 / -다면 (conditional, purpose), -ㄹ (future / possibility: 합격할 수), -고 싶다 (wish)."""
    u = units[i]
    for m, t in u.morphs:
        if t == "EC" and m in _KO_IRREALIS_EC:
            return True
        if t == "ETM" and m in ("ᆯ", "ㄹ", "을"):
            return True
    if u.morphs and u.morphs[-1] == ("고", "EC") and i + 1 < len(units) and units[i + 1].morphs[:1] and \
            units[i + 1].morphs[0][0] == "싶":
        return True
    return False


def _ja_verb_done(units: list[Unit], i: int, surfaces: tuple[str, ...]) -> bool:
    """A verb (by surface of its stem) in perfective (〜た, 〜ました, 〜てしまった) or terminal (終止形) form."""
    ms = units[i].morphs
    for k, (m, t) in enumerate(ms):
        p1, _, cf = _ja(t)
        if p1 != "動詞" or m not in surfaces:
            continue
        if _ja_conditional(ms, k):
            return False
        if cf.startswith("終止形"):
            return True
        j = k + 1
        while j < len(ms):  # bridges: polite まし, completive て+しまっ / ちゃっ
            mj, tj = ms[j]
            if mj == "まし" and tj.startswith("助動詞"):
                j += 1
            elif mj in ("て", "で") and j + 1 < len(ms) and ms[j + 1][0] in ("しまっ", "しまい", "ちゃっ", "じゃっ"):
                j += 2
            elif mj in ("ちゃっ", "じゃっ"):
                j += 1
            else:
                break
        if j < len(ms):
            p1j, _, cfj = _ja(ms[j][1])
            return ms[j][0] in ("た", "だ") and p1j == "助動詞" and cfj.startswith("終止形")
        return False
    return False


def _ja_verdict(units: list[Unit], i: int, stem: str) -> bool:
    """普通 / 微妙 as a verdict: followed by a copula (だ, です, でした, だった) or ending the sentence."""
    ms = units[i].morphs
    k = next((k for k, (m, _) in enumerate(ms) if m == stem), None)
    if k is None:
        return False
    rest = [(m, t) for m, t in ms[k + 1:] if not t.startswith("補助記号")]
    if not rest:
        return i == len(units) - 1
    m, t = rest[0]
    return t.startswith("助動詞") and m in ("だ", "です", "でし", "だっ", "や")


def _ja_prohibition(units: list[Unit], i: int) -> bool:
    """走ったら|ダメ, 食べちゃ|ダメ, 触っては|ダメ: ダメ after a conditional or て(は) form is a prohibition."""
    if i == 0:
        return False
    prev = [(m, t) for m, t in units[i - 1].morphs if not t.startswith("補助記号")]
    if not prev:
        return False
    m, t = prev[-1]
    if _ja(t)[2].startswith("仮定形") or m in ("ちゃ", "じゃ", "ては", "では"):
        return True
    return m == "は" and len(prev) > 1 and prev[-2][0] in ("て", "で")


def _ja_word_start(u: Unit, hit: str) -> bool:
    """The exclaim stem is a whole word or starts an adjective / interjection / adverb / prefix (すごい, 神|対応, 超),
    not a longer noun or verb that happens to start with it (神社, すごろく, 超える)."""
    ms = [(m, t) for m, t in u.morphs if not t.startswith("補助記号")]
    if not ms:
        return True
    m, t = ms[0]
    return len(m) <= len(hit) or _ja(t)[0] in ("形容詞", "感動詞", "副詞", "形状詞", "接頭辞", "連体詞")


def _first(u: Unit) -> tuple[str, str]:
    return u.morphs[0] if u.morphs else ("", "")


# guards per (language, built-in pattern): (units, index, match) -> keep the hit?
def _ko_sasil(us: list[Unit], i: int, h: str) -> bool:
    """사실 as the adverb "actually" (사실/MAG, 사실은), not the noun "fact" (사실이야, 사실이 아니에요, 사실 확인)."""
    ms = us[i].morphs
    if not ms:
        return True
    return ms[0][1] == "MAG" or (ms[0][1] == "NNG" and len(ms) > 1 and ms[1] in (("은", "JX"), ("는", "JX")))


_GUARDS = {
    ("ko", r"^사실"): _ko_sasil,
    ("ko", r"^별로"): lambda us, i, h: not us[i].morphs or i == len(us) - 1 or any(
        t == "VCP" for _, t in us[i].morphs),
    ("ko", r"^와+$"): lambda us, i, h: not us[i].morphs or _first(us[i])[1] == "IC",
    ("ko", r"^진짜"): lambda us, i, h: not us[i].morphs or _first(us[i])[1] == "MAG",
    ("ja", r"落ち"): lambda us, i, h: not us[i].morphs or _ja_verb_done(us, i, ("落ち", "落ちる")),
    ("ja", r"終わ"): lambda us, i, h: not us[i].morphs or _ja_verb_done(us, i, ("終わっ", "終わる", "終わり")),
    ("ja", r"^普通"): lambda us, i, h: not us[i].morphs or _ja_verdict(us, i, "普通"),
    ("ja", r"^微妙"): lambda us, i, h: not us[i].morphs or _ja_verdict(us, i, "微妙"),
    ("ja", r"^ダメ"): lambda us, i, h: not _ja_prohibition(us, i),
    ("ja", r"^だめ"): lambda us, i, h: not _ja_prohibition(us, i),
    ("ja", r"^勝"): lambda us, i, h: not us[i].morphs or _ja(_first(us[i])[1])[0] == "動詞" or
    _first(us[i])[0] in ("勝利", "勝ち"),
}


def _guard(lang: str, cat: str, pat: str, units: list[Unit], i: int, hit: str) -> bool:
    g = _GUARDS.get((lang, pat))
    if g is not None and not g(units, i, hit):
        return False
    if cat in ("failure", "success") and units[i].morphs:
        if lang == "ko" and _ko_irrealis(units, i):
            return False
        if lang == "ja" and _ja_conditional(units[i].morphs):
            return False
    if lang == "ja" and cat == "exclaim" and units[i].morphs and not _ja_word_start(units[i], hit):
        return False
    return True


# ----------------------------------------------------------------------------- numbers


def _is_number_unit(u: Unit, lang: str) -> bool:
    if lang == "ko":
        tags = u.tags
        if "SN" in tags:
            return True
        if "NR" in tags:
            # 한/두/세 as determiners are MM, so NR here is a real numeral (일등, 이십억)
            return True
        return bool(re.search(r"\d", u.text))
    if re.search(r"[0-9０-９]", u.text):
        return True
    numerals = "".join(m for m, t in u.morphs if t.startswith("名詞-数詞"))
    # 一杯 / 一人 are idioms more often than numbers: need two numeral characters or a money/rank suffix
    return len(numerals) >= 2 or bool(numerals and re.search(MONEY["ja"] + "|" + RANK["ja"], u.text))


def _is_money(u: Unit, lang: str) -> bool:
    if re.search(MONEY[lang], u.text):
        return True
    # Korean 만 is money / amount only as the numeral (3만, 오십만, 만 원), not the particle "only" (10분만, 하나만)
    return lang == "ko" and any(t == "NR" and "만" in m for m, t in u.morphs)


def _number_tail(units: list[Unit], i: int, lang: str) -> list[str]:
    """Morphemes right after the last numeral of units[i] (counter, particles); a counter written as its own word
    counts. Words before the numeral in the same bunsetsu (毎朝|7時に) are not the counter."""
    def is_num(t: str) -> bool:
        return t in ("SN", "NR") or t.startswith("名詞-数詞")

    def strip(ms: list[tuple[str, str]]) -> list[str]:
        return [m for m, t in ms if not (t in ("SF", "SP") or t.startswith("補助記号"))]

    ms = units[i].morphs
    last = max((k for k, (_, t) in enumerate(ms) if is_num(t)), default=-1)
    words = strip(ms[last + 1:])
    if not words and i + 1 < len(units):
        nxt = units[i + 1]
        if nxt.morphs and (nxt.morphs[0][1] == "NNB" or (lang == "ko" and COUNTER_KO.match(nxt.text))):
            words = strip(nxt.morphs)
    return words


def _is_routine_number(units: list[Unit], i: int, lang: str, end_punct: str) -> bool:
    """Clock times, dates, ages, floors, room / exit numbers and 'only N' / 'every N' are routine, not news
    (3시에 만나요, 5월 5일, 10분만 기다려 주세요, 5分だけ待って), unless the sentence ends with '!' or a word like
    무려 / なんと comes right before. Money is never routine (see the caller)."""
    if end_punct and end_punct in "!！":
        return False
    if i > 0 and _compact(units[i - 1].text) in SALIENT_BEFORE[lang]:
        return False
    words = _number_tail(units, i, lang)
    if not words:
        return False
    if any(m in LIMITING[lang] for m in words) or words[0] in ROUTINE_COUNTERS[lang]:
        return True
    if words[0] in ("일", "日"):  # a date (5월 5일, 25일에, 4月12日), not a count of days (3일 동안)
        near = [m for k in (i - 1, i) if k >= 0 for m, _ in units[k].morphs]
        return any(m in ("월", "月") for m in near) or (len(words) > 1 and words[1] in ("에", "은", "는", "に", "は"))
    nxt = units[i + 1] if i + 1 < len(units) else None
    # 2번 출구, 3번 버스: a label, not "three times"
    return lang == "ko" and words == ["번"] and nxt is not None and nxt.morphs[:1] != [] and nxt.morphs[0][1] == "NNG"


# ----------------------------------------------------------------------------- elongation

# vowel index (0..20) of a Hangul syllable -> vowels that a stretch of it is written with (짜 -> 아, 요 -> 오)
_TAIL = {0: {0}, 2: {0}, 9: {0}, 1: {1, 5}, 3: {1, 5}, 10: {1, 5}, 4: {4}, 6: {4}, 14: {4}, 5: {5, 1}, 7: {5, 1},
         15: {5, 1}, 11: {5, 1}, 8: {8}, 12: {8}, 13: {13}, 17: {13}, 18: {18}, 16: {20}, 19: {20}, 20: {20}}


def _bare_vowel(c: str) -> int | None:
    """Vowel index of a syllable written with the silent initial ㅇ and no final consonant (아, 어, 요 ...)."""
    if not ("가" <= c <= "힣"):
        return None
    o = ord(c) - 0xAC00
    return o // 28 % 21 if o // 588 == 11 and o % 28 == 0 else None


def _ko_stretch(text: str) -> str | None:
    """진짜아아, 배고파아아아: a syllable followed by at least two bare vowels that repeat its own vowel.
    Polite endings (좋아요, 었어요, 이에요) mix vowels and are not stretches."""
    for i, c in enumerate(text):
        if not ("가" <= c <= "힣"):
            continue
        tail = _TAIL[(ord(c) - 0xAC00) // 28 % 21]
        j = i + 1
        while j < len(text) and _bare_vowel(text[j]) in tail:
            j += 1
        if j - i - 1 >= 2:
            return text[i:j]
    return None


def _elongation(units: list[Unit], k: int, lang: str) -> str | None:
    u = units[k]
    for pat in ELONGATION:
        m = re.search(pat, u.text)
        if m:
            return m.group(0)
    if lang == "ko":
        s = _ko_stretch(u.text)
        if s:
            return s
    m = re.search(r"[~〜]", u.text)
    # one '~' closing the sentence is a soft, sing-song tone (안녕하세요~, おはよう〜), not a stretched sound
    if m and (k < len(units) - 1 or _compact(u.text[m.end():])):
        return m.group(0)
    return None


# ----------------------------------------------------------------------------- connectives


def _connective_has_payoff(sents: list[Sentence], si: int, out: dict[int, Emphasis]) -> bool:
    """A sentence-initial 근데 / でも counts as a twist only if the sentence delivers something: another emphasised
    word that is not a question, a shout or a light intensifier. A connective standing alone (split off by a pause)
    looks at the next sentence."""
    s = sents[si]
    rest = s.units[1:] if len(s.units) > 1 else (sents[si + 1].units if si + 1 < len(sents) else [])
    for u in rest:
        e = out.get(id(u))
        if e and e.category not in ("question", "shout") and e.strength >= 2:
            return True
    return False


# ----------------------------------------------------------------------------- main


def analyse(sentences: list[Sentence], lang: str, keywords: dict[str, list[str]] | None = None,
            disable: set[str] | None = None) -> dict[int, Emphasis]:
    """Return {id(unit): Emphasis}. Units of one multi-unit phrase get the same ``phrase`` id."""
    disable = disable or set()
    builtin = LEXICON.get(lang, LEXICON["ko"])
    lex = {k: list(v) for k, v in builtin.items()}
    for cat, pats in (keywords or {}).items():
        lex.setdefault(cat, []).extend(pats)
    out: dict[int, Emphasis] = {}
    weak: set[int] = set()  # units emphasised only as a light intensifier
    phrase_id = 0

    def put(u: Unit, e: Emphasis) -> None:
        old = out.get(id(u))
        if old is None or PRIORITY.get(e.category, 99) < PRIORITY.get(old.category, 99) or (
                e.category == "elongation" and old.strength == 1 and old.category in ("exclaim", "shout")):
            out[id(u)] = e
            weak.discard(id(u))

    # ---------------- word rules
    for s in sentences:
        units = s.units
        comp = [_compact(u.text) for u in units]
        # ---- lexicon rules (single unit, or two-unit phrases for patterns with a space)
        for cat, pats in lex.items():
            if cat in disable:
                continue
            n_builtin = len(builtin.get(cat, []))
            for pi, pat in enumerate(pats):
                guarded = pi < n_builtin  # caller keywords are plain regexes
                anchored = pat.startswith("^")
                body = pat[1:] if anchored else pat
                rx = re.compile(body.replace(" ?", "").replace(" ", ""))
                span2 = " " in body
                for i, u in enumerate(units):
                    hit = rx.match(comp[i]) if anchored else rx.search(comp[i])
                    if hit:
                        if guarded and not _guard(lang, cat, pat, units, i, hit.group(0)):
                            continue
                        st = STRENGTH.get(cat, 2)
                        is_weak = cat == "exclaim" and (hit.group(0) in WEAK or (
                            lang == "ja" and u.morphs and u.morphs[0][0] in WEAK))
                        if is_weak:
                            st = 1
                        e = Emphasis(cat, st, f"{cat} word '{hit.group(0)}'")
                        put(u, e)
                        if is_weak and out.get(id(u)) is e:
                            weak.add(id(u))
                    elif span2 and i + 1 < len(units):
                        joined = comp[i] + comp[i + 1]
                        h2 = rx.match(joined)
                        if h2 and len(h2.group(0)) > len(comp[i]):
                            phrase_id += 1
                            for v in (u, units[i + 1]):
                                v.phrase = phrase_id
                                put(v, Emphasis(cat, STRENGTH.get(cat, 2), f"{cat} phrase '{h2.group(0)}'"))
        # ---- numbers
        if "number" not in disable:
            for i, u in enumerate(units):
                if _is_number_unit(u, lang):
                    money = _is_money(u, lang)
                    if not money and _is_routine_number(units, i, lang, s.end_punct):
                        continue
                    if money:
                        put(u, Emphasis("number", 3, "money / amount"))
                    elif re.search(RANK[lang], u.text):
                        put(u, Emphasis("number", 2, "rank / multiplier"))
                    else:
                        put(u, Emphasis("number", 2, "number"))
            # a counter written as its own word belongs to the number: 이십억 원, 한 장 -> one phrase. Only the
            # numeral's own unit takes a counter: 30만 원이라는 | 거예요 is not a second counter.
            counters: set[int] = set()
            for i, u in enumerate(units[:-1]):
                e = out.get(id(u))
                nxt = units[i + 1]
                if e and e.category == "number" and id(u) not in counters and id(nxt) not in out and (
                        nxt.tags[:1] == ["NNB"] or COUNTER_KO.match(nxt.text)):
                    phrase_id += 1
                    u.phrase = nxt.phrase = phrase_id
                    out[id(nxt)] = Emphasis("number", e.strength, e.reason + " (counter)")
                    counters.add(id(nxt))
        # ---- elongation
        if "elongation" not in disable:
            for k, u in enumerate(units):
                if id(u) in out and out[id(u)].category == "laugh":
                    continue
                m = _elongation(units, k, lang)
                if m:
                    put(u, Emphasis("elongation", 2, f"stretched sound '{m}'"))
        # ---- POS fallbacks: interjections (not greetings: ありがとう！, 네)
        if "exclaim" not in disable:
            for u in units[:1]:
                interjection = ("IC" in u.tags and lang == "ko") or any(t.startswith("感動詞") for t in u.tags)
                if id(u) not in out and interjection and _first(u)[0] not in GREETINGS[lang]:
                    put(u, Emphasis("exclaim", 1, "interjection"))

    # ---------------- sentence rules
    for si, s in enumerate(sentences):
        units = s.units
        # a sentence-initial 근데 / でも without anything after it is talk, not a turn of the story
        first = out.get(id(units[0]))
        if first and first.category == "twist" and units[0].phrase is None and \
                _compact(units[0].text) in CONNECTIVES.get(lang, set()) and \
                not _connective_has_payoff(sentences, si, out):
            if _LONE_CONNECTIVE == "drop":
                del out[id(units[0])]
            elif _LONE_CONNECTIVE == "light":
                first.strength = 1
        # ---- sentence punctuation
        here = [out[id(u)] for u in units if id(u) in out]
        if s.end_punct and s.end_punct in "!！":
            if here:
                # a lone intensifier (超美味しい！, 진짜 좋다!) stays light; next to a stronger word it rises too
                strong = any(id(u) in out and id(u) not in weak for u in units)
                for u in units:
                    e = out.get(id(u))
                    if e and e.category not in ("laugh",) and e.strength < 3 and strong:
                        e.strength += 1
                        e.reason += " + '!'"
            elif "shout" not in disable:
                put(units[-1], Emphasis("shout", 1, "sentence ends with '!'"))
        elif s.end_punct and s.end_punct in "?？" and "question" not in disable:
            if id(units[-1]) not in out:
                put(units[-1], Emphasis("question", 1, "sentence ends with '?'"))
        # neighbouring units with the same category read as one phrase (근데 + 알고 보니, 진짜 + 미쳤다 stay apart)
        for a, b in zip(units, units[1:]):
            ea, eb = out.get(id(a)), out.get(id(b))
            if ea and eb and ea.category == eb.category and ea.category in ("twist", "number", "failure", "success"):
                if a.phrase is None and b.phrase is None:
                    phrase_id += 1
                    a.phrase = b.phrase = phrase_id
                elif a.phrase is None:
                    a.phrase = b.phrase
                elif b.phrase is None:
                    b.phrase = a.phrase
                else:
                    old = b.phrase
                    for v in units:
                        if v.phrase == old:
                            v.phrase = a.phrase
    return out
