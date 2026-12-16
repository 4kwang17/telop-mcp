"""Benchmark for docs/features/transcript-inputs.md: diarized whisperX / ElevenLabs Scribe inputs and the size of
the plan_telop result.

    uv run python scripts/bench_speakers.py                     # this checkout
    uv run python scripts/bench_speakers.py --src /tmp/f90/src  # an older tree (git archive f90e6d2 src | tar -x -C /tmp/f90)
    uv run python scripts/bench_speakers.py --demo-dir DIR      # also the README hero call (DIR/kr/whisper.json,
                                                                # DIR/kr.txt, DIR/kr_narration.wav)

Fixtures are built in memory from the README demo transcripts (faster-whisper words of the KR and JP narration,
embedded below). Every ASR word is aligned to the demo script, and alternate script sentences (or clauses) are
labelled SPEAKER_00 / SPEAKER_01. whisperX form: words without spaces (KR) or one word per character (JA), with
`speaker`. Scribe form: word / spacing / audio_event tokens with `speaker_id`, hand-built from the public format
description, not real ElevenLabs output. Every metric takes its truth from the fixture, never from the plan.
Fixtures are passed as file paths, so an old tree is not tripped up by the inline-JSON bug.
"""

import argparse
import difflib
import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path

DEMO = json.loads(r'''{"kr":{"language":"ko","script":"어제 편의점에서 복권을 한 장 샀거든요.\n근데 알고 보니 일등 당첨! 무려 이십억 원!\n대박! 진짜 미쳤다!\n사실 꿈이었어요. 완전 망했다.","segments":[[0.0,4.02," 어제 편의점에서 복권을 한 장 샀거든요",[[" 어제",0.0,0.84],[" 편의점에서",0.84,1.92],[" 복권을",1.92,2.58],[" 한",2.58,2.74],[" 장",2.74,2.88],[" 샀거든요",2.88,4.02]]],[4.02,8.58," 근데 알고 보니 1등 당첨 무려 20억원",[[" 근데",4.02,4.66],[" 알고",4.66,5.0],[" 보니",5.0,5.56],[" 1등",5.56,6.16],[" 당첨",6.16,6.98],[" 무려",6.98,7.6],[" 20억원",7.6,8.58]]],[8.58,11.9," 대박 진짜 미쳤다",[[" 대박",8.58,9.26],[" 진짜",9.26,9.96],[" 미쳤다",9.96,11.9]]],[12.5,14.48," 사실 꿈이었어요",[[" 사실",12.41,13.1],[" 꿈이었어요",13.1,14.48]]],[14.48,16.02," 완전 망했다",[[" 완전",14.48,15.14],[" 망했다",15.14,16.02]]]]},"jp":{"language":"ja","script":"このラーメン、一杯いくらだと思います？\n実は、なんと三千円！\nマジでヤバい！\nでも、味は普通でした。","segments":[[0.0,3.06,"このラーメン、いっぱいいくらだと思います?",[["この",0.0,0.54],["ラ",0.54,0.82],["ーメ",0.82,0.96],["ン、",0.96,1.74],["い",1.86,1.98],["っぱ",1.98,2.04],["いい",2.04,2.26],["く",2.26,2.38],["ら",2.38,2.48],["だ",2.48,2.6],["と思います?",2.6,3.06]]],[3.64,5.28,"実はなんと3000円!",[["実",3.64,3.84],["は",3.84,4.04],["なん",4.04,4.26],["と",4.26,4.52],["3000",4.52,4.88],["円!",4.88,5.28]]],[5.66,7.6,"マジでヤバい!",[["マ",5.66,5.88],["ジ",5.88,6.02],["で",6.02,6.14],["ヤ",6.14,6.38],["バ",6.38,6.5],["い!",6.5,7.6]]],[8.54,10.88,"でも、味は普通でした",[["でも、",8.54,9.0],["味",9.72,9.96],["は",9.96,10.24],["普",10.24,10.42],["通",10.42,10.5],["でした",10.5,10.88]]]]}}''')
# audio events put into pauses of the real transcripts (Scribe fixtures only)
EVENTS = {"kr": [("(laughter)", 11.92, 12.38), ("(applause)", 16.05, 16.9)],
          "jp": [("(laughter)", 3.08, 3.6), ("(applause)", 7.65, 8.5)]}
