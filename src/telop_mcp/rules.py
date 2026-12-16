"""Deterministic emphasis rules (the default 'director' when the calling model gives no cues).

Each rule tags caption units with an emphasis category. Categories are a small fixed vocabulary shared by the
styles (colour / scale / animation per preset) and the SFX mapping:

    twist       turn of the story: 근데 / 사실 / 알고 보니 / 実は / まさか / なんと
    exclaim     reaction words: 대박 / 미쳤다 / 헐 / ヤバい / マジ / すごい
    number      numbers, money, ranks (money is strongest)
    failure     things going wrong or a letdown: 망했다 / 실패 / 終わった / 普通
    success     wins: 성공 / 당첨 / 합격 / 優勝 / 最高
    laugh       ㅋㅋ / ㅎㅎ / 하하 / www / 笑
    elongation  stretched sounds: 진짜아아 / すごーい / ！！！
    question    a sentence ending in ?
    shout       a sentence ending in ! that has nothing stronger in it

The lexicons are plain regular expressions so a caller can read, extend (``keywords``) or switch them off
(``disable_rules``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .units import Sentence, Unit

CATEGORIES = ["twist", "exclaim", "number", "failure", "success", "laugh", "elongation", "question", "shout"]
CATEGORY_DOC = {
    "twist": "turn of the story (근데, 사실, 알고 보니 / 実は, まさか, なんと)",
    "exclaim": "reaction words (대박, 미쳤다, 헐 / ヤバい, マジ, すごい); sentence-initial interjections",
    "number": "numbers, ranks; money and amounts are strength 3",
    "failure": "things going wrong or a letdown (망했다, 실패 / 終わった, 普通)",
    "success": "wins (성공, 당첨, 합격 / 優勝, 最高)",
    "laugh": "laughter (ㅋㅋ, 하하 / www, 笑)",
    "elongation": "stretched sounds (진짜아아, すごーい, !!!)",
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
        "failure": [r"망했", r"망함", r"폭망", r"망쳤", r"^실패", r"탈락", r"떨어졌", r"틀렸", r"날렸", r"날아갔",
                    r"^꽝", r"^최악", r"ㅠㅠ", r"ㅜㅜ", r"^별로", r"^꿈이었"],
        "success": [r"성공", r"합격", r"당첨", r"우승", r"^1등", r"^일등", r"^최고", r"역대급", r"대성공"],
        "laugh": [r"[ㅋㅎ]{2,}", r"^(하|크|키|흐|히|푸)\1{1,}", r"^푸하하", r"^깔깔"],
    },
    "ja": {
        "twist": [r"^実は", r"^まさか", r"^なんと", r"^ところが", r"^しかし", r"^でも", r"^なのに", r"^結局", r"^突然",
                  r"^意外", r"^驚くことに", r"と思いきや", r"^だが", r"^ところで"],
        "exclaim": [r"^ヤバ", r"^やば", r"^マジ", r"^まじ", r"^すご", r"^スゴ", r"^すげ", r"^えっ", r"^ええ[!！?？]",
                    r"^うそ", r"^ウソ", r"^嘘", r"^うわ", r"^わあ", r"^おお", r"^神", r"^衝撃", r"^ガチ", r"^本当に",
                    r"^ほんとに", r"^めっちゃ", r"^超"],
        "failure": [r"失敗", r"終わ", r"オワ", r"^ダメ", r"^だめ", r"落ち", r"^最悪", r"^ミス", r"ボロボロ", r"やらかし",
                    r"^残念", r"^普通", r"^微妙", r"がっかり"],
        "success": [r"成功", r"合格", r"当選", r"優勝", r"^一位", r"^1位", r"^最高", r"大当たり", r"^勝"],
        "laugh": [r"[wｗ]{2,}$", r"^笑$", r"[（(]笑[)）]", r"^草$", r"^(は|ハ){3,}", r"^あはは", r"^ふふ"],
    },
}

MONEY = {"ko": r"(원|만|억|조|달러|엔|₩|\$|%|퍼센트)", "ja": r"(円|万|億|兆|ドル|％|%)"}
RANK = {"ko": r"(등|위|배|번째)", "ja": r"(位|倍|番目)"}
ELONGATION = [r"([^.…\s。、,])\1{2,}", r"[가-힣][아어오우으이에애야요]{2,}", r"[~〜]", r"ー{2,}", r"っ{2,}", r"[!！]{2,}", r"[?？]{2,}"]

# counters / units written as a separate word after a number (이십억 원, 한 장, 3 개)
COUNTER_KO = re.compile(r"^(원|장|개|명|등|위|번|살|시간|시|분|초|배|층|점|마리|권|대|잔|병|그릇|달러|엔|킬로|키로|미터|퍼센트|%)")

STRENGTH = {"twist": 2, "exclaim": 2, "number": 2, "failure": 2, "success": 2, "laugh": 1, "elongation": 2,
            "question": 1, "shout": 1}
WEAK = {"진짜", "本当に", "ほんとに", "めっちゃ", "超"}  # common fillers: strength 1


def _compact(s: str) -> str:
    return re.sub(r"[\s.,!?！？。、，…~〜\"'「」『』()（）]", "", s)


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


def analyse(sentences: list[Sentence], lang: str, keywords: dict[str, list[str]] | None = None,
            disable: set[str] | None = None) -> dict[int, Emphasis]:
    """Return {id(unit): Emphasis}. Units of one multi-unit phrase get the same ``phrase`` id."""
    disable = disable or set()
    lex = {k: list(v) for k, v in LEXICON.get(lang, LEXICON["ko"]).items()}
    for cat, pats in (keywords or {}).items():
        lex.setdefault(cat, []).extend(pats)
    out: dict[int, Emphasis] = {}
    phrase_id = 0

    def put(u: Unit, e: Emphasis) -> None:
        old = out.get(id(u))
        if old is None or PRIORITY.get(e.category, 99) < PRIORITY.get(old.category, 99) or (
                e.category == "elongation" and old.strength == 1 and old.category in ("exclaim", "shout")):
            out[id(u)] = e

    for s in sentences:
        units = s.units
        comp = [_compact(u.text) for u in units]
        # ---- lexicon rules (single unit, or two-unit phrases for patterns with a space)
        for cat, pats in lex.items():
            if cat in disable:
                continue
            for pat in pats:
                anchored = pat.startswith("^")
                body = pat[1:] if anchored else pat
                rx = re.compile(body.replace(" ?", "").replace(" ", ""))
                span2 = " " in body
                for i, u in enumerate(units):
                    hit = rx.match(comp[i]) if anchored else rx.search(comp[i])
                    if hit:
                        st = STRENGTH.get(cat, 2)
                        if hit.group(0) in WEAK:
                            st = 1
                        put(u, Emphasis(cat, st, f"{cat} word '{hit.group(0)}'"))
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
            for u in units:
                if _is_number_unit(u, lang):
                    if re.search(MONEY[lang], u.text):
                        put(u, Emphasis("number", 3, "money / amount"))
                    elif re.search(RANK[lang], u.text):
                        put(u, Emphasis("number", 2, "rank / multiplier"))
                    else:
                        put(u, Emphasis("number", 2, "number"))
            # a counter written as its own word belongs to the number: 이십억 원, 한 장 -> one phrase
            for i, u in enumerate(units[:-1]):
                e = out.get(id(u))
                nxt = units[i + 1]
                if e and e.category == "number" and id(nxt) not in out and (
                        nxt.tags[:1] == ["NNB"] or COUNTER_KO.match(nxt.text)):
                    phrase_id += 1
                    u.phrase = nxt.phrase = phrase_id
                    out[id(nxt)] = Emphasis("number", e.strength, e.reason + " (counter)")
        # ---- elongation
        if "elongation" not in disable:
            for u in units:
                if id(u) in out and out[id(u)].category == "laugh":
                    continue
                for pat in ELONGATION:
                    m = re.search(pat, u.text)
                    if m:
                        put(u, Emphasis("elongation", 2, f"stretched sound '{m.group(0)}'"))
                        break
        # ---- POS fallbacks: interjections
        if "exclaim" not in disable:
            for u in units[:1]:
                if id(u) not in out and (("IC" in u.tags and lang == "ko") or any(t.startswith("感動詞") for t in u.tags)):
                    put(u, Emphasis("exclaim", 1, "interjection"))
        # ---- sentence punctuation
        here = [out[id(u)] for u in units if id(u) in out]
        if s.end_punct and s.end_punct in "!！":
            if here:
                for u in units:
                    e = out.get(id(u))
                    if e and e.category not in ("laugh",) and e.strength < 3:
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
