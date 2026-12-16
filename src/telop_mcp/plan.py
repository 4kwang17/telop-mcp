"""plan_telop: transcript -> editable telop plan (cards, lines, emphasised words, SFX cues, ducks)."""

from __future__ import annotations

import re
from typing import Any

from . import layout, rules, styles, timeline, units
from .sfx import load_library
from .units import Sentence, Unit

PLAN_FORMAT = "telop-plan/1"

# ----------------------------------------------------------------------------- width estimate (em)


def em_width(text: str) -> float:
    w = 0.0
    for c in text:
        o = ord(c)
        if c == " ":
            w += 0.28
        elif c in "!?.,:;'\"|()[]":
            w += 0.34
        elif o < 0x2E80:
            w += 0.62 if (c.isalnum() or c in "%$#&@") else 0.45
        else:
            w += 1.0
    return w


# ----------------------------------------------------------------------------- line breaking


def _break_cost(u: Unit, nxt: Unit | None, lang: str) -> float:
    """Cost of ending a line after ``u`` (lower = better place to break)."""
    if nxt is None:
        return 0.0
    if u.phrase is not None and u.phrase == nxt.phrase:
        return 14.0
    text = u.text.rstrip()
    cost = 3.0
    if lang == "ko":
        tags = u.tags
        last = tags[-1] if tags else ""
        nxt_first = nxt.tags[0] if nxt.tags else ""
        if text and text[-1] in timeline.SENT_END + ",、，":
            cost = 0.0
        elif last.startswith("J") or last in ("EC", "EF", "SF", "SP"):
            cost = 0.5
        elif last == "MAJ" or (tags and tags[0] == "MAJ"):
            cost = 1.0
        elif last in ("ETM", "MM") or (tags and tags[-1] == "MM"):
            cost = 9.0  # adnominal / determiner binds to the next noun
        elif last.startswith("MA"):
            cost = 2.0
        numeric = "SN" in tags or "NR" in tags or any(ch.isdigit() for ch in text)
        if nxt_first in ("NNB", "VX", "XSN", "XSV", "XSA") or (numeric and rules.COUNTER_KO.match(nxt.text)):
            cost = max(cost, 10.0)  # 20억|원, 알고|보니, 한|장
    else:
        tags = u.tags
        last = tags[-1] if tags else ""
        if text and text[-1] in timeline.SENT_END + "、，,":
            cost = 0.0
        elif last.startswith("助詞"):
            cost = 4.0 if text.endswith("の") else 0.5
        elif any(t.startswith("連体詞") for t in tags) or "連体形" in last:
            cost = 8.0
        elif last.startswith("接頭辞"):
            cost = 20.0
        elif last.startswith("助動詞"):
            cost = 1.0
    if u.gap_after >= 0.25:
        cost -= 1.5
    return cost


def break_lines(sent: Sentence, widths: list[float], max_em: float, lang: str) -> list[list[int]]:
    """Dynamic programming over break points; returns unit indices per line."""
    n = len(sent.units)
    space = [0.28 if u.space_after else 0.0 for u in sent.units]
    INF = float("inf")
    best = [INF] * (n + 1)
    prev = [0] * (n + 1)
    best[0] = 0.0
    for j in range(1, n + 1):
        for i in range(j - 1, -1, -1):
            w = sum(widths[i:j]) + sum(space[i:j - 1])
            if w > max_em and j - i > 1:
                ph = sent.units[j - 1].phrase
                if ph is None or any(u.phrase != ph for u in sent.units[i:j]):
                    break  # too wide; only one phrase (이십억 원) may overflow and get shrunk at render
            slack = max(0.0, (max_em - w) / max_em)
            cost = best[i] + 1.0 + 6.0 * slack**2
            if j < n:
                cost += _break_cost(sent.units[j - 1], sent.units[j], lang)
            if cost < best[j]:
                best[j], prev[j] = cost, i
    lines, j = [], n
    while j > 0:
        i = prev[j]
        lines.append(list(range(i, j)))
        j = i
    return lines[::-1]


