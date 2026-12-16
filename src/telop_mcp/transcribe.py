"""Optional local transcription with faster-whisper (install the ``transcribe`` extra).

GPU work can be serialised with other jobs on the machine: set ``TELOP_GPU_LOCK=/path/to/gpu.lock`` and the
CUDA run holds an exclusive ``flock`` on that file. Without CUDA (or if it fails) the run falls back to CPU int8.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
from pathlib import Path

DEFAULT_MODEL = "medium"  # resolves to Systran/faster-whisper-medium (CTranslate2), works for ko and ja


@contextlib.contextmanager
def _gpu_lock():
    path = os.environ.get("TELOP_GPU_LOCK")
    if not path:
        yield
        return
    with open(path, "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def available() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True


def _preload_cuda_libs() -> None:
    """ctranslate2 dlopen()s libcublas.so.12 / libcudnn.so.9. When they come from the pip wheels of the [cuda]
    extra they are not on the loader path, so load them globally first (no LD_LIBRARY_PATH needed)."""
    import ctypes
    import glob
    import site
    import sys

    roots = list(dict.fromkeys(site.getsitepackages() + [p for p in sys.path if p.endswith("site-packages")]))
    for pat in ("nvidia/cublas/lib/libcublasLt.so.12", "nvidia/cublas/lib/libcublas.so.12",
                "nvidia/cudnn/lib/libcudnn*.so.9"):
        for root in roots:
            for f in sorted(glob.glob(os.path.join(root, pat))):
                try:
                    ctypes.CDLL(f, mode=ctypes.RTLD_GLOBAL)
                except OSError:
                    pass


def _cuda_ok() -> bool:
    try:
        _preload_cuda_libs()
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def _decode_16k(audio_path: str):
    """Decode with the ffmpeg CLI (faster-whisper's PyAV path breaks with some PyAV releases)."""
    import subprocess

    import numpy as np

    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", audio_path, "-f", "f32le", "-ac", "1",
                          "-ar", "16000", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def transcribe(audio_path: str, language: str | None = None, model: str = DEFAULT_MODEL,
               device: str = "auto", initial_prompt: str | None = None) -> dict:
    """Return a faster-whisper style dict: {language, duration, device, model, segments:[{start,end,text,words:[...]}]}."""
    if not available():
        raise RuntimeError("faster-whisper is not installed. Install the extra: "
                           "uvx --from 'telop-mcp[transcribe] @ git+https://github.com/4kwang17/telop-mcp' telop-mcp")
    from faster_whisper import WhisperModel

    lang = None if language in (None, "", "auto") else language
    tries = []
    if device in ("auto", "cuda") and _cuda_ok():
        tries.append(("cuda", "float16"))
    if device in ("auto", "cpu") or not tries:
        tries.append(("cpu", "int8"))
    audio = _decode_16k(audio_path)
    last_err: Exception | None = None
    for dev, ctype in tries:
        lock = _gpu_lock() if dev == "cuda" else contextlib.nullcontext()
        try:
            with lock:
                wm = WhisperModel(model, device=dev, compute_type=ctype, cpu_threads=min(8, os.cpu_count() or 4))
                segs, info = wm.transcribe(audio, language=lang, word_timestamps=True, vad_filter=False,
                                           beam_size=5, initial_prompt=initial_prompt,
                                           condition_on_previous_text=False)
                out_segs = []
                for s in segs:
                    out_segs.append({
                        "start": round(s.start, 3), "end": round(s.end, 3), "text": s.text,
                        "words": [{"word": w.word, "start": round(w.start, 3), "end": round(w.end, 3),
                                   "probability": round(w.probability, 3)} for w in (s.words or [])],
                    })
                del wm
            res = {"language": info.language, "duration": round(info.duration, 3), "device": dev,
                   "model": model, "segments": out_segs}
            if last_err is not None:
                res["fallback_reason"] = f"{type(last_err).__name__}: {last_err}"
            return res
        except Exception as e:  # CUDA kernels missing for this GPU, OOM, ... -> next option
            last_err = e
    raise RuntimeError(f"transcription failed: {last_err}")


def transcribe_to_file(audio_path: str, out_path: str, **kw) -> dict:
    data = transcribe(audio_path, **kw)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data
