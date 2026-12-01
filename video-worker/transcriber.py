"""Speech-to-text transcription using faster-whisper with RTX GPU acceleration."""

from __future__ import annotations

import os
import site
import subprocess
from pathlib import Path
from typing import Any

from config import WHISPER_DEVICE, WHISPER_MODEL

_MODEL_INSTANCE = None
_ACTIVE_DEVICE = None


def _register_cuda_dlls() -> None:
    """Expose pip-installed NVIDIA CUDA/cuDNN libraries on Windows or Linux."""
    if os.name == "nt":
        for sp in site.getsitepackages():
            nvidia_root = Path(sp) / "nvidia"
            if not nvidia_root.exists():
                continue
            for bin_dir in nvidia_root.glob("*/bin"):
                if bin_dir.is_dir():
                    os.add_dll_directory(str(bin_dir))
                    os.environ["PATH"] = f"{bin_dir};{os.environ.get('PATH', '')}"
        return

    import ctypes

    for sp in site.getsitepackages():
        nvidia_root = Path(sp) / "nvidia"
        if not nvidia_root.exists():
            continue
        lib_dirs = [str(p) for p in nvidia_root.glob("*/lib") if p.is_dir()]
        if lib_dirs:
            cur = os.environ.get("LD_LIBRARY_PATH", "")
            os.environ["LD_LIBRARY_PATH"] = ":".join(lib_dirs + ([cur] if cur else []))
            for lib_dir in lib_dirs:
                for so_file in sorted(Path(lib_dir).glob("*.so*")):
                    if "cublas" in so_file.name or "cudnn" in so_file.name:
                        try:
                            ctypes.CDLL(str(so_file), mode=ctypes.RTLD_GLOBAL)
                        except OSError:
                            pass


def get_whisper_model():
    """Load and cache the faster-whisper model (CUDA float16 with CPU int8 fallback)."""
    global _MODEL_INSTANCE, _ACTIVE_DEVICE
    if _MODEL_INSTANCE is not None:
        return _MODEL_INSTANCE, _ACTIVE_DEVICE

    _register_cuda_dlls()
    from faster_whisper import WhisperModel

    candidates = [("cuda", "float16"), ("cpu", "int8")]
    if WHISPER_DEVICE == "cpu":
        candidates = [("cpu", "int8")]
    elif WHISPER_DEVICE == "cuda":
        candidates = [("cuda", "float16")]

    last_err = None
    for device, compute_type in candidates:
        try:
            _MODEL_INSTANCE = WhisperModel(WHISPER_MODEL, device=device, compute_type=compute_type)
            _ACTIVE_DEVICE = f"{device}/{compute_type}"
            return _MODEL_INSTANCE, _ACTIVE_DEVICE
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"Failed to initialize faster-whisper: {last_err}")


def extract_mono_wav(video_path: Path, wav_path: Path) -> None:
    """Extract 16kHz mono PCM audio from video for Whisper."""
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(wav_path),
    ]
    subprocess.run(cmd, capture_output=True, text=True, check=True)


def _load_wav_float32(wav_path: Path):
    """Read 16kHz mono 16-bit PCM WAV into a float32 numpy array without PyAV."""
    import wave

    import numpy as np

    with wave.open(str(wav_path), "rb") as wf:
        frames = wf.readframes(wf.getnframes())
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe_video(video_path: Path, work_dir: Path) -> dict[str, Any]:
    """Extract audio and transcribe Chinese/source speech into timestamped segments."""
    wav_path = work_dir / f"{video_path.stem}_16k.wav"
    extract_mono_wav(video_path, wav_path)
    audio_array = _load_wav_float32(wav_path)

    model, active_device = get_whisper_model()
    raw_segments, info = model.transcribe(
        audio_array,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 350},
        beam_size=5,
    )

    segments: list[dict[str, Any]] = []
    for seg in raw_segments:
        text = seg.text.strip()
        if not text:
            continue
        segments.append(
            {
                "id": len(segments) + 1,
                "start": round(float(seg.start), 2),
                "end": round(float(seg.end), 2),
                "text": text,
            }
        )

    return {
        "language": getattr(info, "language", "zh"),
        "device": active_device,
        "segments": segments,
    }