# ----------------------------------------------------------------------------- caller hints


def _compact(s: str) -> str:
    return re.sub(r"[\s.,!?！？。、，…~〜\"'「」『』()（）]", "", s).lower()


def apply_hints(sents: list[Sentence], emph: dict[int, rules.Emphasis], hints: list[dict]) -> dict[int, dict]:
    """Caller-directed emphasis. Returns {id(unit): extra} with style / sfx overrides from the hints."""
    extra: dict[int, dict] = {}
    all_units = [u for s in sents for u in s.units]
    comp = [_compact(u.text) for u in all_units]
    for h in hints or []:
        target = _compact(h.get("text", ""))
        if not target:
            continue
        occ = int(h.get("occurrence", 1) or 0)
        seen = 0
        for i in range(len(all_units)):
            span = None
            if target in comp[i]:
                span = [i]
            else:
                acc = ""
                for j in range(i, min(i + 4, len(all_units))):
                    acc += comp[j]
                    if acc.startswith(target) and len(acc) >= len(target):
                        span = list(range(i, j + 1))
                        break
                    if not target.startswith(acc):
                        break
            if span is None:
                continue
            seen += 1
            if occ and seen != occ:
                continue
            cat = h.get("category") or (emph.get(id(all_units[span[0]])).category
                                        if id(all_units[span[0]]) in emph else "exclaim")
            for k in span:
                u = all_units[k]
                if cat == "none":
                    emph.pop(id(u), None)
                    extra.pop(id(u), None)
                    continue
                emph[id(u)] = rules.Emphasis(cat, int(h.get("strength", 2)), h.get("reason") or "caller cue", "caller")
                ex = {}
                for key in ("fill", "outline", "outline2", "glow", "scale", "anim"):
                    if h.get(key) is not None:
                        ex[key] = h[key]
                if "sfx" in h:
                    ex["sfx"] = h["sfx"]
                extra[id(u)] = ex
            if len(span) > 1:
                pid = 10_000 + i
                for k in span:
                    all_units[k].phrase = pid
            if occ:
                break
    return extra


# ----------------------------------------------------------------------------- density


