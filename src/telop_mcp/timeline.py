"""Transcript inputs -> one character-level timeline.

Every input format (faster-whisper / whisperX JSON, SRT, WebVTT, a plain script with or without audio) ends up
as a :class:`Timeline`: the text plus a start/end time for every character. Tokenisers and caption layout then
work on text offsets and read times back from the timeline, so word boundaries of the ASR and of the
language analyser never have to agree.
"""

from __future__ import annotations

import difflib
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

SENT_END = "。．.!！?？…"


@dataclass
class Timeline:
    text: str
    starts: list[float]
    ends: list[float]
    source: str
    duration: float = 0.0
    hard_breaks: set[int] = field(default_factory=set)  # char offsets where a new cue/segment begins
    segments: list[dict] = field(default_factory=list)  # original cue/segment text + times (plain captions)

    def __post_init__(self) -> None:
        if not self.duration:
            self.duration = max(self.ends, default=0.0)


@dataclass
class Word:
    text: str
    start: float | None
    end: float | None
    seg: int = 0


# ----------------------------------------------------------------------------- parsing


def _ts(s: str) -> float:
    s = s.strip().replace(",", ".")
    parts = s.split(":")
    v = 0.0
    for p in parts:
        v = v * 60 + float(p)
    return v


_CUE_RE = re.compile(r"((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})\s*-->\s*((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})[^\n]*\n(.*?)(?:\n\s*\n|\Z)",
                     re.S)
_VTT_INLINE = re.compile(r"<((?:\d+:)?\d{1,2}:\d{2}\.\d{3})>")
_TAG = re.compile(r"</?[^>]+>")


