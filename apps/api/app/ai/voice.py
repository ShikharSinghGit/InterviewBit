"""Voice providers (speech-to-text, text-to-speech) behind provider-independent interfaces.

Local by default: mlx-whisper (Apple GPU) for STT, Kokoro (ONNX, CPU) for TTS. Both are
heavy, so models load lazily on first use and calls are serialised with a lock (one inference
at a time per process). Swapping vendors = a new class + an entry in `build_stt/build_tts`.

Audio format contract (no ffmpeg needed anywhere): the browser sends 16 kHz mono 16-bit PCM
WAV; TTS returns 24 kHz mono 16-bit PCM WAV.
"""

from __future__ import annotations

import asyncio
import io
import re
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from app.core.errors import AppError

STT_SAMPLE_RATE = 16_000


class AudioFormatError(AppError):
    status, code, title = 415, "invalid_audio", "Unsupported audio"


class VoiceUnavailableError(AppError):
    status, code, title = 503, "voice_unavailable", "Voice engine unavailable"


# --------------------------------------------------------------------------- audio utils


def decode_wav(data: bytes, *, max_seconds: float, min_seconds: float = 0.3) -> np.ndarray:
    """Strictly validate and decode a 16 kHz mono PCM16 WAV into float32 [-1, 1]."""
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise AudioFormatError("Audio must be a WAV file")
    try:
        with wave.open(io.BytesIO(data)) as w:
            channels, width, rate, frames = (
                w.getnchannels(),
                w.getsampwidth(),
                w.getframerate(),
                w.getnframes(),
            )
            if channels != 1 or width != 2 or rate != STT_SAMPLE_RATE:
                raise AudioFormatError("Audio must be 16 kHz, mono, 16-bit PCM")
            duration = frames / rate
            if duration > max_seconds:
                raise AudioFormatError(f"Audio is too long (max {int(max_seconds)} s)")
            if duration < min_seconds:
                raise AudioFormatError("Audio is too short")
            raw = w.readframes(frames)
    except (wave.Error, EOFError) as exc:
        raise AudioFormatError("Corrupted WAV file") from exc
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0


def encode_wav(samples: np.ndarray, sample_rate: int) -> bytes:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return buf.getvalue()


_CODE_BLOCK = re.compile(r"```.*?```", re.S)
_MD = re.compile(r"[*_`#>|]+")


