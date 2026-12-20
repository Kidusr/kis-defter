"""Speech recognition. The model is trained by training/kaggle/train_whisper_amharic.py."""
from kis_defter.asr.transcriber import ASRUnavailableError, KisDefterASREngine

__all__ = ["KisDefterASREngine", "ASRUnavailableError"]
