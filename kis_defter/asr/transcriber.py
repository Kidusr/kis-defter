"""
Amharic speech recognition with a fine-tuned Whisper-small model, run by faster-whisper on the CPU.

The model is trained by training/kaggle/train_whisper_amharic.py and loaded in CTranslate2 INT8 format.
If it cannot be loaded, transcription raises ASRUnavailableError instead of returning a guess.
"""
import os
import time
from typing import Any, Dict, Optional, Tuple, Union

import numpy as np

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_MODEL_DIR = os.path.join(PROJECT_ROOT, "results", "whisper_small_amharic_ct2")


class ASRUnavailableError(RuntimeError):
    """Raised when transcription is requested but no speech model is loaded."""


class KisDefterASREngine:
    def __init__(
        self,
        model_path: Optional[str] = None,
        cpu_threads: Optional[int] = None,
        num_workers: Optional[int] = None,
    ):
        """
        model_path defaults to $WHISPER_MODEL_PATH, then results/whisper_small_amharic_ct2.

        num_workers model instances transcribe that many voice notes in parallel, each using cpu_threads
        threads. On an 8-core CPU, 4 workers with 2 threads each gave the highest throughput.
        """
        cpu_threads = cpu_threads or int(os.getenv("ASR_CPU_THREADS", "2"))
        num_workers = num_workers or int(os.getenv("ASR_WORKERS", "4"))
        candidates = [model_path, os.getenv("WHISPER_MODEL_PATH"), DEFAULT_MODEL_DIR]
        self.model_path = next(
            (os.path.abspath(c) for c in candidates if c and os.path.isfile(os.path.join(c, "model.bin"))), None
        )
        self.model = None
        self.load_error: Optional[str] = None

        if self.model_path is None:
            self.load_error = "No speech model found. Run scripts/download_model.py or set WHISPER_MODEL_PATH."
            return
        try:
            from faster_whisper import WhisperModel

            self.model = WhisperModel(self.model_path, device="cpu", compute_type="int8",
                                      cpu_threads=cpu_threads, num_workers=num_workers)
        except Exception as exc:  # missing package or unreadable model files
            self.load_error = f"Could not load the speech model from {self.model_path}: {exc}"

    @property
    def available(self) -> bool:
        return self.model is not None

    def transcribe(self, audio: Union[str, np.ndarray]) -> Tuple[str, Dict[str, Any]]:
        """
        Transcribe a 16 kHz WAV file or float32 array.

        Returns the transcript (empty if no speech was found) and timing metadata.
        """
        if self.model is None:
            raise ASRUnavailableError(self.load_error or "Speech model not loaded.")

        start = time.perf_counter()
        segments, info = self.model.transcribe(
            audio,
            language="am",
            task="transcribe",
            beam_size=5,
            without_timestamps=True,  # the model was fine-tuned without timestamp tokens
            condition_on_previous_text=False,
            vad_filter=True,
        )
        segments = list(segments)
        transcript = " ".join(s.text.strip() for s in segments).strip()

        return transcript, {
            "latency_ms": round((time.perf_counter() - start) * 1000, 1),
            "audio_duration_seconds": round(info.duration, 2),
            "avg_logprob": round(float(np.mean([s.avg_logprob for s in segments])), 3) if segments else None,
            "model_path": self.model_path,
            "engine": "faster-whisper-int8",
        }
