"""
Decoding of Telegram voice notes (Ogg/Opus) and other audio files to 16 kHz mono WAV for the speech model.

Decoders are tried in order: ffmpeg, PyAV (installed with faster-whisper, so this works without ffmpeg
on the PATH), macOS afconvert, then soundfile.
"""
import os
import shutil
import subprocess
from typing import Callable, List, Optional

SAMPLE_RATE = 16000


class AudioConversionError(RuntimeError):
    """Raised when no decoder could read the audio file."""


def _written(path: str) -> bool:
    # A WAV header alone is 44 bytes; anything this small means the decoder produced no audio.
    return os.path.exists(path) and os.path.getsize(path) > 100


class AudioConverter:
    def __init__(self, ffmpeg_bin: Optional[str] = None):
        self.ffmpeg_bin = ffmpeg_bin or shutil.which("ffmpeg")
        self.afconvert_bin = shutil.which("afconvert")

    def convert_oga_to_wav(self, input_path: str, output_path: Optional[str] = None) -> str:
        """Write a 16 kHz mono 16-bit WAV next to the input (or at output_path) and return its path."""
        output_path = output_path or f"{os.path.splitext(input_path)[0]}_16k.wav"
        if os.path.abspath(input_path) == os.path.abspath(output_path):
            return output_path

        decoders: List[Callable[[str, str], None]] = [
            *([self._ffmpeg] if self.ffmpeg_bin else []),
            self._pyav,
            *([self._afconvert] if self.afconvert_bin else []),
            self._soundfile,
        ]

        for decode in decoders:
            try:
                decode(input_path, output_path)
            except Exception:
                continue
            if _written(output_path):
                return output_path
        raise AudioConversionError(f"Could not decode {input_path}. Installing ffmpeg usually fixes this.")

    def _ffmpeg(self, src: str, dst: str) -> None:
        subprocess.run(
            [self.ffmpeg_bin, "-y", "-i", src, "-ar", str(SAMPLE_RATE), "-ac", "1", "-c:a", "pcm_s16le", dst],
            capture_output=True, check=True,
        )

    def _afconvert(self, src: str, dst: str) -> None:
        subprocess.run(
            [self.afconvert_bin, "-f", "WAVE", "-c", "1", "-d", f"LEI16@{SAMPLE_RATE}", src, dst],
            capture_output=True, check=True,
        )

    @staticmethod
    def _pyav(src: str, dst: str) -> None:
        import soundfile as sf
        from faster_whisper.audio import decode_audio

        sf.write(dst, decode_audio(src, sampling_rate=SAMPLE_RATE), SAMPLE_RATE, subtype="PCM_16")

    @staticmethod
    def _soundfile(src: str, dst: str) -> None:
        import numpy as np
        import soundfile as sf

        data, rate = sf.read(src)
        if data.ndim > 1:
            data = data.mean(axis=1)
        if rate != SAMPLE_RATE:
            n = int(len(data) * SAMPLE_RATE / rate)
            data = np.interp(np.linspace(0, len(data), n), np.arange(len(data)), data)
        sf.write(dst, data.astype(np.float32), SAMPLE_RATE, subtype="PCM_16")
