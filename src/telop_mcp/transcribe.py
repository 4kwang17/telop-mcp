"""Optional local transcription with faster-whisper (install the ``transcribe`` extra).

GPU work can be serialised with other jobs on the machine: set ``TELOP_GPU_LOCK=/path/to/gpu.lock`` and the
CUDA run holds an exclusive ``flock`` on that file. Without CUDA (or if it fails) the run falls back to CPU int8.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows: _gpu_lock uses msvcrt instead
    fcntl = None

DEFAULT_MODEL = "medium"  # resolves to Systran/faster-whisper-medium (CTranslate2), works for ko and ja


@contextlib.contextmanager
def _gpu_lock():
    """Hold an exclusive lock on $TELOP_GPU_LOCK (if set): flock on POSIX, msvcrt.locking on Windows, and no
    lock at all where neither module exists."""
    path = os.environ.get("TELOP_GPU_LOCK")
    if not path:
        yield
        return
    with open(path, "a+") as fh:
        if fcntl is not None:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)
            return
        try:
            import msvcrt
        except ImportError:
            yield
            return
        fh.seek(0)
        while True:
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)  # gives up after about 10 s: keep waiting
                break
            except OSError:
                continue
        try:
            yield
        finally:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)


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


def device_note() -> str:
    """The device a transcription will really use, for the doctor. ctranslate2 counts the GPU even when cuBLAS 12
    is missing (the [transcribe] extra alone does not install it); then every CUDA run fails and falls back to CPU."""
    if not _cuda_ok():
        return "CPU"
    if sys.platform.startswith("linux"):
        import ctypes

        try:
            ctypes.CDLL("libcublas.so.12")  # what ctranslate2 dlopen()s; _cuda_ok preloaded the [cuda] wheel's copy
        except OSError:
            return ("CPU (an NVIDIA GPU is present but cuBLAS 12 is not installed; for GPU transcription use the "
                    "[cuda] extra instead of [transcribe])")
    return "CUDA"


def _load_model(model: str, **kw):
    """faster-whisper asks huggingface.co for the model's latest revision on every load, even when the model is
    cached. Load from the local cache first; go online only when the model is not cached (or the cached copy does
    not load), which is the old behaviour."""
    from faster_whisper import WhisperModel

    try:
        return WhisperModel(model, local_files_only=True, **kw)
    except Exception:
        return WhisperModel(model, **kw)


def _decode_16k(audio_path: str):
    """Decode with the ffmpeg CLI (faster-whisper's PyAV path breaks with some PyAV releases)."""
    import numpy as np

    from . import toolchain

    raw = toolchain.decode_f32(audio_path, 16000)
    return np.frombuffer(raw, np.float32).copy()


def transcribe(audio_path: str, language: str | None = None, model: str = DEFAULT_MODEL,
               device: str = "auto", initial_prompt: str | None = None) -> dict:
    """Return a faster-whisper style dict: {language, duration, device, model, segments:[{start,end,text,words:[...]}]}."""
    if not available():
        raise RuntimeError("faster-whisper is not installed. Install the extra: "
                           "uvx --from 'telop-mcp[transcribe] @ git+https://github.com/4kwang17/telop-mcp' telop-mcp")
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
                wm = _load_model(model, device=dev, compute_type=ctype, cpu_threads=min(8, os.cpu_count() or 4))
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