def parse_subtitles(text: str) -> list[Word]:
    """SRT / WebVTT cues -> words. Inline WebVTT word timestamps (<00:00:01.200>) are honoured when present."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    words: list[Word] = []
    for seg, m in enumerate(_CUE_RE.finditer(text + "\n\n")):
        a, b, body = _ts(m.group(1)), _ts(m.group(2)), m.group(3)
        body = "\n".join(l for l in body.split("\n") if not l.strip().isdigit()).strip()
        if _VTT_INLINE.search(body):
            pieces = _VTT_INLINE.split(body)  # text, ts, text, ts, text ...
            times = [a] + [_ts(t) for t in pieces[1::2]] + [b]
            for k, chunk in enumerate(pieces[0::2]):
                chunk = _TAG.sub("", chunk)
                if chunk.strip():
                    words.append(Word(chunk.replace("\n", " "), times[k], times[k + 1], seg))
        else:
            body = _TAG.sub("", body).replace("\n", " ").strip()
            if body:
                words.append(Word(body if not words else " " + body, a, b, seg))
    return words


def parse_whisper_json(obj) -> list[Word]:
    """faster-whisper (list of segments or {"segments": [...]}) and whisperX JSON -> words."""
    if isinstance(obj, dict):
        segs = obj.get("segments")
        if segs is None and "word_segments" in obj:
            segs = [{"words": obj["word_segments"]}]
        if segs is None and "words" in obj:
            segs = [{"words": obj["words"]}]
        if segs is None and "chunks" in obj:  # HF transformers pipeline(return_timestamps="word")
            segs = [{"words": [{"word": c["text"], "start": c["timestamp"][0], "end": c["timestamp"][1]}
                               for c in obj["chunks"]]}]
    else:
        segs = obj
    if not isinstance(segs, list):
        raise ValueError("unrecognised JSON transcript: expected faster-whisper/whisperX segments with words")
    words: list[Word] = []
    for si, s in enumerate(segs):
        ws = s.get("words") if isinstance(s, dict) else None
        if ws:
            for w in ws:
                t = w.get("word", w.get("text", ""))
                words.append(Word(t, w.get("start"), w.get("end"), si))
        elif isinstance(s, dict) and s.get("text"):
            t = s["text"] if not words else " " + s["text"].lstrip()
            words.append(Word(t, s.get("start"), s.get("end"), si))
    if not words:
        raise ValueError("transcript JSON contains no words or segments")
    return words


def _fill_missing_times(words: list[Word]) -> None:
    """whisperX leaves numbers/symbols unaligned (no start/end): interpolate from neighbours."""
    n = len(words)
    for i, w in enumerate(words):
        if w.start is None or w.end is None:
            prev_end = next((words[j].end for j in range(i - 1, -1, -1) if words[j].end is not None), 0.0)
            nxt = next((words[j].start for j in range(i + 1, n) if words[j].start is not None), None)
            nxt = prev_end + 0.3 if nxt is None else nxt
            w.start = prev_end if w.start is None else w.start
            w.end = max(w.start, nxt) if w.end is None else w.end


def words_to_timeline(words: list[Word], source: str) -> Timeline:
    _fill_missing_times(words)
    text, starts, ends, breaks = [], [], [], set()
    segments: dict[int, dict] = {}
    last_seg = None
    for w in words:
        t = w.text
        if last_seg is not None and w.seg != last_seg:
            breaks.add(len(text))
            if t and not t[0].isspace() and _needs_space(text, t):
                t = " " + t
        last_seg = w.seg
        seg = segments.setdefault(w.seg, {"start": w.start, "end": w.end, "text": ""})
        seg["end"] = w.end
        seg["text"] += t
        visible = [c for c in t if not c.isspace()]
        n = max(1, len(visible))
        k = 0
        for c in t:
            if c.isspace():
                starts.append(w.start)
                ends.append(w.start)
            else:
                d = (w.end - w.start) / n
                starts.append(w.start + d * k)
                ends.append(w.start + d * (k + 1))
                k += 1
            text.append(c)
    for s in segments.values():
        s["text"] = s["text"].strip()
    return Timeline("".join(text), starts, ends, source, hard_breaks=breaks,
                    segments=[segments[k] for k in sorted(segments)])


def _needs_space(prev: list[str], nxt: str) -> bool:
    if not prev:
        return False
    a, b = prev[-1], nxt[0]
    return _is_hangul(a) or _is_hangul(b) or (a.isascii() and b.isascii())


def _is_hangul(c: str) -> bool:
    return "가" <= c <= "힣" or "ㄱ" <= c <= "ㆎ"


# ----------------------------------------------------------------------------- script timing


def _split_script(script: str) -> list[str]:
    script = script.replace("\r", "")
    parts: list[str] = []
    for para in script.split("\n"):
        buf = ""
        for i, c in enumerate(para):
            buf += c
            nxt = para[i + 1] if i + 1 < len(para) else ""
            if c in SENT_END and nxt not in SENT_END + "」』)）\"'":
                parts.append(buf.strip())
                buf = ""
        if buf.strip():
            parts.append(buf.strip())
    return [p for p in parts if p]


def _speech_weight(sentence: str) -> float:
    w = 0.0
    for c in sentence:
        if c.isspace():
            w += 0.25
        elif c in SENT_END or c in "、，,":
            w += 0.6
        else:
            w += 1.0
    return max(w, 1.0)


def script_timeline(script: str, chars_per_second: float | None = None, start: float = 0.3,
                    pause: float = 0.35, regions: list[tuple[float, float]] | None = None) -> Timeline:
    """Time a plain script. With ``regions`` (speech intervals from silence detection) sentences are spread over
    the speech intervals in proportion to their length; otherwise a reading rate is assumed."""
    sents = _split_script(script)
    if not sents:
        raise ValueError("script is empty")
    weights = [_speech_weight(s) for s in sents]
    from_audio = bool(regions)
    if regions:
        regions = _assign_regions(weights, regions)
    else:
        cps = chars_per_second or (7.0 if any(_is_hangul(c) for c in script) else 8.0)
        t = start
        regions = []
        for w in weights:
            regions.append((t, t + w / cps))
            t += w / cps + pause
    words = [Word((" " if i and _needs_space(list(sents[i - 1]), s) else "") + s, a, b, i)
             for i, (s, (a, b)) in enumerate(zip(sents, regions))]
    return words_to_timeline(words, "script+audio" if from_audio else "script")


def _assign_regions(weights: list[float], regions: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Map sentences onto detected speech regions: total speech time is split by sentence weight, and sentence
    boundaries snap to region boundaries when one is close."""
    total_speech = sum(b - a for a, b in regions)
    total_w = sum(weights)

    def speech_to_time(x: float) -> float:
        acc = 0.0
        for a, b in regions:
            if acc + (b - a) >= x:
                return a + (x - acc)
            acc += b - a
        return regions[-1][1]

    out, acc_w = [], 0.0
    for w in weights:
        a = speech_to_time(acc_w / total_w * total_speech)
        acc_w += w
        b = speech_to_time(acc_w / total_w * total_speech)
        out.append([a, b])
    edges = [a for a, _ in regions] + [b for _, b in regions]
    for i in range(1, len(out)):  # snap the boundary between sentence i-1 and i to the nearest pause
        bnd = out[i][0]
        best = min(((abs(e - bnd), e) for e in edges), default=(9, bnd))
        if best[0] < 0.6:
            for j, (a, b) in enumerate(regions):
                if abs(b - best[1]) < 1e-6 and j + 1 < len(regions):
                    out[i - 1][1], out[i][0] = b, regions[j + 1][0]
                    break
                if abs(a - best[1]) < 1e-6 and j > 0:
                    out[i - 1][1], out[i][0] = regions[j - 1][1], a
                    break
    return [(a, max(a + 0.1, b)) for a, b in out]


