"""Toolchain and font resolution: one test per rule, no font files from disk and no network."""

import importlib
import os
import re
import shutil
import struct
import subprocess
import sys

import pytest

import telop_mcp
from telop_mcp import fonts, render, server, styles, toolchain
from telop_mcp.plan import make_plan

POSIX = pytest.mark.skipif(os.name == "nt", reason="fake executables are shell scripts")


def sfnt(family: str, first: int = 0x20, last: int = 0xD7A3) -> bytes:
    """A minimal TrueType file in memory: a 'name' table (family, full name) and a format-4 'cmap'."""
    recs, strings = b"", b""
    for nid, s in ((1, family), (4, family + " Regular")):
        b = s.encode("utf-16-be")
        recs += struct.pack(">6H", 3, 1, 0x409, nid, len(b), len(strings))
        strings += b
    name = struct.pack(">3H", 0, 2, 6 + 12 * 2) + recs + strings
    seg = 2  # [first..last] and the 0xFFFF terminator
    sub = (struct.pack(">7H", 4, 16 + 8 * seg, 0, 2 * seg, 0, 0, 0) + struct.pack(">2H", last, 0xFFFF) + b"\0\0"
           + struct.pack(">2H", first, 0xFFFF) + struct.pack(">2h", 1, 1) + struct.pack(">2H", 0, 0))
    cmap = struct.pack(">2H", 0, 1) + struct.pack(">2HI", 3, 1, 12) + sub
    head = struct.pack(">I4H", 0x00010000, 2, 0, 0, 0)
    off = 12 + 16 * 2
    dirs = struct.pack(">4sIII", b"cmap", 0, off, len(cmap)) + struct.pack(">4sIII", b"name", 0, off + len(cmap),
                                                                          len(name))
    return head + dirs + cmap + name


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """Empty font cache, a fixed set of 'system' families, fresh toolchain lookups."""
    monkeypatch.setenv("TELOP_FONT_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("TELOP_FFMPEG", raising=False)
    monkeypatch.setattr(fonts, "system_families", lambda: frozenset({"Black Han Sans", "Noto Sans CJK KR Black"}))
    toolchain._pick.cache_clear()
    yield tmp_path
    toolchain._pick.cache_clear()


def ko_plan():
    return make_plan(script="근데 대박! 이십억 원!", language="ko", preset="kr-variety")


def fake_exe(path, filters: str, fail_on: str = "subtitles="):
    path.write_text("#!/bin/sh\n"
                    f'case "$*" in *-filters*) printf " .. {filters}  V->V  x\\n"; exit 0;; esac\n'
                    f'case "$*" in *{fail_on}*) echo "No such filter: subtitles" >&2; exit 1;; esac\n'
                    "exit 0\n")
    path.chmod(0o755)
    return str(path)


def test_fonts_dir_family_wins_over_system_stack(isolated, monkeypatch):
    # f90e6d2 wrote the first fc-list family of the stack (here 'Black Han Sans') and ignored fonts_dir
    fdir = isolated / "myfonts"
    fdir.mkdir()
    (fdir / "DoHyeon.ttf").write_bytes(sfnt("Do Hyeon"))
    calls = []
    monkeypatch.setattr(render, "_ffmpeg", lambda args, cwd: calls.append(args))
    out = isolated / "out"
    res = render.render(ko_plan(), str(out), fonts_dir=str(fdir), background_spec="plain:#202020")
    assert "Style: Telop,Do Hyeon," in (out / "telop.ass").read_text(encoding="utf-8")
    assert res["font"]["font"] == "Do Hyeon" and res["font"]["source"] == "fonts_dir"
    assert calls and (out / "telop_fonts" / "DoHyeon.ttf").exists()


@POSIX
def test_filtergraph_has_no_absolute_fontsdir(isolated, monkeypatch):
    # f90e6d2 wrote fontsdir='<absolute fonts_dir>': on Windows the drive colon splits the filter options and
    # the backslashes are escapes. Folder names with both, on every subtitles filter (preview and comparison).
    fdir = isolated / "C:\\Users\\me\\fonts"
    fdir.mkdir()
    (fdir / "DoHyeon.ttf").write_bytes(sfnt("Do Hyeon"))
    graphs = []
    monkeypatch.setattr(render, "_ffmpeg", lambda args, cwd: graphs.append(args[args.index("-filter_complex") + 1]))
    render.render(ko_plan(), str(isolated / "D:\\out"), fonts_dir=str(fdir), background_spec="plain:#202020",
                  comparison=True)
    subs = [m for g in graphs for m in re.findall(r"subtitles=([^,;\[]+)", g)]
    assert len(subs) == 3  # preview + both halves of the comparison
    for opts in subs:
        kv = dict(o.split("=", 1) for o in opts.split(":"))
        assert set(kv) == {"filename", "fontsdir"} and kv["fontsdir"] == "telop_fonts"
        assert "\\" not in opts and not os.path.isabs(kv["fontsdir"])


def test_os_font_dir_found_without_fc_list(tmp_path, monkeypatch):
    # f90e6d2 asked only fc-list, which macOS and Windows lack: no installed font was ever found there
    osdir = tmp_path / "Fonts"
    osdir.mkdir()
    (osdir / "malgun.ttf").write_bytes(sfnt("Malgun Gothic"))
    monkeypatch.setenv("PATH", str(tmp_path / "bin-without-fc-list"))
    monkeypatch.setenv("TELOP_OS_FONT_DIRS", str(osdir))
    monkeypatch.setenv("TELOP_FONT_CACHE", str(tmp_path / "cache"))
    fonts.system_families.cache_clear()
    try:
        fc = fonts.resolve(styles.get_preset("kr-variety")["fonts"], text="대박")
        assert (fc.family, fc.source, fc.missing) == ("Malgun Gothic", "os_folder", [])
        assert fonts.stage([fc], tmp_path / "out") == "telop_fonts"
        assert (tmp_path / "out" / "telop_fonts" / "malgun.ttf").exists()
    finally:
        fonts.system_families.cache_clear()


def test_transcribe_imports_without_fcntl(tmp_path, monkeypatch):
    # f90e6d2 imported fcntl at module level: ImportError on Windows, which has no fcntl
    monkeypatch.setitem(sys.modules, "fcntl", None)
    monkeypatch.delitem(sys.modules, "telop_mcp.transcribe", raising=False)
    monkeypatch.setattr(telop_mcp, "transcribe", None, raising=False)  # undone after the test
    tr = importlib.import_module("telop_mcp.transcribe")
    assert tr.fcntl is None
    monkeypatch.setenv("TELOP_GPU_LOCK", str(tmp_path / "gpu.lock"))
    with tr._gpu_lock():
        pass


def test_cached_whisper_model_loads_without_hub_check(monkeypatch):
    # 0.2.0 before this fix: every transcription asked huggingface.co for the model revision, although the README
    # and the server instructions say the network is used once, to download the model
    import types

    from telop_mcp import transcribe as tr

    calls = []

    class FakeWhisper:
        cached = {"medium"}

        def __init__(self, model, local_files_only=False, **kw):
            calls.append((model, local_files_only))
            if local_files_only and model not in self.cached:
                raise FileNotFoundError(model)  # huggingface_hub's LocalEntryNotFoundError is a FileNotFoundError

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeWhisper))
    tr._load_model("medium", device="cpu")
    assert calls == [("medium", True)]  # cached: no hub request
    calls.clear()
    tr._load_model("large-v3", device="cpu")
    assert calls == [("large-v3", True), ("large-v3", False)]  # not cached: download as before


