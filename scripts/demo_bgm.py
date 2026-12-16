"""A light 'variety show' music bed synthesised with numpy (CC0), used only to show BGM ducking in the demo.

    python scripts/demo_bgm.py out.wav [seconds]
"""

import sys
import wave

import numpy as np

SR = 48_000


def note(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def render(seconds: float = 20.0, bpm: float = 118.0) -> np.ndarray:
    rng = np.random.default_rng(1)
    n = int(seconds * SR)
    out = np.zeros(n)
    beat = 60 / bpm
    prog = [(48, [60, 64, 67]), (45, [60, 64, 69]), (41, [60, 65, 69]), (43, [59, 62, 67])]  # C Am F G
    t_bar = 4 * beat
    bars = int(seconds / t_bar) + 1
    for b in range(bars):
        root, chord = prog[b % 4]
        for k in range(8):  # eighth notes
            t0 = b * t_bar + k * beat / 2
            i = int(t0 * SR)
            if i >= n:
                break
            seg = np.arange(int(0.45 * SR)) / SR
            m = min(len(seg), n - i)
            if k % 2 == 0:  # bass on the beat
                f = note(root - 12 + (7 if k in (2, 6) else 0))
                out[i:i + m] += 0.28 * np.tanh(2 * np.sin(2 * np.pi * f * seg[:m])) * np.exp(-seg[:m] / 0.18)
            else:  # plucky chord stab off the beat
                stab = sum(np.sign(np.sin(2 * np.pi * note(p) * seg[:m])) * 0.5 + np.sin(2 * np.pi * note(p + 12) * seg[:m])
                           for p in chord)
                out[i:i + m] += 0.05 * stab * np.exp(-seg[:m] / 0.07)
            hat = rng.standard_normal(int(0.03 * SR))
            hat = np.diff(hat, prepend=0) * np.exp(-np.arange(len(hat)) / SR / 0.008)
            mh = min(len(hat), n - i)
            out[i:i + mh] += 0.06 * hat[:mh]
            if k in (0, 4):  # kick
                ks = np.arange(int(0.25 * SR)) / SR
                mk = min(len(ks), n - i)
                out[i:i + mk] += 0.45 * np.sin(2 * np.pi * (50 + 80 * np.exp(-ks[:mk] / 0.03)) * ks[:mk]) * np.exp(-ks[:mk] / 0.12)
    out /= np.abs(out).max() + 1e-9
    fade = int(0.5 * SR)
    out[-fade:] *= np.linspace(1, 0, fade)
    return out * 0.8


if __name__ == "__main__":
    x = render(float(sys.argv[2]) if len(sys.argv) > 2 else 20.0)
    pcm = (x * 32767).astype("<i2")
    with wave.open(sys.argv[1], "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