def audio_duration(path: str) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True, check=True).stdout.strip()
    return float(out)


def speech_regions(path: str, noise_db: float = -35.0, min_silence: float = 0.25) -> list[tuple[float, float]]:
    """Speech intervals of an audio file via ffmpeg silencedetect."""
    dur = audio_duration(path)
    log = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", path, "-af",
                          f"silencedetect=n={noise_db}dB:d={min_silence}", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    sil, cur = [], None
    for line in log.splitlines():
        if "silence_start:" in line:
            cur = float(line.split("silence_start:")[1].split()[0])
        elif "silence_end:" in line and cur is not None:
            sil.append((max(0.0, cur), float(line.split("silence_end:")[1].split()[0])))
            cur = None
    if cur is not None:
        sil.append((cur, dur))
    regions, t = [], 0.0
    for a, b in sil:
        if a - t > 0.05:
            regions.append((t, a))
        t = b
    if dur - t > 0.05:
        regions.append((t, dur))
    return regions or [(0.0, dur)]


def clamp_to_speech(words: list[Word], regions: list[tuple[float, float]], slack: float = 0.12) -> None:
    """ASR word ends often run into the following silence (the last word of a segment gets stretched up to the
    next segment), and starts sometimes begin inside a pause. Trim each word to the speech it overlaps."""
    if not regions:
        return
    for w in words:
        if w.start is None or w.end is None:
            continue
        inside = [(max(a, w.start), min(b, w.end)) for a, b in regions if b > w.start and a < w.end]
        if not inside:
            continue
        a, b = inside[0][0], inside[-1][1]
        if w.end > b + slack:
            w.end = b + 0.05
        if w.start < a - slack:
            w.start = a - 0.03
        w.end = max(w.end, w.start + 0.05)


# ----------------------------------------------------------------------------- script alignment


def _compact(text: str) -> tuple[str, list[int]]:
    keep, idx = [], []
    for i, c in enumerate(text):
        if c.isspace() or c in SENT_END or c in "、，,~〜「」『』\"'()（）":
            continue
        keep.append(c.lower())
        idx.append(i)
    return "".join(keep), idx


