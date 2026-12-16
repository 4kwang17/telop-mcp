"""Canvas layout and caption_video: one test per rule, plus a regression test per bug found."""

import json
import re
import subprocess
import wave

import numpy as np
import pytest

from telop_mcp import ass, layout, render, styles, video
from telop_mcp.plan import make_plan

KR = "어제 편의점에서 복권을 한 장 샀거든요.\n근데 알고 보니 일등 당첨! 무려 이십억 원!\n대박! 진짜 미쳤다!\n사실 꿈이었어요. 완전 망했다.\n"
JP = "このラーメン、一杯いくらだと思います？\n実は、なんと三千円！\nマジでヤバい！\nでも、味は普通でした。\n"
SRT = "1\n00:00:00,200 --> 00:00:01,500\n대박! 진짜 미쳤다!\n"


def _ff(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *args], check=True)


def _probe(path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-show_entries",
                          "stream=codec_type,width,height,r_frame_rate,nb_read_packets:stream_side_data=rotation",
                          "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout
    return {s["codec_type"]: s for s in json.loads(out)["streams"]}


def _pcm(path, sr=16000) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr),
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def test_non_reference_canvases_keep_captions_on_screen():
    # f90e6d2 placed every caption at the 1080x1920 pixel position (y=1500), below a 720x1280 or 1920x1080 frame
    for w, h in [(720, 1280), (1920, 1080)]:
        plan = make_plan(script=KR, width=w, height=h)
        text = ass.build_ass(plan)[0]
        for m in re.finditer(r"\\(?:pos|move)\(([-\d.,]+)\)", text):
            v = [float(x) for x in m.group(1).split(",")]
            assert 0 <= v[0] <= w and 0 <= v[1] <= h, (w, h, m.group(0))
            if len(v) >= 4:
                assert 0 <= v[2] <= w and 0 <= v[3] <= h, (w, h, m.group(0))
        preset = styles.get_preset(plan["preset"])
        lay = plan["layout"]
        for card in plan["cards"]:
            geom = ass.card_geometry(preset, card, w, lay)
            height = sum(g["height"] for g in geom)
            top = lay["y"] - height if lay["anchor"] == "bottom" else lay["y"]
            assert top >= 0 and top + height + layout.sc(26, lay["scale"]) <= h, (w, h, card["id"])
            assert all(lay["x"] - g["width"] / 2 >= 0 and lay["x"] + g["width"] / 2 <= w for g in geom)


def test_relative_background_path_renders(tmp_path, monkeypatch):
    # f90e6d2: ffmpeg runs with cwd = the output folder -> "Error opening input file work/clip.mp4"
    (tmp_path / "work").mkdir()
    _ff("-f", "lavfi", "-i", "testsrc2=s=240x426:r=12:d=1", "-pix_fmt", "yuv420p", str(tmp_path / "work/clip.mp4"))
    monkeypatch.chdir(tmp_path)
    plan = make_plan(script="대박!", width=240, height=426, fps=12)
    res = render.render(plan, "out", background_spec="work/clip.mp4", preview=True)
    assert (tmp_path / "out/preview.mp4").stat().st_size > 0 and res["preview_probe"]["duration"] > 0


def test_layout_is_scale_invariant():
    def text_of(plan):
        return [[[t["text"] for t in line] for line in c["lines"]] for c in plan["cards"]]

    for script in (KR, JP):
        ref = text_of(make_plan(script=script, width=1080, height=1920))
        for w, h in [(720, 1280), (1440, 2560)]:
            assert text_of(make_plan(script=script, width=w, height=h)) == ref, (w, h)