PUNCT = r"\s.,!?！？。、，…~〜「」『』\"'()（）"


# ----------------------------------------------------------------------------- fixtures


def chunks(script: str, clauses: bool) -> list[str]:
    pat = r"[^.!?。！？、]+[.!?。！？、]*" if clauses else r"[^.!?。！？]+[.!?。！？]*"
    return [m.group().strip() for line in script.split("\n") for m in re.finditer(pat, line) if m.group().strip()]


def _compact(s: str) -> str:
    return re.sub(f"[{PUNCT}]", "", s).lower()


def label_words(lang: str, clauses: bool = False) -> list[list[tuple[str, float, float, str]]]:
    """Per segment: (word, start, end, speaker); alternate script chunks alternate speakers."""
    d = DEMO[lang]
    owner = []  # chunk index of every compact script char
    for k, c in enumerate(chunks(d["script"], clauses)):
        owner += [k] * len(_compact(c))
    script_c = _compact(d["script"])
    asr_c = "".join(_compact(w) for seg in d["segments"] for w, _, _ in seg[3])
    which: list[int | None] = [None] * len(asr_c)
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, script_c, asr_c, autojunk=False).get_opcodes():
        if op in ("equal", "replace"):
            for j in range(j1, j2):
                which[j] = owner[min(i2 - 1, i1 + (j - j1) * (i2 - i1) // (j2 - j1))]
    out, pos, last = [], 0, 0
    for seg in d["segments"]:
        row = []
        for w, a, b in seg[3]:
            n = len(_compact(w))
            votes = [x for x in which[pos:pos + n] if x is not None]
            last = max(set(votes), key=votes.count) if votes else last
            pos += n
            row.append((w, a, b, f"SPEAKER_{last % 2:02d}"))
        out.append(row)
    return out


def whisperx(lang: str, labelled) -> dict:
    segs = []
    for seg, row in zip(DEMO[lang]["segments"], labelled):
        words = []
        for w, a, b, spk in row:
            w = w.strip()  # whisperX words carry no spaces
            parts = list(w) if lang == "jp" else [w]  # and ja is aligned per character
            step = (b - a) / len(parts)
            for k, p in enumerate(parts):
                words.append({"word": p, "start": round(a + k * step, 3), "end": round(a + (k + 1) * step, 3),
                              "score": 0.9, "speaker": spk})
        spks = [w["speaker"] for w in words]
        segs.append({"start": seg[0], "end": seg[1], "text": seg[2], "words": words,
                     "speaker": max(set(spks), key=spks.count)})
    return {"segments": segs, "language": DEMO[lang]["language"]}


def scribe(lang: str, labelled) -> dict:
    toks, prev_end = [], 0.0
    events = list(EVENTS[lang])
    flat = [w for row in labelled for w in row]
    for i, (w, a, b, spk) in enumerate(flat):
        sid = "speaker_" + spk[-1]
        while events and events[0][1] < a:
            t, ea, eb = events.pop(0)
            toks.append({"text": t, "type": "audio_event", "start": ea, "end": eb, "speaker_id": sid})
        if i and w[:1].isspace():
            toks.append({"text": " ", "type": "spacing", "start": prev_end, "end": a, "speaker_id": sid})
        toks.append({"text": w.strip(), "type": "word", "start": a, "end": b, "logprob": -0.1, "speaker_id": sid})
        prev_end = b
    for t, ea, eb in events:
        toks.append({"text": t, "type": "audio_event", "start": ea, "end": eb, "speaker_id": "speaker_0"})
    return {"language_code": {"kr": "kor", "jp": "jpn"}[lang], "language_probability": 0.99,
            "text": "".join(t["text"] for t in toks), "words": toks}


# ----------------------------------------------------------------------------- metrics


def speech_tokens(plan: dict) -> list[tuple[dict, dict]]:
    return [(c, t) for c in plan["cards"] if c["kind"] == "speech" for line in c["lines"] for t in line]


def truth_of(tok: dict, truth: list[tuple[float, float, str]]) -> str:
    """Speaker of the fixture word that overlaps the token most (ties: nearest centre)."""
    a, b = tok["start"], tok["end"]
    return max(truth, key=lambda w: (min(b, w[1]) - max(a, w[0]), -abs((w[0] + w[1]) / 2 - (a + b) / 2)))[2]


def metrics(plan: dict, truth, base: dict, event_labels: list[str]) -> dict:
    edges: dict[str, set] = {}
    per_card: dict[str, set] = {}
    for c, t in speech_tokens(plan):
        spk = truth_of(t, truth)
        per_card.setdefault(c["id"], set()).add(spk)
        if not t.get("emphasis"):  # emphasised words keep their category style by design
            st = {**base, **{k: v for k, v in (t.get("style") or {}).items() if v is not None}}
            edges.setdefault(spk, set()).add((st.get("outline"), st.get("outline2")))
    texts = [t["text"] for _, t in speech_tokens(plan)]
    return {"tokens": len(texts), "cards": len(per_card),
            "mixed_cards": sum(1 for s in per_card.values() if len(s) > 1),
            "event_text_tokens": sum(1 for x in texts if any(lbl.strip("()") in x for lbl in event_labels)),
            "edge_colours_per_speaker": {k: len(v) for k, v in sorted(edges.items())},
            "distinct_edge_colours": len(set.union(*edges.values())) if edges else 0}


# ----------------------------------------------------------------------------- main


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", help="put this directory first on sys.path (a tree containing telop_mcp/)")
    ap.add_argument("--demo-dir", help="folder with kr/whisper.json, kr.txt, kr_narration.wav (README hero call)")
    ap.add_argument("--json", help="also write the results here")
    a = ap.parse_args()
    if a.src:
        sys.path.insert(0, str(Path(a.src).resolve()))
    import pydantic_core

    import telop_mcp
    from telop_mcp import plan as planmod, server, styles

    res: dict = {"code": str(Path(telop_mcp.__file__).parent)}
    work = Path(tempfile.mkdtemp(prefix="bench-speakers-"))
    rows = []
    for name, lang, kind, clauses in (("whisperX-KR", "kr", "wx", False), ("whisperX-JA", "jp", "wx", False),
                                      ("whisperX-JA clauses", "jp", "wx", True), ("Scribe-KR", "kr", "sc", False),
                                      ("Scribe-JA", "jp", "sc", False), ("Scribe-JA clauses", "jp", "sc", True)):
        lab = label_words(lang, clauses)
        fx = whisperx(lang, lab) if kind == "wx" else scribe(lang, lab)
        path = work / f"{name.replace(' ', '_')}.json"
        path.write_text(json.dumps(fx, ensure_ascii=False, indent=1), encoding="utf-8")
        p = planmod.make_plan(transcript=str(path), language=DEMO[lang]["language"])
        base = styles.get_preset(p["preset"], p.get("style_overrides"))["base"]
        truth = [(wa, wb, s) for row in lab for _, wa, wb, s in row]
        m = metrics(p, truth, base, [e[0] for e in EVENTS[lang]] if kind == "sc" else [])
        # emphasised words keep their category style, so also measure with every word a base word
        off = planmod.make_plan(transcript=str(path), language=DEMO[lang]["language"], emphasis_density="off")
        m["distinct_edge_colours_emphasis_off"] = metrics(off, truth, base, [])["distinct_edge_colours"]
        m["turns"] = sum(1 for x, y in zip(truth, truth[1:]) if x[2] != y[2])
        if name == "whisperX-KR":
            m["segment_words"] = sum(len(seg[2].split()) for seg in DEMO["kr"]["segments"])
        rows.append((name, m))
    res["fixtures"] = dict(rows)

    def payload(**kw) -> dict:
        r = server.plan_telop(output_dir=str(Path(tempfile.mkdtemp(dir=work))), **kw)
        text = pydantic_core.to_json(r, fallback=str, indent=2).decode()  # the SDK's TextContent for a dict result
        plan_chars = len(json.dumps(json.loads(Path(r["plan_path"]).read_text(encoding="utf-8")), ensure_ascii=False))
        return {"duration_s": r["stats"]["duration"], "text_chars": len(text), "inline_plan": "plan" in r,
                "plan_json_chars": plan_chars}

    pay, same = {}, {}
    if a.demo_dir:
        d = Path(a.demo_dir)
        out = work / "hero"
        r = server.plan_telop(transcript=str(d / "kr" / "whisper.json"), script=(d / "kr.txt").read_text(encoding="utf-8"),
                              audio_path=str(d / "kr_narration.wav"), preset="kr-variety", output_dir=str(out))
        server.render_telop(plan_path=r["plan_path"], output_dir=str(out / "render"), preview=False)
        same["hero plan.json md5"] = hashlib.md5(Path(r["plan_path"]).read_bytes()).hexdigest()
        same["hero telop.ass md5"] = hashlib.md5((out / "render" / "telop.ass").read_bytes()).hexdigest()
        same["hero summary md5"] = hashlib.md5(r["summary"].encode()).hexdigest()
        pay["hero KR (transcript+script+audio)"] = payload(
            transcript=str(d / "kr" / "whisper.json"), script=(d / "kr.txt").read_text(encoding="utf-8"),
            audio_path=str(d / "kr_narration.wav"), preset="kr-variety")
    e2e = Path(__file__).resolve().parent.parent / "tests" / "test_e2e.py"
    srt = re.search(r'SRT = """(.*?)"""', e2e.read_text(encoding="utf-8"), re.S).group(1)
    r = server.plan_telop(transcript=srt, output_dir=str(work / "e2e"))
    same["e2e SRT plan.json md5"] = hashlib.md5(Path(r["plan_path"]).read_bytes()).hexdigest()
    same["e2e SRT result has inline plan"] = "plan" in r
    res["no_harm"] = same
    kr = DEMO["kr"]["script"] + "\n"
    for n in (8, 10, 24):
        pay[f"KR script x{n}"] = payload(script=kr * n)
    pay["JA script x24"] = payload(script=(DEMO["jp"]["script"] + "\n") * 24, language="ja")
    # the largest script-only plan that still goes inline: worst-case size of an inline result
    for lang in ("kr", "jp"):
        sents = chunks(DEMO[lang]["script"], False)
        best = None
        for k in range(1, 160):
            script = " ".join(sents[i % len(sents)] for i in range(k))
            if len(json.dumps(planmod.make_plan(script=script), ensure_ascii=False)) > 20_000:
                break
            best = k
        if best:
            pay[f"largest inline {lang.upper()} plan ({best} sents)"] = payload(
                script=" ".join(sents[i % len(sents)] for i in range(best)))
    res["payload"] = pay

    print(f"code: {res['code']}")
    print(f"{'fixture':22} {'tokens':>6} {'cards':>5} {'turns':>5} {'mixed':>5} {'event txt':>9} "
          f"{'edges/spk':>10} {'distinct':>8} {'distinct, emphasis off':>22}")
    for name, m in rows:
        print(f"{name:22} {m['tokens']:>6} {m['cards']:>5} {m['turns']:>5} {m['mixed_cards']:>5} "
              f"{m['event_text_tokens']:>9} {str(list(m['edge_colours_per_speaker'].values())):>10} "
              f"{m['distinct_edge_colours']:>8} {m['distinct_edge_colours_emphasis_off']:>22}")
    wk = res["fixtures"]["whisperX-KR"]
    print(f"whisperX-KR: {wk['tokens']} tokens for {wk['segment_words']} whitespace words in the segment texts")
    print(f"{'plan_telop result':36} {'dur s':>6} {'text chars':>10} {'plan json':>9}  inline")
    for k, v in pay.items():
        print(f"{k:36} {v['duration_s']:>6.1f} {v['text_chars']:>10,} {v['plan_json_chars']:>9,}  {v['inline_plan']}")
    for k, v in same.items():
        print(f"{k:36} {v}")
    if a.json:
        Path(a.json).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
