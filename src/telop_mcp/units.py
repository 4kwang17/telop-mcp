"""Sentences and caption units (Korean eojeol / Japanese bunsetsu) on top of a :class:`Timeline`.

Korean: units are space-separated eojeol; kiwipiepy morphemes are attached to each one (numbers, particles,
adnominal endings drive emphasis and line-break costs). Japanese: fugashi + unidic-lite tokens are grouped into
bunsetsu (an independent word plus the particles / auxiliaries / suffixes that follow it), so a line never breaks
between a word and its particle.
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass, field

from .timeline import SENT_END, Timeline, _is_hangul

CLOSERS = "」』)）\"'”’】"
OPENERS = "「『(（\"'“‘【"


@dataclass
class Unit:
    text: str
    a: int  # char offsets into the timeline text
    b: int
    start: float
    end: float
    space_after: bool = False
    morphs: list[tuple[str, str]] = field(default_factory=list)  # (surface, tag)
    gap_after: float = 0.0
    phrase: int | None = None  # units of one multi-unit emphasis phrase share an id
    speaker: str | None = None  # diarization / script-prefix label; a sentence never mixes speakers

    @property
    def tags(self) -> list[str]:
        return [t for _, t in self.morphs]


@dataclass
class Sentence:
    units: list[Unit]
    end_punct: str

    @property
    def text(self) -> str:
        return "".join(u.text + (" " if u.space_after else "") for u in self.units).strip()

    @property
    def speaker(self) -> str | None:
        return self.units[0].speaker if self.units else None


def detect_language(text: str) -> str:
    hangul = sum(1 for c in text if _is_hangul(c))
    kana = sum(1 for c in text if "぀" <= c <= "ヿ")
    cjk = sum(1 for c in text if "一" <= c <= "鿿")
    if hangul >= max(kana, 1) or (hangul and not kana and not cjk):
        return "ko"
    if kana or cjk:
        return "ja"
    return "ko"


@functools.lru_cache(maxsize=1)
def _kiwi():
    try:
        from kiwipiepy import Kiwi

        return Kiwi()
    except Exception:
        return None


@functools.lru_cache(maxsize=1)
def _tagger():
    try:
        import fugashi

        return fugashi.Tagger()
    except Exception:
        return None


# ----------------------------------------------------------------------------- sentence split


def split_sentences(tl: Timeline, pause: float = 0.5) -> list[tuple[int, int]]:
    """Char ranges [a, b) of sentences: sentence-final punctuation, hard breaks (newline / new cue + pause),
    pauses longer than ``pause`` seconds and a change of speaker end a sentence."""
    text = tl.text
    spk = tl.speakers
    out, a, n = [], 0, len(text)
    i = 0
    last_vis = None
    while i < n:
        c = text[i]
        if c == "\n":
            if a < i:
                out.append((a, i))
            a = i + 1
            i += 1
            last_vis = None
            continue
        if not c.isspace():
            if last_vis is not None:
                gap = tl.starts[i] - tl.ends[last_vis]
                hard = i in tl.hard_breaks or any(k in tl.hard_breaks for k in range(last_vis + 1, i + 1))
                turn = bool(spk) and spk[i] != spk[last_vis]
                if gap >= pause or (hard and gap >= 0.25) or turn:
                    out.append((a, last_vis + 1))
                    a = last_vis + 1
            last_vis = i
        if c in SENT_END and not (c == "." and 0 < i < n - 1 and text[i - 1].isdigit() and text[i + 1].isdigit()):
            j = i + 1
            while j < n and (text[j] in SENT_END or text[j] in CLOSERS):
                j += 1
            out.append((a, j))
            a = j
            last_vis = None
            i = j
            continue
        i += 1
    if a < n:
        out.append((a, n))
    res = []
    for a, b in out:
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if a < b:
            res.append((a, b))
    return res


# ----------------------------------------------------------------------------- units


def _mk_unit(tl: Timeline, a: int, b: int) -> Unit:
    vis = [i for i in range(a, b) if not tl.text[i].isspace()]
    s = tl.starts[vis[0]] if vis else tl.starts[a]
    e = tl.ends[vis[-1]] if vis else tl.ends[b - 1]
    spk = tl.speakers[vis[0] if vis else a] if tl.speakers else None
    return Unit(tl.text[a:b], a, b, s, max(s, e), speaker=spk)


def units_ko(tl: Timeline, a: int, b: int) -> list[Unit]:
    seg = tl.text[a:b]
    units = []
    for m in re.finditer(r"\S+", seg):
        u = _mk_unit(tl, a + m.start(), a + m.end())
        units.append(u)
    kiwi = _kiwi()
    if kiwi is not None and units:
        try:
            toks = kiwi.tokenize(seg)
        except Exception:
            toks = []
        for t in toks:
            pos = a + t.start
            for u in units:
                if u.a <= pos < u.b:
                    u.morphs.append((t.form, t.tag))
                    break
    for i, u in enumerate(units):
        u.space_after = i + 1 < len(units)
    return units


_FUNC = {"助詞", "助動詞", "接尾辞", "補助記号"}


def units_ja(tl: Timeline, a: int, b: int) -> list[Unit]:
    seg = tl.text[a:b]
    tagger = _tagger()
    if tagger is None:  # no analyser: chunk on punctuation and script changes
        units = [_mk_unit(tl, a + m.start(), a + m.end())
                 for m in re.finditer(r"[^\s、。！？!?]+[、。！？!?]*", seg)]
        return units
    toks = []
    pos = 0
    for w in tagger(seg):
        surf = w.surface
        k = seg.find(surf, pos)
        if k < 0:
            continue
        f = w.feature
        pos1 = getattr(f, "pos1", "") or ""
        pos2 = getattr(f, "pos2", "") or ""
        ctype = getattr(f, "cForm", "") or ""
        toks.append((k, k + len(surf), surf, pos1, pos2, ctype))
        pos = k + len(surf)
    groups: list[list[tuple]] = []
    for t in toks:
        k, _, surf, pos1, pos2, _ = t
        prev = groups[-1][-1] if groups else None
        attach = False
        if prev is not None:
            p_pos1, p_pos2, p_surf = prev[3], prev[4], prev[2]
            if pos1 in _FUNC and not (pos1 == "補助記号" and surf in OPENERS):
                attach = True
            elif p_pos1 == "接頭辞" or (p_pos1 == "補助記号" and p_surf in OPENERS):
                attach = True
            elif pos1 == "名詞" and p_pos1 == "名詞":
                attach = True  # compound nouns, number + counter (三千 円)
            elif pos1 in ("動詞", "形容詞") and pos2 == "非自立可能" and p_pos1 in ("名詞", "動詞", "助詞", "形状詞"):
                attach = True  # びっくり|し, 食べ|て|いる
            elif pos1 == "記号" and surf in CLOSERS:
                attach = True
            if seg[prev[1]:k].strip() == "" and seg[prev[1]:k] != "":
                attach = False  # explicit space in the text
        if attach:
            groups[-1].append(t)
        else:
            groups.append([t])
    units = []
    for g in groups:
        u = _mk_unit(tl, a + g[0][0], a + g[-1][1])
        u.morphs = [(t[2], f"{t[3]}-{t[4]}" + (f"-{t[5]}" if t[5] else "")) for t in g]
        units.append(u)
    for i, u in enumerate(units):
        u.space_after = i + 1 < len(units) and u.b < units[i + 1].a and tl.text[u.b:units[i + 1].a].strip() == ""
    return units


def build(tl: Timeline, language: str, pause: float = 0.5) -> list[Sentence]:
    sents = []
    for a, b in split_sentences(tl, pause):
        units = units_ko(tl, a, b) if language == "ko" else units_ja(tl, a, b)
        units = [u for u in units if u.text.strip()]
        if not units:
            continue
        # glue units that are only punctuation onto the previous one
        merged: list[Unit] = []
        for u in units:
            if merged and all(c in SENT_END + CLOSERS + "、，," for c in u.text.strip()):
                p = merged[-1]
                p.text = tl.text[p.a:u.b]
                p.b, p.end, p.space_after = u.b, max(p.end, u.end), u.space_after
                p.morphs += u.morphs
            else:
                merged.append(u)
        txt = tl.text[a:b].rstrip(CLOSERS)
        end_p = txt[-1] if txt and txt[-1] in SENT_END else ""
        sents.append(Sentence(merged, end_p))
    all_units = [u for s in sents for u in s.units]
    for i, u in enumerate(all_units):
        u.gap_after = max(0.0, all_units[i + 1].start - u.end) if i + 1 < len(all_units) else 0.0
    return sents
