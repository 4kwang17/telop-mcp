"""Transcript inputs: one test per rule / bug, inline JSON fixtures, no media and no ASR."""

import json
from pathlib import Path

import pydantic_core

from telop_mcp import server
from telop_mcp.plan import make_plan


def tokens(plan: dict) -> list[dict]:
    return [t for c in plan["cards"] if c["kind"] == "speech" for line in c["lines"] for t in line]


def whisperx(segments: list[tuple[str, list[tuple]]], lang: str = "ko") -> dict:
    """whisperX JSON: words carry no spaces; (word, start, end[, speaker])."""
    segs = []
    for text, ws in segments:
        words = [{"word": w[0], "start": w[1], "end": w[2], "score": 0.9, **({"speaker": w[3]} if len(w) > 3 else {})}
                 for w in ws]
        segs.append({"start": ws[0][1], "end": ws[-1][2], "text": text, "words": words})
    return {"segments": segs, "language": lang}


KR_WX = whisperx([(" 근데 알고 보니 일등 당첨이래요", [("근데", 0.0, 0.4), ("알고", 0.5, 0.8), ("보니", 0.85, 1.2),
                                                ("일등", 1.3, 1.7), ("당첨이래요", 1.75, 2.6)])])


def test_whisperx_korean_words_keep_spaces():
    # f90e6d2 glued the segment into one token: '근데알고보니일등당첨이래요'
    plan = make_plan(transcript=json.dumps(KR_WX, ensure_ascii=False, indent=1))
    assert [t["text"] for t in tokens(plan)] == ["근데", "알고", "보니", "일등", "당첨이래요"]
    # Japanese per-character whisperX words stay glued (tokens recorded on f90e6d2)
    text, t, ws = "実はなんと三千円！マジでヤバい", 0.0, []
    for c in text:
        ws.append({"word": c} if c == "！" else {"word": c, "start": round(t, 2), "end": round(t + 0.12, 2)})
        t += 0 if c == "！" else 0.13
    ja = {"segments": [{"start": 0.0, "end": round(t, 2), "text": text, "words": ws}], "language": "ja"}
    plan = make_plan(transcript=json.dumps(ja, ensure_ascii=False, indent=1), language="ja")
    assert [[t["text"] for line in c["lines"] for t in line] for c in plan["cards"]] == [
        ["実は", "なんと", "三千円！"], ["マジで", "ヤバい"]]


def test_inline_single_line_json_transcript():
    # f90e6d2 tested any single-line string under 4096 chars as a path: OSError [Errno 36] past 255 bytes
    s = json.dumps(KR_WX, ensure_ascii=False)
    assert "\n" not in s and len(s.encode()) > 255
    plan = make_plan(transcript=s)
    assert len(tokens(plan)) == 5


def test_scribe_audio_event_not_rendered_as_text():
    # f90e6d2 captioned the event: 'c2 (laughter) [대박:exclaim2]'
    def w(text, a, b, typ="word", spk="speaker_0"):
        return {"text": text, "type": typ, "start": a, "end": b, "speaker_id": spk, "logprob": -0.1}

    scribe = {"language_code": "kor", "language_probability": 0.99, "text": "진짜 웃겨 (laughter) 대박!", "words": [
        w("진짜", 0.0, 0.4), w(" ", 0.4, 0.45, "spacing"), w("웃겨", 0.45, 0.9), w(" ", 0.9, 1.0, "spacing"),
        w("(laughter)", 1.0, 2.6, "audio_event"), w(" ", 2.6, 2.7, "spacing"), w("대박!", 2.7, 3.2)]}
    plan = make_plan(transcript=json.dumps(scribe, ensure_ascii=False, indent=1))
    texts = [t["text"] for t in tokens(plan)]
    assert texts == ["진짜", "웃겨", "대박!"]
    assert plan["audio_events"] == [{"time": 1.0, "end": 2.6, "label": "laughter"}]
    # the clip already has the laugh: no cue, duck or silence card inside it (the 1.6 s gap is not a silence)
    assert not [q for q in plan["sfx_cues"] if 1.0 <= q["time"] <= 2.6]
    assert not plan["ducks"] and not [c for c in plan["cards"] if c["kind"] == "silence"]


def test_card_never_mixes_speakers():
    turns = [("어제", 0.0, 0.3, "SPEAKER_00"), ("복권", 0.35, 0.7, "SPEAKER_00"), ("샀는데", 0.75, 1.1, "SPEAKER_00"),
             ("진짜", 1.15, 1.4, "SPEAKER_01"), ("대박", 1.45, 1.8, "SPEAKER_01"),
             ("일등", 1.85, 2.1, "SPEAKER_00"), ("당첨", 2.15, 2.5, "SPEAKER_00"),
             ("와", 2.55, 2.7, "SPEAKER_01"), ("축하해", 2.75, 3.2, "SPEAKER_01")]
    wx = whisperx([(" " + " ".join(t[0] for t in turns), turns)])
    del wx["segments"][0]["words"][4]["speaker"]  # whisperX leaves a word unlabelled when no turn overlaps it
    plan = make_plan(transcript=json.dumps(wx, ensure_ascii=False, indent=1))
    edge = {}
    for c in plan["cards"]:  # who said it: the fixture words each token overlaps in time
        said = {w[3] for line in c["lines"] for t in line for w in turns if min(t["end"], w[2]) > max(t["start"], w[1])}
        assert len(said) == 1 and said == {c["speaker"]}
        for line in c["lines"]:
            for t in line:
                if not t["emphasis"]:
                    edge.setdefault(c["speaker"], set()).add((t["style"] or {}).get("outline2", "#FFFFFF"))
    assert all(len(v) == 1 for v in edge.values()) and len(set.union(*edge.values())) == 2
    assert list(plan["speakers"]) == ["SPEAKER_00", "SPEAKER_01"]


def test_script_speaker_prefix_stripped_and_assigned():
    plan = make_plan(script="A: 어제 복권 샀어.\nB: 진짜? 대박!\nA: 근데 꿈이었어.\n",
                     style_overrides={"speakers": {"B": {"name": "민수", "color": "#00FF00"}}})
    assert not any(":" in t["text"] for t in tokens(plan))
    assert [c["speaker"] for c in plan["cards"]] == ["A", "B", "B", "A"]
    assert plan["speakers"]["B"] == {"name": "민수", "color": "#00FF00", "edge": "outline2"}
    ja = make_plan(script="ボケ：実は三千円！\nツッコミ：高っ！", language="ja")
    assert [c["speaker"] for c in ja["cards"]] == ["ボケ", "ツッコミ"]
    # one 'label:' line is narration, not a dialogue; times are never labels
    narr = make_plan(script="주의: 뜨거워요.\n10:30에 만나요.")
    assert "speakers" not in narr and tokens(narr)[0]["text"] == "주의:"


def test_long_plan_result_under_50k_chars(tmp_path):
    para = ("어제 편의점에서 복권을 한 장 샀거든요. 근데 알고 보니 일등 당첨! 무려 이십억 원! "
            "대박! 진짜 미쳤다! 사실 꿈이었어요. 완전 망했다.\n")
    res = server.plan_telop(script=para * 8, output_dir=str(tmp_path))
    text = pydantic_core.to_json(res, fallback=str, indent=2).decode()  # what the SDK sends as TextContent
    assert res["stats"]["duration"] > 80
    assert len(text) < 50_000 and "plan" not in res and "plan_path" in res["note"]
    assert json.loads(Path(res["plan_path"]).read_text(encoding="utf-8"))["cards"]