def test_unknown_requested_font_warns_by_name(isolated):
    res = render.render(ko_plan(), str(isolated / "out"), font="Nonexistent Telop Font", preview=False,
                        background_spec="none")
    assert res["font"]["font"] == "Black Han Sans"
    assert any("Nonexistent Telop Font" in w for w in res["warnings"])


def test_missing_glyphs_are_named(isolated):
    fdir = isolated / "latin"
    fdir.mkdir()
    (fdir / "Latin.ttf").write_bytes(sfnt("Latin Only", 0x20, 0x7E))
    fc = fonts.resolve(["Latin Only"], fonts_dir=str(fdir), text="OK 대박!")
    assert fc.missing == ["대", "박"] and any("대박" in w for w in fc.warnings)


@POSIX
def test_ffmpeg_without_libass_falls_back(isolated, monkeypatch):
    # e.g. Homebrew's core ffmpeg formula: no libass, so the subtitles filter does not exist
    bindir = isolated / "bin"
    bindir.mkdir()
    lite = fake_exe(bindir / "ffmpeg", "scale")
    bundled = fake_exe(isolated / "ffmpeg-bundled", "subtitles", fail_on="never-matches")
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.setattr(toolchain, "_bundled_exe", lambda: bundled)
    assert toolchain.ffmpeg_exe() == bundled
    assert toolchain.ffmpeg_exe(libass=False) == lite  # decoding/probing may keep the PATH binary