def limit_emphasis(sents: list[Sentence], emph: dict[int, rules.Emphasis], per_sentence: int) -> None:
    """Keep the strongest emphasised groups per sentence (long sentences get more); caller hints always stay."""
    for s in sents:
        allowed = per_sentence + (len(s.units) // 5 if per_sentence else 0)
        groups: dict[Any, list[Unit]] = {}
        for u in s.units:
            if id(u) in emph:
                groups.setdefault(u.phrase if u.phrase is not None else id(u), []).append(u)
        ranked = sorted(groups.values(), key=lambda g: (
            emph[id(g[0])].source != "caller", -emph[id(g[0])].strength,
            rules.PRIORITY.get(emph[id(g[0])].category, 99), g[0].start))
        for g in ranked[allowed:]:
            if emph[id(g[0])].source == "caller":
                continue
            for u in g:
                emph.pop(id(u), None)


# ----------------------------------------------------------------------------- speakers

# Which edge carries the speaker colour: the coloured inner edge (縁) on the white-fill presets, the white outer
# rim on kr-variety, whose dark inner edge is the contrast edge for its yellow fill. Emphasised words keep their
# category style; the speaker colour replaces only the preset's base edge colour.
SPEAKER_EDGE = {"kr-variety": "outline2", "kr-reaction": "outline", "jp-variety": "outline",
                "jp-anime-impact": "outline"}
# The first speaker keeps the preset's own edge colour; later speakers take these in order of first appearance,
# skipping any colour close to a category colour on the same edge or to a colour already given to a speaker.
# Light colours for an outer rim next to a dark inner edge; saturated mid-tones for an inner edge on white type.
SPEAKER_PALETTE = {
    "outline2": ["#5AC8FF", "#FF8AD8", "#7CFF6B", "#C9A2FF", "#FFB05A", "#6BFFE0", "#FF6B6B"],
    "outline": ["#1E6BFF", "#8E2DE2", "#00A651", "#E6007E", "#6B4F2A", "#0097B2", "#C8102E", "#FF6A00", "#2E3A87",
                "#7A9A01", "#B5179E", "#00695C", "#9C6B00", "#4B0082"],
}
MIN_COLOUR_DISTANCE = 100.0  # 'redmean' RGB distance; jp-variety's twist blue vs #1E6BFF is 54


def _colour_distance(a: str, b: str) -> float:
    """'Redmean' weighted RGB distance, a cheap approximation of perceived colour difference."""
    try:
        (r1, g1, b1), (r2, g2, b2) = ([int(h.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)] for h in (a, b))
    except ValueError:
        return 999.0
    rm = (r1 + r2) / 2
    return ((2 + rm / 256) * (r1 - r2) ** 2 + 4 * (g1 - g2) ** 2 + (2 + (255 - rm) / 256) * (b1 - b2) ** 2) ** 0.5


def speaker_styles(order: list[str], preset: str, pr: dict) -> dict[str, dict]:
    """Deterministic label -> {name, color, edge}. Caller overrides: style_overrides {'speakers': {label: {name,
    color}}}. Colours repeat only when the palette runs out (more than 8 speakers on kr-variety)."""
    edge = SPEAKER_EDGE.get(preset, "outline")
    over = pr.get("speakers") if isinstance(pr.get("speakers"), dict) else {}
    taken = [str(o["color"]) for o in over.values() if isinstance(o, dict) and o.get("color")]
    cats = [str(c[edge]) for c in pr["categories"].values() if c.get(edge)]
    base = pr["base"].get(edge) or "#FFFFFF"
    pool = [base] + SPEAKER_PALETTE.get(edge, SPEAKER_PALETTE["outline"])

    def free(c: str) -> bool:
        return (c == base or all(_colour_distance(c, x) >= MIN_COLOUR_DISTANCE for x in cats)) and \
            all(_colour_distance(c, t) >= MIN_COLOUR_DISTANCE for t in taken)

    out: dict[str, dict] = {}
    for label in order:
        o = over.get(label) if isinstance(over.get(label), dict) else {}
        colour = o.get("color")
        if not colour:
            colour = next((c for c in pool if free(c)), pool[len(out) % len(pool)])
            taken.append(colour)
        out[label] = {"name": str(o.get("name") or label), "color": colour, "edge": edge}
    return out


# ----------------------------------------------------------------------------- main


def _r(x: float) -> float:
    return round(float(x), 3)


def make_plan(transcript: str | None = None, script: str | None = None, audio_path: str | None = None,
              language: str = "auto", preset: str = "auto", width: int = 1080, height: int = 1920, fps: int = 30,
              max_chars_per_line: float | None = None, max_lines: int = 2, preroll_ms: int = 80,
              hold_ms: int = 300, emphasis_density: str = "normal", sfx_density: str = "normal",
              emphasis: list[dict] | None = None, sfx_cues: list[dict] | None = None,
              keywords: dict[str, list[str]] | None = None, disable_rules: list[str] | None = None,
              silence_gap: float = 1.2, silence_caption: bool = True, sfx_dir: str | None = None,
              style_overrides: dict | None = None) -> dict:
    tl = timeline.load(transcript=transcript, script=script, audio_path=audio_path, language=language)
    lang = units.detect_language(tl.text) if language in (None, "", "auto") else language
    if preset in (None, "", "auto"):
        preset = "kr-variety" if lang == "ko" else "jp-variety"
    pr = styles.get_preset(preset, style_overrides)
    lay = layout.resolve(pr, width, height, style_overrides)  # reference-canvas geometry -> this canvas
    pr = layout.apply(pr, lay)
    sents = units.build(tl, lang)
    if not sents:
        raise ValueError("no text found in the input")
    emph = rules.analyse(sents, lang, keywords, set(disable_rules or []))
    limit_emphasis(sents, emph, {"off": 0, "low": 1, "normal": 2, "high": 4}.get(emphasis_density, 2))
    extra = apply_hints(sents, emph, emphasis or [])

    # ---------------- layout
    max_em = max_chars_per_line or lay["line_em"]
    lines_per_sentence = []
    for s in sents:
        widths = []
        for u in s.units:
            e = emph.get(id(u))
            st = styles.token_style(pr, e.as_dict() if e else None) or {}
            sc = float(extra.get(id(u), {}).get("scale", st.get("scale", 1.0)))
            widths.append(em_width(u.text) * sc)
        lines_per_sentence.append((s, break_lines(s, widths, max_em, lang)))

    cards: list[dict] = []
    for s, lines in lines_per_sentence:
        cur: list[list[Unit]] = []
        for li in lines:
            line_units = [s.units[i] for i in li]
            if cur:
                gap = line_units[0].start - cur[-1][-1].end
                span = line_units[-1].end - cur[0][0].start
                if len(cur) >= max_lines or gap >= 0.6 or span > 4.5:
                    cards.append({"units": cur, "speaker": s.speaker})
                    cur = []
            cur.append(line_units)
        if cur:
            cards.append({"units": cur, "speaker": s.speaker})  # a sentence (so a card) never mixes speakers

    pre, hold = preroll_ms / 1000, hold_ms / 1000
    for i, c in enumerate(cards):
        first, last = c["units"][0][0], c["units"][-1][-1]
        c["start"] = max(0.0, first.start - pre, cards[i - 1]["end"] if i else 0.0)
        c["end"] = last.end + hold
    for i, c in enumerate(cards[:-1]):
        nxt = cards[i + 1]
        nxt_first = nxt["units"][0][0].start - pre
        c["end"] = min(c["end"], max(c["start"] + 0.6, nxt_first))
        if nxt_first - c["end"] < 0.7:  # short gaps: hold the card instead of flashing an empty frame
            c["end"] = max(c["end"], nxt_first)
        nxt["start"] = max(0.0, nxt_first, c["end"])

    # ---------------- SFX cues
    lib = load_library(sfx_dir)
    cue_level = {"off": 99, "low": 3, "normal": 2, "high": 1}.get(sfx_density, 2)
    candidates = []
    seen_groups = set()
    for si, s in enumerate(sents):
        for u in s.units:
            e = emph.get(id(u))
            if not e:
                continue
            group = u.phrase if u.phrase is not None else id(u)
            if group in seen_groups:
                continue
            seen_groups.add(group)
            ex = extra.get(id(u), {})
            name = ex["sfx"] if "sfx" in ex else pr["sfx"].get(e.category)
            if not name or name == "none":
                continue
            if e.source != "caller" and e.strength < cue_level:
                continue
            candidates.append({"time": u.start, "sfx": name, "category": e.category, "strength": e.strength,
                               "caller": e.source == "caller", "sent": si,
                               "reason": f"{e.category}: '{u.text.strip()}' ({e.reason})"})
    all_units = [u for s in sents for u in s.units]
    ducks, silence_cards = [], []
    events = tl.audio_events  # (laughter), (applause): the clip already has that sound, so no cue is added for it
    for u, nxt in zip(all_units, all_units[1:]):
        gap = nxt.start - u.end
        if gap >= silence_gap and any(e["time"] < nxt.start and e["end"] > u.end for e in events):
            continue  # not a silence: a non-speech sound fills the pause
        if gap >= silence_gap:
            if sfx_density != "off" and pr["sfx"].get("silence"):
                candidates.append({"time": u.end + 0.25, "sfx": pr["sfx"]["silence"], "category": "silence",
                                   "strength": 3, "caller": False, "sent": -1,
                                   "reason": f"{gap:.1f}s of silence after '{u.text.strip()}'"})
            ducks.append({"start": _r(u.end + 0.1), "end": _r(nxt.start), "depth_db": -20,
                          "reason": "long silence: drop the BGM so the pause lands"})
            if silence_caption:
                silence_cards.append((u.end + 0.35, nxt.start - 0.1))
    # cap per sentence-ish window and keep cues apart
    candidates.sort(key=lambda c: (not c["caller"], -c["strength"],
                                   rules.PRIORITY.get(c["category"], 50), c["time"]))
    chosen: list[dict] = []
    min_gap = {"low": 1.5, "normal": 0.8, "high": 0.4}.get(sfx_density, 0.8)
    same_gap = {"low": 4.0, "normal": 2.0, "high": 1.0}.get(sfx_density, 2.0)
    per_sent = {"low": 1, "normal": 1, "high": 2}.get(sfx_density, 1)
    for c in candidates:
        if c["sfx"] not in lib:
            continue
        if not c["caller"]:
            if any(abs(c["time"] - o["time"]) < min_gap for o in chosen):
                continue
            if any(o["sfx"] == c["sfx"] and abs(c["time"] - o["time"]) < same_gap for o in chosen):
                continue
            if c["sent"] >= 0:
                same = [o for o in chosen if o.get("sent") == c["sent"]]
                cap = per_sent + len(sents[c["sent"]].units) // 6
                if sfx_density != "low" and c["strength"] >= 3 and same and all(o["strength"] >= 3 for o in same):
                    cap += 1  # two strong beats in one sentence (twist ... number) both get a sound
                if len(same) >= cap:
                    continue
        chosen.append(c)
    # build-up rule: a strong money/number reveal with no other cue in the 2 s before gets a drum roll
    if sfx_density in ("normal", "high") and "drumroll" in lib:
        for c in list(chosen):
            if c["category"] == "number" and c["strength"] >= 3 and not c["caller"] and c["time"] >= 2.0:
                window = [o for o in chosen if o is not c and 0 < c["time"] - o["time"] < 2.0]
                # the roll is the build-up: it may replace light cues inside it, never a twist, failure or silence
                if all(not o["caller"] and o["category"] in ("success", "exclaim", "laugh", "elongation", "question",
                                                             "shout") for o in window):
                    for o in window:
                        chosen.remove(o)
                    chosen.append({"time": c["time"], "sfx": "drumroll", "category": "number", "strength": 3,
                                   "caller": False, "reason": "build-up before a big number (roll ends on the word)"})
    for c in sfx_cues or []:
        t = c.get("time")
        if t is None and c.get("at_text"):
            target = _compact(c["at_text"])
            hit = next((u for u in all_units if target and target in _compact(u.text)), None)
            t = hit.start if hit else None
        if t is None or c.get("sfx") not in lib:
            continue
        chosen.append({"time": float(t) + float(c.get("offset", 0.0)), "sfx": c["sfx"], "category": c.get("category", "caller"),
                       "strength": 3, "caller": True, "reason": c.get("reason", "caller cue"),
                       **({"gain_db": c["gain_db"]} if "gain_db" in c else {})})
    chosen.sort(key=lambda c: c["time"])
    cues = []
    for i, c in enumerate(chosen):
        meta = lib[c["sfx"]]
        gain = c.get("gain_db", meta.get("gain_db", -6) + (c["strength"] - 2) * 1.5)
        cues.append({"id": f"s{i + 1}", "time": _r(c["time"]), "sfx": c["sfx"], "gain_db": round(float(gain), 1),
                     "category": c["category"], "reason": c["reason"]})

    # ---------------- plan dict
    order = list(dict.fromkeys(c["speaker"] for c in cards if c["speaker"] is not None))
    speakers = speaker_styles(order, preset, pr) if order else {}
    out_cards = []
    for i, c in enumerate(cards):
        lines = []
        sp = speakers.get(c["speaker"])
        for line in c["units"]:
            toks = []
            for k, u in enumerate(line):
                e = emph.get(id(u))
                ed = e.as_dict() if e else None
                st = styles.token_style(pr, ed)
                # the speaker colour stands in for the preset's base edge colour; category styles stay whole
                if sp and sp["color"] != pr["base"].get(sp["edge"]) and not (st or {}).get(sp["edge"]):
                    st = {**(st or {"scale": 1.0, "anim": []}), sp["edge"]: sp["color"]}
                ex = {k2: v for k2, v in extra.get(id(u), {}).items() if k2 != "sfx"}
                if ex:
                    st = {**(st or {"scale": 1.0, "anim": []}), **ex}
                toks.append({"text": u.text.strip(), "start": _r(u.start), "end": _r(u.end),
                             "space_after": bool(u.space_after and k < len(line) - 1),
                             "emphasis": ed, "style": st})
            lines.append(toks)
        out_cards.append({"id": f"c{i + 1}", "kind": "speech", "start": _r(c["start"]), "end": _r(c["end"]),
                          **({"speaker": c["speaker"]} if c["speaker"] is not None else {}), "lines": lines})
    sil = pr.get("silence", {})
    for k, (a, b) in enumerate(silence_cards):
        if b - a < 0.4:
            continue
        out_cards.append({"id": f"q{k + 1}", "kind": "silence", "start": _r(a), "end": _r(b),
                          "position": {"x": sil.get("x", width // 2), "y": sil.get("y", height // 2), "anchor": "middle"},
                          "lines": [[{"text": sil.get("text", "..."), "start": _r(a), "end": _r(b), "space_after": False,
                                      "emphasis": None,
                                      "style": {k2: v for k2, v in sil.items() if k2 not in ("text", "x", "y")}}]]})
    out_cards.sort(key=lambda c: c["start"])
    duration = max([tl.duration] + [c["end"] for c in out_cards])
    return {
        "format": PLAN_FORMAT,
        "language": lang,
        "preset": preset,
        "style_overrides": style_overrides or {},
        "canvas": {"width": width, "height": height, "fps": fps},
        "layout": layout.plan_layout(lay),
        "duration": _r(duration + 0.3),
        "source": {"kind": tl.source, "audio_path": audio_path},
        "cards": out_cards,
        "sfx_cues": cues,
        "ducks": ducks,
        **({"speakers": speakers} if speakers else {}),
        **({"audio_events": [{"time": _r(e["time"]), "end": _r(e["end"]), "label": e["label"]} for e in events]}
           if events else {}),
        "plain_captions": [{"start": _r(s["start"]), "end": _r(s["end"]), "text": s["text"]}
                           for s in tl.segments if s.get("text")] or
                          [{"start": _r(s.units[0].start), "end": _r(s.units[-1].end), "text": s.text} for s in sents],
    }


def summarize(plan: dict) -> str:
    """Compact human/LLM-readable view: one line per card, emphasised words in [brackets:category]."""
    rows = []
    for c in plan["cards"]:
        parts = []
        for line in c["lines"]:
            ws = []
            for t in line:
                e = t.get("emphasis")
                ws.append(f"[{t['text']}:{e['category']}{e['strength']}]" if e else t["text"])
            parts.append(" ".join(ws))
        who = f"{plan['speakers'][c['speaker']]['name']}: " if c.get("speaker") in plan.get("speakers", {}) else ""
        rows.append(f"{c['id']:>4} {c['start']:6.2f}-{c['end']:6.2f}  " + who + " / ".join(parts))
    for q in plan["sfx_cues"]:
        rows.append(f"{q['id']:>4} {q['time']:6.2f}  sfx {q['sfx']} ({q['gain_db']} dB)  {q['reason']}")
    for d in plan.get("ducks", []):
        rows.append(f"duck {d['start']:6.2f}-{d['end']:6.2f}  {d['depth_db']} dB  {d['reason']}")
    for e in plan.get("audio_events", []):
        rows.append(f"  ev {e['time']:6.2f}-{e['end']:6.2f}  ({e['label']}) in the audio: no caption, no SFX")
    return "\n".join(rows)