def align_script(script: str, tl: Timeline) -> Timeline:
    """Replace the ASR text by the caller's script while keeping ASR timing.

    Whisper drops punctuation (the '!' and '?' that drive emphasis) and mishears words; the script is the
    truth for text, the transcript for time. Characters are aligned with difflib; mismatched spans get the time
    span of what the ASR heard there, spread evenly.
    """
    sc, sidx = _compact(script)
    tc, tidx = _compact(tl.text)
    if not sc or not tc:
        return tl
    sm = difflib.SequenceMatcher(None, sc, tc, autojunk=False)
    t_start = [tl.starts[i] for i in tidx]
    t_end = [tl.ends[i] for i in tidx]
    s_start: list[float | None] = [None] * len(sc)
    s_end: list[float | None] = [None] * len(sc)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for k in range(i2 - i1):
                s_start[i1 + k], s_end[i1 + k] = t_start[j1 + k], t_end[j1 + k]
        elif op == "replace":
            a, b = t_start[j1], t_end[j2 - 1]
            n = i2 - i1
            for k in range(n):
                s_start[i1 + k] = a + (b - a) * k / n
                s_end[i1 + k] = a + (b - a) * (k + 1) / n
    # insertions (script text the ASR never heard): squeeze between neighbours
    known = [k for k in range(len(sc)) if s_start[k] is not None]
    if not known:
        return tl
    for k in range(len(sc)):
        if s_start[k] is None:
            prev = max((j for j in known if j < k), default=None)
            nxt = min((j for j in known if j > k), default=None)
            a = s_end[prev] if prev is not None else max(0.0, s_start[nxt] - 0.2)
            b = s_start[nxt] if nxt is not None else a + 0.2
            s_start[k], s_end[k] = a, max(a, b)
    starts, ends = [0.0] * len(script), [0.0] * len(script)
    last_end = s_start[0]
    pos = 0
    for i, c in enumerate(script):
        if pos < len(sidx) and sidx[pos] == i:
            starts[i], ends[i] = s_start[pos], s_end[pos]
            last_end = ends[i]
            pos += 1
        else:  # spaces / punctuation take the time of the previous character's end
            starts[i] = ends[i] = last_end
    breaks = {i for i in range(1, len(script)) if script[i - 1] == "\n"}
    return Timeline(script, starts, ends, tl.source + "+script", duration=tl.duration, hard_breaks=breaks,
                    segments=tl.segments)


# ----------------------------------------------------------------------------- entry point


def load(transcript: str | None = None, script: str | None = None, audio_path: str | None = None,
         language: str = "auto", transcribe_if_needed: bool = True) -> Timeline:
    """Build a timeline from whatever the caller has.

    transcript: path to / inline content of faster-whisper or whisperX JSON, SRT or WebVTT.
    script: the intended text. With a transcript it corrects text + punctuation; with audio only it is timed by
            silence detection; alone it is timed at a reading rate.
    """
    tl: Timeline | None = None
    if transcript:
        raw = transcript
        p = Path(transcript).expanduser()
        if len(transcript) < 4096 and "\n" not in transcript and p.exists():
            raw = p.read_text(encoding="utf-8-sig")
        s = raw.lstrip()
        if s.startswith("{") or s.startswith("["):
            words, src = parse_whisper_json(json.loads(s)), "transcript-json"
        elif "-->" in s:
            words, src = parse_subtitles(s), "webvtt" if s.startswith("WEBVTT") else "srt"
        else:
            raise ValueError("transcript must be faster-whisper/whisperX JSON, SRT or WebVTT (path or content). "
                             "Pass plain text as `script` instead.")
        if audio_path and src == "transcript-json":
            _fill_missing_times(words)
            clamp_to_speech(words, speech_regions(audio_path))
        tl = words_to_timeline(words, src)
    elif audio_path and not script and transcribe_if_needed:
        from . import transcribe as tr

        if not tr.available():
            raise ValueError("audio without transcript or script: install the [transcribe] extra, or pass `script`")
        data = tr.transcribe(audio_path, language=None if language == "auto" else language)
        words = parse_whisper_json(data)
        clamp_to_speech(words, speech_regions(audio_path))
        tl = words_to_timeline(words, "faster-whisper")
    if tl is not None:
        if audio_path:
            try:
                tl.duration = max(tl.duration, audio_duration(audio_path))
            except Exception:
                pass
        return align_script(script, tl) if script else tl
    if script:
        if audio_path:
            tl = script_timeline(script, regions=speech_regions(audio_path))
            tl.source = "script+silencedetect"
            tl.duration = audio_duration(audio_path)
        else:
            tl = script_timeline(script)
            tl.duration = max(tl.ends) + 0.6
        return tl
    raise ValueError("give `transcript` (JSON/SRT/VTT), or `script` (optionally with `audio_path`), or `audio_path`")
