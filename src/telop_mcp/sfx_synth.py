"""Procedural variety-show SFX, synthesised from scratch with numpy.

Every sound in ``telop_mcp/sfx/`` is produced by the functions below (no samples, no recordings), so the
library is released under CC0-1.0. Regenerate it with::

    python -m telop_mcp.sfx_synth src/telop_mcp/sfx

The output is deterministic (fixed seeds): running it again gives byte-identical WAV files.
"""

from __future__ import annotations

import json
import sys
import wave
from pathlib import Path

import numpy as np

SR = 48_000
TAU = 2 * np.pi


def _t(seconds: float) -> np.ndarray:
    return np.arange(int(round(seconds * SR))) / SR


def _phase(freq: np.ndarray) -> np.ndarray:
    """Integrate an instantaneous-frequency curve (Hz) into a phase curve (radians)."""
    return TAU * np.cumsum(freq) / SR


def _onepole_lp(x: np.ndarray, cutoff: float) -> np.ndarray:
    a = np.exp(-TAU * cutoff / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc = (1 - a) * v + a * acc
        y[i] = acc
    return y


def _hp(x: np.ndarray, cutoff: float) -> np.ndarray:
    return x - _onepole_lp(x, cutoff)


def _shaped_noise(n: int, center, bw_oct, rng: np.random.Generator, n_fft: int = 1024, hop: int = 256) -> np.ndarray:
    """Noise whose spectrum is a log-frequency Gaussian around ``center(t)`` Hz, ``bw_oct(t)`` octaves wide."""
    freqs = np.fft.rfftfreq(n_fft, 1 / SR)
    lf = np.log2(np.maximum(freqs, 1.0))
    win = np.hanning(n_fft)
    frames = n // hop + 2
    out = np.zeros(frames * hop + n_fft)
    for i in range(frames):
        t = i * hop / SR
        mag = np.exp(-0.5 * ((lf - np.log2(center(t))) / bw_oct(t)) ** 2)
        spec = mag * np.exp(1j * rng.uniform(0, TAU, len(freqs)))
        out[i * hop: i * hop + n_fft] += np.fft.irfft(spec, n_fft) * win
    out = out[n_fft // 2: n_fft // 2 + n]
    return out / (np.abs(out).max() + 1e-12)


def _place(dst: np.ndarray, src: np.ndarray, at: float, gain: float = 1.0) -> None:
    i = int(round(at * SR))
    if i >= len(dst):
        return
    m = min(len(src), len(dst) - i)
    seg = src[:m].copy()
    k = min(m, int(0.006 * SR))
    if k:
        seg[-k:] *= np.linspace(1, 0, k)  # no click where a placed sound is cut off
    dst[i: i + m] += gain * seg


def _fade(x: np.ndarray, fade_in: float = 0.002, fade_out: float = 0.03) -> np.ndarray:
    x = x.copy()
    a, b = int(fade_in * SR), int(fade_out * SR)
    if a:
        x[:a] *= np.linspace(0, 1, a)
    if b:
        x[-b:] *= np.linspace(1, 0, b)
    return x


def _norm(x: np.ndarray, peak: float = 0.89) -> np.ndarray:
    return x / (np.abs(x).max() + 1e-12) * peak


# ---------------------------------------------------------------- sounds


def boing() -> np.ndarray:
    """띠용: jaw-harp spring twang that glides up and wobbles."""
    t = _t(0.8)
    f = 150 * (1 + 1.1 * (1 - np.exp(-t / 0.16)))
    f = f * (1 + 0.11 * np.sin(TAU * 11 * t) * np.exp(-t / 0.45))
    ph = _phase(f)
    formant = 650 + 1500 * (1 - np.exp(-t / 0.12))  # 'dee-YONG' vowel sweep
    sig = np.zeros_like(t)
    for k in range(1, 14):
        fk = f * k
        w = np.exp(-0.5 * ((fk - formant) / 420) ** 2) + 0.25 / k
        sig += w * np.sin(k * ph) / k**0.6
    env = (1 - np.exp(-t / 0.004)) * np.exp(-t / 0.3)
    return _norm(_fade(sig * env))


def whoosh() -> np.ndarray:
    """휙: swept band-noise pass-by (loudest at 0.30 s)."""
    rng = np.random.default_rng(2)
    t = _t(0.75)
    center = lambda s: 350 + 2600 * np.exp(-((s - 0.3) / 0.16) ** 2) + 300 * s
    n = _shaped_noise(len(t), center, lambda s: 0.55, rng)
    env = np.exp(-((t - 0.3) / 0.13) ** 2) ** 0.7
    return _norm(_fade(n * env, 0.01, 0.05))


def pop() -> np.ndarray:
    """뿅/ポン: short cork pop with a falling pitch."""
    t = _t(0.16)
    f = 260 + 1000 * np.exp(-t / 0.018)
    sig = np.sin(_phase(f)) * (1 - np.exp(-t / 0.0008)) * np.exp(-t / 0.035)
    rng = np.random.default_rng(3)
    click = _hp(rng.standard_normal(len(t)), 2500) * np.exp(-t / 0.0015) * 0.5
    return _norm(_fade(sig + click, 0.0005, 0.02))


def ding() -> np.ndarray:
    """딩/チーン: bright bell strike (inharmonic partials)."""
    t = _t(1.5)
    f0 = 1567.98  # G6
    sig = np.zeros_like(t)
    for ratio, amp, dec in [(1, 1, 0.9), (2.0, 0.32, 0.55), (2.76, 0.45, 0.38), (5.40, 0.22, 0.2), (8.93, 0.1, 0.09)]:
        sig += amp * np.sin(TAU * f0 * ratio * t) * np.exp(-t / dec)
    sig *= 1 - np.exp(-t / 0.0015)
    return _norm(_fade(sig, 0.0005, 0.08))


def crash() -> np.ndarray:
    """와장창/ガシャーン: impact, breaking glass shards and metal ring."""
    rng = np.random.default_rng(4)
    t = _t(1.7)
    out = np.zeros_like(t)
    for at, size in [(0.0, 1.0), (0.17, 0.7)]:
        tt = _t(0.25)
        out_th = np.sin(_phase(70 + 60 * np.exp(-tt / 0.02))) * np.exp(-tt / 0.08)
        _place(out, out_th, at, 0.9 * size)
        burst = _hp(rng.standard_normal(int(0.5 * SR)), 1200) * np.exp(-_t(0.5) / 0.12)
        _place(out, burst, at, 0.55 * size)
    shards = rng.exponential(0.22, 70)
    for at in shards[shards < 1.3]:
        d = rng.uniform(0.03, 0.14)
        tt = _t(d * 4)
        f = rng.uniform(2400, 7800)
        ping = np.sin(TAU * f * tt) * np.exp(-tt / d) + 0.4 * np.sin(TAU * f * 1.51 * tt) * np.exp(-tt / (d / 2))
        _place(out, ping, 0.02 + at, rng.uniform(0.1, 0.35) * np.exp(-at / 0.6))
    ring = sum(np.sin(TAU * f * t + rng.uniform(0, TAU)) * np.exp(-t / rng.uniform(0.3, 0.7))
               for f in rng.uniform(430, 1600, 6))
    out += 0.06 * ring
    return _norm(_fade(np.tanh(1.4 * out), 0.0005, 0.15))


def scratch() -> np.ndarray:
    """끼익/レコードスクラッチ: vinyl scratch, back-and-forth stroke ending on a stop."""
    rng = np.random.default_rng(5)
    t = _t(0.62)
    rate = np.zeros_like(t)
    for a, b, peak in [(0.0, 0.2, -2.6), (0.22, 0.46, 3.2)]:
        m = (t >= a) & (t < b)
        rate[m] = peak * np.sin(np.pi * (t[m] - a) / (b - a)) ** 1.5
    pos = np.cumsum(rate) / SR
    tone = sum(((f * pos) % 1.0 - 0.5) * a for f, a in [(110, 1.0), (164.8, 0.7), (220, 0.5), (329.6, 0.3)])
    tone = _onepole_lp(tone, 3500)
    noise = _shaped_noise(len(t), lambda s: 900 + 2600 * abs(np.interp(s, t, rate)) / 3.2, lambda s: 0.7, rng)
    speed = np.abs(rate) / 3.2
    sig = (0.8 * tone + 0.45 * noise) * speed**0.7
    return _norm(_fade(sig, 0.001, 0.04))


def crickets() -> np.ndarray:
    """정적/シーン: awkward-silence crickets (pair this cue with a BGM duck)."""
    rng = np.random.default_rng(6)
    t = _t(2.8)
    out = np.zeros_like(t)
    for carrier, start, period, gain in [(4550, 0.12, 0.62, 1.0), (4980, 0.43, 0.71, 0.6)]:
        at = start
        while at < 2.5:
            for p in range(4):
                tt = _t(0.018)
                pulse = np.sin(TAU * carrier * tt) * np.sin(np.pi * tt / 0.018) ** 2
                _place(out, pulse, at + p * 0.03, gain)
            at += period + rng.uniform(-0.05, 0.05)
    return _norm(_fade(out, 0.05, 0.3), 0.5)


def dodon() -> np.ndarray:
    """ドドン: two taiko hits (small 'do', big 'DON')."""
    rng = np.random.default_rng(7)
    t = _t(1.5)
    out = np.zeros_like(t)
    for at, size, dec in [(0.0, 0.55, 0.12), (0.2, 1.0, 0.45)]:
        tt = _t(1.2)
        f = 88 * (1 + 0.6 * np.exp(-tt / 0.02))
        body = np.sin(_phase(f)) * np.exp(-tt / dec) + 0.35 * np.sin(_phase(f * 2.3)) * np.exp(-tt / (dec / 3))
        stick = _onepole_lp(rng.standard_normal(len(tt)), 1800) * np.exp(-tt / 0.008) * 2.0
        _place(out, (body + stick) * (1 - np.exp(-tt / 0.001)), at, size)
    return _norm(_fade(np.tanh(1.8 * out), 0.0005, 0.1))


def zun() -> np.ndarray:
    """ズーン: heavy low drop for a gloomy twist."""
    rng = np.random.default_rng(8)
    t = _t(1.9)
    f = 38 + 85 * np.exp(-t / 0.35)
    ph = _phase(f)
    sub = np.sin(ph) + 0.5 * np.sin(2 * ph) + 0.25 * np.sin(3 * ph)
    rumble = _onepole_lp(rng.standard_normal(len(t)), 180)
    rumble /= np.abs(rumble).max() + 1e-12
    env = (1 - np.exp(-t / 0.012)) * np.exp(-t / 0.75)
    sig = _onepole_lp(np.tanh(2.2 * (sub + 0.5 * rumble) * env), 900)
    return _norm(_fade(sig, 0.001, 0.25))


def sparkle() -> np.ndarray:
    """キラキラ/반짝: rising glockenspiel twinkles over a soft shimmer."""
    rng = np.random.default_rng(9)
    t = _t(1.4)
    out = np.zeros_like(t)
    penta = [0, 2, 4, 7, 9]
    notes = [1046.5 * 2 ** ((12 * o + s) / 12) for o in range(3) for s in penta][:14]
    for i, f in enumerate(notes):
        at = 0.05 * i + rng.uniform(0, 0.015)
        tt = _t(0.5)
        ping = (np.sin(TAU * f * tt) + 0.3 * np.sin(TAU * f * 4.07 * tt) * np.exp(-tt / 0.03)) * np.exp(-tt / 0.22)
        _place(out, ping, at, 0.5 + 0.5 * rng.random())
    shimmer = _shaped_noise(len(t), lambda s: 8500, lambda s: 0.35, rng) * np.exp(-((t - 0.45) / 0.35) ** 2)
    out += 0.12 * shimmer
    return _norm(_fade(out, 0.001, 0.2))


def drumroll() -> np.ndarray:
    """드럼롤: snare roll with crescendo, cymbal + kick hit at 1.80 s (the reveal point)."""
    rng = np.random.default_rng(10)
    t = _t(2.6)
    out = np.zeros_like(t)
    hit_at = 1.8
    at = 0.0
    while at < hit_at - 0.03:
        tt = _t(0.06)
        snare = _hp(rng.standard_normal(len(tt)), 1500) * np.exp(-tt / 0.022) + 0.5 * np.sin(TAU * 190 * tt) * np.exp(-tt / 0.03)
        _place(out, snare, at, 0.18 + 0.6 * (at / hit_at) ** 1.6)
        at += 1 / 28 + rng.uniform(-0.003, 0.003)
    tt = _t(0.8)
    cym = _shaped_noise(len(tt), lambda s: 7000, lambda s: 0.9, rng) * np.exp(-tt / 0.32)
    kick = np.sin(_phase(55 + 90 * np.exp(-tt / 0.03))) * np.exp(-tt / 0.2)
    _place(out, 0.9 * cym + 1.1 * kick, hit_at)
    return _norm(_fade(np.tanh(1.3 * out), 0.001, 0.2))


def dundun() -> np.ndarray:
    """뚜둥/ジャジャーン: two dramatic brass-like stabs for a reveal."""
    t = _t(1.3)
    out = np.zeros_like(t)
    chord = [110.0, 164.81, 220.0, 261.63]
    for at, dur in [(0.0, 0.14), (0.27, 0.7)]:
        tt = _t(dur + 0.3)
        saw = sum(((f * tt) % 1.0 - 0.5) for f in chord)
        brass = _onepole_lp(saw, 1400) * np.exp(-np.maximum(tt - dur, 0) / 0.08) * (1 - np.exp(-tt / 0.006))
        timp = np.sin(_phase(73 + 40 * np.exp(-tt / 0.03))) * np.exp(-tt / 0.3)
        _place(out, brass + 0.6 * timp, at)
    return _norm(_fade(np.tanh(1.5 * out), 0.001, 0.12))


# name -> (function, metadata). ``anchor`` is the offset (s) inside the file that should land on the cue time.
LIBRARY: dict[str, tuple] = {
    "boing": (boing, {"ko": "띠용", "ja": "ビヨーン", "use": "surprise, absurdity, a reaction word", "anchor": 0.0, "gain_db": -4}),
    "whoosh": (whoosh, {"ko": "휙", "ja": "シュッ", "use": "fast movement, topic change, a word sliding in", "anchor": 0.3, "gain_db": -7}),
    "pop": (pop, {"ko": "뿅", "ja": "ポン", "use": "light emphasis, questions, laughter, a caption popping in", "anchor": 0.0, "gain_db": -8}),
    "ding": (ding, {"ko": "딩", "ja": "チーン", "use": "numbers, prices, correct answers", "anchor": 0.0, "gain_db": -9}),
    "crash": (crash, {"ko": "와장창", "ja": "ガシャーン", "use": "failure, something breaking, a plan collapsing", "anchor": 0.0, "gain_db": -6}),
    "scratch": (scratch, {"ko": "끼익 (스크래치)", "ja": "キュッ (スクラッチ)", "use": "twist, record-stop moment, 'wait, what?'", "anchor": 0.0, "gain_db": -6}),
    "crickets": (crickets, {"ko": "정적 (귀뚤귀뚤)", "ja": "シーン (虫の声)", "use": "awkward silence; pair with a BGM duck", "anchor": 0.0, "gain_db": -12}),
    "dodon": (dodon, {"ko": "두둥 (북)", "ja": "ドドン", "use": "impact, announcement, big reveal (JP variety staple)", "anchor": 0.2, "gain_db": -4}),
    "zun": (zun, {"ko": "쿵 (저음)", "ja": "ズーン", "use": "gloomy twist, disappointment, shock", "anchor": 0.0, "gain_db": -4}),
    "sparkle": (sparkle, {"ko": "반짝", "ja": "キラキラ", "use": "success, cute or shiny things, a win", "anchor": 0.0, "gain_db": -10}),
    "drumroll": (drumroll, {"ko": "드럼롤", "ja": "ドラムロール", "use": "build-up before a number or result reveal (anchor = final hit)", "anchor": 1.8, "gain_db": -8}),
    "dundun": (dundun, {"ko": "뚜둥", "ja": "ジャジャーン", "use": "dramatic reveal, twist with a punchline", "anchor": 0.27, "gain_db": -5}),
}


def write_wav(path: Path, x: np.ndarray, sr: int = SR) -> None:
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def build(out_dir: str | Path) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    catalog = {}
    for name, (fn, meta) in LIBRARY.items():
        x = fn().astype(np.float64)
        write_wav(out / f"{name}.wav", x)
        catalog[name] = {**meta, "file": f"{name}.wav", "seconds": round(len(x) / SR, 3), "description": fn.__doc__}
    (out / "catalog.json").write_text(json.dumps(
        {"license": "CC0-1.0", "generator": "telop_mcp.sfx_synth", "sample_rate": SR, "sounds": catalog},
        ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return catalog


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).parent / "sfx")
    for k, v in build(target).items():
        print(f"{k:9s} {v['seconds']:5.2f}s  {v['ko']} / {v['ja']}")