def speakable(text: str, max_chars: int = 2000) -> str:
    """Make text suitable for TTS: drop code blocks/markdown symbols and links, cap length."""
    text = _CODE_BLOCK.sub(" (see the code on screen) ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "a link", text)
    text = _MD.sub("", text)
    return re.sub(r"\s+", " ", text).strip()[:max_chars]


# --------------------------------------------------------------------------- interfaces


@dataclass(frozen=True)
class Transcript:
    text: str
    language: str | None
    duration_s: float
    latency_ms: int


@dataclass(frozen=True)
class Speech:
    wav: bytes
    duration_s: float
    latency_ms: int


class STT(Protocol):
    name: str
    model: str

    def available(self) -> tuple[bool, str]: ...

    async def transcribe(self, samples: np.ndarray, *, language: str | None) -> Transcript: ...


class TTS(Protocol):
    name: str
    model: str

    def available(self) -> tuple[bool, str]: ...

    def voices(self) -> list[str]: ...

    async def speak(self, text: str, *, voice: str, speed: float, lang: str) -> Speech: ...


# --------------------------------------------------------------------------- local providers


class MlxWhisperSTT:
    name = "mlx_whisper"

    def __init__(self, model: str) -> None:
        self.model = model
        self._lock = asyncio.Lock()

    def available(self) -> tuple[bool, str]:
        try:
            from huggingface_hub import try_to_load_from_cache

            cached = try_to_load_from_cache(self.model, "config.json")
            return (
                isinstance(cached, str),
                "ready" if isinstance(cached, str) else f"model {self.model} not downloaded",
            )
        except Exception as exc:  # pragma: no cover - environment specific
            return False, str(exc)

    async def transcribe(self, samples: np.ndarray, *, language: str | None) -> Transcript:
        def run() -> dict[str, Any]:
            import mlx_whisper

            result: dict[str, Any] = mlx_whisper.transcribe(
                samples,
                path_or_hf_repo=self.model,
                language=language,
                condition_on_previous_text=False,
                temperature=0.0,
                hallucination_silence_threshold=2.0,
            )
            return result

        started = time.perf_counter()
        async with self._lock:
            try:
                result = await asyncio.to_thread(run)
            except Exception as exc:
                raise VoiceUnavailableError(f"Speech recognition failed: {exc}") from exc
        return Transcript(
            text=str(result.get("text", "")).strip(),
            language=result.get("language"),
            duration_s=round(len(samples) / STT_SAMPLE_RATE, 2),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )


class KokoroTTS:
    name = "kokoro"

    def __init__(self, model_path: Path, voices_path: Path) -> None:
        self.model = model_path.name
        self.model_path, self.voices_path = model_path, voices_path
        self._engine: Any = None
        self._lock = asyncio.Lock()

    def available(self) -> tuple[bool, str]:
        ok = self.model_path.is_file() and self.voices_path.is_file()
        return ok, "ready" if ok else f"model files missing in {self.model_path.parent}"

    def _load(self) -> Any:
        if self._engine is None:
            from kokoro_onnx import Kokoro

            self._engine = Kokoro(str(self.model_path), str(self.voices_path))
        return self._engine

    def voices(self) -> list[str]:
        ok, _ = self.available()
        return sorted(self._load().get_voices()) if ok else []

    async def speak(self, text: str, *, voice: str, speed: float, lang: str) -> Speech:
        ok, detail = self.available()
        if not ok:
            raise VoiceUnavailableError(detail)
        started = time.perf_counter()

        def run() -> tuple[np.ndarray, int]:
            samples, rate = self._load().create(text, voice=voice, speed=speed, lang=lang)
            return samples, int(rate)

        async with self._lock:
            try:
                samples, rate = await asyncio.to_thread(run)
            except Exception as exc:
                raise VoiceUnavailableError(f"Speech synthesis failed: {exc}") from exc
        return Speech(
            wav=encode_wav(samples, rate),
            duration_s=round(len(samples) / rate, 2),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )


# --------------------------------------------------------------------------- test doubles


class FakeSTT:
    name, model = "fake_stt", "fake"

    def __init__(self, text: str = "This is my spoken answer.") -> None:
        self.text = text
        self.calls: list[tuple[int, str | None]] = []

    def available(self) -> tuple[bool, str]:
        return True, "fake"

    async def transcribe(self, samples: np.ndarray, *, language: str | None) -> Transcript:
        self.calls.append((len(samples), language))
        return Transcript(self.text, language or "en", round(len(samples) / STT_SAMPLE_RATE, 2), 1)


class FakeTTS:
    name, model = "fake_tts", "fake"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    def available(self) -> tuple[bool, str]:
        return True, "fake"

    def voices(self) -> list[str]:
        return ["af_heart", "hf_alpha"]

    async def speak(self, text: str, *, voice: str, speed: float, lang: str) -> Speech:
        self.calls.append((text, voice, lang))
        return Speech(
            wav=encode_wav(np.zeros(2400, dtype=np.float32), 24_000), duration_s=0.1, latency_ms=1
        )


def build_stt(kind: str, model: str) -> STT:
    if kind == "mlx_whisper":
        return MlxWhisperSTT(model)
    raise ValueError(f"Unknown STT provider '{kind}' (known: mlx_whisper)")


def build_tts(kind: str, model_path: Path, voices_path: Path) -> TTS:
    if kind == "kokoro":
        return KokoroTTS(model_path, voices_path)
    raise ValueError(f"Unknown TTS provider '{kind}' (known: kokoro)")
