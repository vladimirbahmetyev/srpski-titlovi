"""Движки распознавания. Выбираем лучший для этого компьютера:

- Mac на Apple Silicon  -> mlx-whisper (GPU чипа M)
- NVIDIA (CUDA)         -> faster-whisper large-v3 (float16, или int8 при < 8 ГБ видеопамяти)
- остальное             -> faster-whisper на CPU с более лёгкой моделью

Переопределить: WHISPER_ENGINE=mlx|cuda|cpu, WHISPER_MODEL=<имя модели>.
"""

import os
import platform
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace


def _add_cuda_dll_dirs():
    """cuBLAS / cuDNN из pip-пакетов nvidia-* делаем видимыми для ctranslate2 на Windows."""
    if sys.platform != "win32":
        return
    try:
        import nvidia  # namespace package, есть только если установлен вариант с CUDA
    except ImportError:
        return
    for base in nvidia.__path__:
        for sub in Path(base).iterdir():
            bin_dir = sub / "bin"
            if bin_dir.is_dir():
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ["PATH"]


def _nvidia_vram_mb():
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
        return max(int(x) for x in out.split())
    except Exception:
        return None


def detect():
    """-> (engine, model, compute_type, описание для людей)."""
    forced = os.environ.get("WHISPER_ENGINE")
    model = os.environ.get("WHISPER_MODEL")
    is_apple = sys.platform == "darwin" and platform.machine() == "arm64"

    if forced == "mlx" or (not forced and is_apple):
        return "mlx", model or "mlx-community/whisper-large-v3-mlx", None, "Apple Silicon (MLX)"

    _add_cuda_dll_dirs()
    if forced != "cpu":
        try:
            import ctranslate2
            has_cuda = ctranslate2.get_cuda_device_count() > 0
        except Exception:
            has_cuda = False
        if has_cuda or forced == "cuda":
            vram = _nvidia_vram_mb()
            compute = "float16" if (vram or 0) >= 8000 else "int8_float16"
            gb = f", {vram / 1024:.0f} ГБ" if vram else ""
            return "cuda", model or "large-v3", compute, f"NVIDIA GPU{gb}"

    # процессор: large-v3 был бы в разы медленнее видео; turbo — разумный компромисс
    return "cpu", model or "large-v3-turbo", "int8", "процессор (медленно)"


class FasterWhisperEngine:
    def __init__(self, model, device, compute_type):
        from faster_whisper import WhisperModel
        threads = max(1, (os.cpu_count() or 4) - 1) if device == "cpu" else 0
        self.model = WhisperModel(model, device=device, compute_type=compute_type,
                                  cpu_threads=threads)
        self.device = device

    def transcribe(self, audio, language):
        segments, _ = self.model.transcribe(
            audio,
            language=language,
            beam_size=5 if self.device == "cuda" else 2,
            vad_filter=True,
            condition_on_previous_text=False,
            word_timestamps=True,
        )
        return segments  # генератор: сегменты приходят по мере распознавания


class MlxEngine:
    def __init__(self, model):
        import mlx_whisper
        import numpy as np
        self.mlx_whisper = mlx_whisper
        self.repo = model
        # прогрев: скачивает модель при первом запуске и держит её в памяти
        mlx_whisper.transcribe(np.zeros(16000, dtype=np.float32), path_or_hf_repo=model,
                               language="sr", verbose=None)

    def transcribe(self, audio, language):
        res = self.mlx_whisper.transcribe(
            audio,
            path_or_hf_repo=self.repo,
            language=language,
            word_timestamps=True,
            condition_on_previous_text=False,
            verbose=None,
        )
        for s in res.get("segments", []):
            words = [SimpleNamespace(word=w["word"], start=w["start"], end=w["end"])
                     for w in s.get("words", [])]
            yield SimpleNamespace(start=s["start"], end=s["end"], text=s["text"], words=words,
                                  no_speech_prob=s.get("no_speech_prob", 0.0),
                                  avg_logprob=s.get("avg_logprob", 0.0))


def create(engine, model, compute_type):
    if engine == "mlx":
        return MlxEngine(model)
    if engine == "cuda":
        try:
            return FasterWhisperEngine(model, "cuda", compute_type)
        except Exception as e:
            print(f"[model] CUDA не запустилась ({e}), перехожу на процессор", flush=True)
            return FasterWhisperEngine("large-v3-turbo", "cpu", "int8")
    return FasterWhisperEngine(model, "cpu", compute_type)