def test_preview_audio_not_delayed_by_limiter_lookahead(tmp_path):
    # f90e6d2: alimiter's 5 ms look-ahead was not compensated, so every preview's audio ran 5 ms behind the frames
    sr = 48000
    click = np.zeros(sr, np.float32)
    click[sr // 2] = 0.8
    for name, x in (("sfx.wav", np.zeros(sr, np.float32)), ("voice.wav", click)):
        with wave.open(str(tmp_path / name), "wb") as fh:
            fh.setnchannels(1), fh.setsampwidth(2), fh.setframerate(sr)
            fh.writeframes((x * 32767).astype("<i2").tobytes())
    graph, label = render._audio_graph(0, True, False, [], -18.0, 0.0)
    _ff("-i", str(tmp_path / "sfx.wav"), "-i", str(tmp_path / "voice.wav"), "-filter_complex", graph, "-map", label,
        "-t", "1", "-ac", "1", str(tmp_path / "out.wav"))
    out = _pcm(tmp_path / "out.wav", sr)
    assert abs(int(np.argmax(np.abs(out))) - sr // 2) <= 2


def test_caption_clip_keeps_rotated_ntsc_clip_shape(tmp_path):
    # a phone-style clip: stored 320x180, display matrix 90 deg (shown 180x320), 30000/1001 fps
    raw, clip = tmp_path / "raw.mp4", tmp_path / "clip.mp4"
    _ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30000/1001:d=2", "-f", "lavfi", "-i",
        "anoisesrc=d=2:c=pink:seed=7:a=0.3", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(raw))
    _ff("-display_rotation", "90", "-i", str(raw), "-c", "copy", str(clip))
    info = video.media_info(str(clip))
    assert (info["width"], info["height"], info["fps_num"], info["fps_den"]) == (180, 320, 30000, 1001)
    res = video.caption_clip(str(clip), transcript=SRT, output_dir=str(tmp_path / "out"))
    assert json.loads(json.dumps(res))["stats"]["canvas"] == "180x320" and "plan" not in res
    src, out = _probe(clip), _probe(res["files"]["video"])
    assert (out["video"]["width"], out["video"]["height"]) == (180, 320)
    assert not any("rotation" in sd for sd in out["video"].get("side_data_list", []))
    assert out["video"]["r_frame_rate"] == "30000/1001"
    assert abs(int(out["video"]["nb_read_packets"]) - int(src["video"]["nb_read_packets"])) <= 1
    a, b = _pcm(clip), _pcm(res["files"]["video"])
    n = min(len(a), len(b))
    lags = range(-400, 401)  # +-25 ms at 16 kHz
    best = max(lags, key=lambda k: float(np.dot(a[max(0, -k):n - max(0, k)], b[max(0, k):n - max(0, -k)])))
    assert abs(best) / 16000 <= 1001 / 30000


def test_silent_clip_without_text_names_script_and_transcript(tmp_path):
    clip = tmp_path / "silent.mp4"
    _ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=1", "-pix_fmt", "yuv420p", str(clip))
    with pytest.raises(ValueError, match=r"`script`.*`transcript`"):
        video.caption_clip(str(clip))


def test_remotion_props_carry_video_background_and_bgm(tmp_path):
    # f90e6d2: a video background was put in <Img> (Telop.tsx) and timeline.json had no bgm and no duck windows
    srt = "1\n00:00:00,200 --> 00:00:01,000\n대박!\n\n2\n00:00:03,000 --> 00:00:03,800\n망했다.\n"
    _ff("-f", "lavfi", "-i", "testsrc2=s=160x90:r=10:d=1", "-pix_fmt", "yuv420p", str(tmp_path / "bg.mp4"))
    _ff("-f", "lavfi", "-i", "sine=f=220:d=2", str(tmp_path / "bgm.wav"))
    plan = make_plan(transcript=srt, width=160, height=90, fps=10)
    assert plan["ducks"]
    res = render.render(plan, str(tmp_path / "out"), background_spec=str(tmp_path / "bg.mp4"),
                        bgm_path=str(tmp_path / "bgm.wav"), preview=False, bgm_db=-12.0)
    props = json.loads(open(res["files"]["remotion_props"], encoding="utf-8").read())
    rdir = tmp_path / "out" / "remotion"
    assert props["backgroundIsVideo"] and (rdir / props["background"]).is_file()
    assert props["backgroundDurationInFrames"] == 10
    assert (rdir / props["bgm"]).is_file() and props["bgmDb"] == -12.0 and props["bgmDurationInFrames"] == 20
    assert [(d["start"], d["end"]) for d in props["ducks"]] == [(d["start"], d["end"]) for d in plan["ducks"]]