def test_missing_ffmpeg_error_has_install_hint(isolated, monkeypatch):
    monkeypatch.setenv("PATH", str(isolated / "empty"))
    monkeypatch.setattr(toolchain, "_bundled_exe", lambda: None)
    with pytest.raises(server.ToolError) as e:
        server.render_telop(plan=ko_plan(), output_dir=str(isolated / "out"))
    msg = str(e.value)
    assert "ffmpeg was not found" in msg and all(k in msg for k in ("brew", "winget", "apt"))


def test_fetch_rejects_checksum_mismatch(isolated, monkeypatch):
    monkeypatch.setattr(fonts, "_download", lambda url, timeout: b"not the font")
    with pytest.raises(fonts.FontFetchError, match="sha256 mismatch"):
        fonts.fetch("ko")
    assert not list((isolated / "cache").rglob("*.ttf"))


@POSIX
@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg + ffprobe")
def test_media_info_without_ffprobe_matches_ffprobe(isolated, monkeypatch):
    # 29.97 fps, display-rotated by 90 degrees, with audio: the shapes phone clips come in
    clip, rot = isolated / "clip.mp4", isolated / "rot.mp4"
    ff = shutil.which("ffmpeg")
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30000/1001", "-f", "lavfi", "-i",
                    "sine=f=440", "-t", "1", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(clip)], check=True)
    subprocess.run([ff, "-v", "error", "-display_rotation", "90", "-i", str(clip), "-c", "copy", str(rot)],
                   check=True)
    with_probe = toolchain.media_info(rot)
    bindir = isolated / "only-ffmpeg"
    bindir.mkdir()
    (bindir / "ffmpeg").symlink_to(ff)
    monkeypatch.setenv("PATH", str(bindir))
    assert toolchain.ffprobe_exe() is None
    without = toolchain.media_info(rot)
    assert with_probe["width"] == 180 and with_probe["height"] == 320 and with_probe["fps_num"] == 30000
    assert abs(without.pop("duration") - with_probe.pop("duration")) <= 0.011
    assert without == with_probe


@POSIX
@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg + ffprobe")
def test_cover_art_is_not_a_video_stream(isolated, monkeypatch):
    # merge regression: toolchain.media_info took an mp3's embedded cover art for footage (video.py had skipped it)
    ff, song = shutil.which("ffmpeg"), isolated / "song.mp3"
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=1", "-f", "lavfi", "-i",
                    "color=c=red:s=64x64:d=0.1", "-map", "0:a", "-map", "1:v", "-frames:v", "1", "-c:v", "png",
                    "-disposition:v", "attached_pic", "-c:a", "libmp3lame", str(song)], check=True)
    assert toolchain.media_info(song)["width"] == 0
    bindir = isolated / "only-ffmpeg"
    bindir.mkdir()
    (bindir / "ffmpeg").symlink_to(ff)
    monkeypatch.setenv("PATH", str(bindir))
    assert toolchain.ffprobe_exe() is None and toolchain.media_info(song)["width"] == 0
