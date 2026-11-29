"""Voice: audio validation, transcription, TTS, consented recordings, transcripts, isolation."""

from __future__ import annotations

import io
import wave
from typing import Any

import numpy as np
import pytest

from app.ai.voice import AudioFormatError, FakeSTT, FakeTTS, decode_wav, encode_wav, speakable
from app.runtime import Resources
from tests.conftest import ClientFactory, LoggedIn, register
from tests.m5_fixtures import M5Script
from tests.test_interviews import start


def wav(seconds: float = 1.0, rate: int = 16_000, channels: int = 1, width: int = 2) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(b"\x00" * int(seconds * rate) * channels * width)
    return buf.getvalue()


# --------------------------------------------------------------------------- pure


def test_decode_wav_strict() -> None:
    samples = decode_wav(wav(1.0), max_seconds=10)
    assert samples.dtype == np.float32 and len(samples) == 16_000
    for bad, msg in [
        (b"not audio at all" * 4, "WAV"),
        (wav(rate=44_100), "16 kHz"),
        (wav(channels=2), "mono"),
        (wav(seconds=20), "too long"),
        (wav(seconds=0.1), "too short"),
    ]:
        with pytest.raises(AudioFormatError, match=msg):
            decode_wav(bad, max_seconds=10)


def test_encode_roundtrip() -> None:
    data = encode_wav(np.array([0.0, 0.5, -0.5, 1.5], dtype=np.float32), 16_000)
    back = decode_wav(data + b"", max_seconds=1, min_seconds=0)
    assert back[1] == pytest.approx(0.5, abs=1e-3) and back[3] == pytest.approx(1.0, abs=1e-3)


def test_speakable_strips_code_markdown_links() -> None:
    text = "## Hooks\n**useEffect** runs after render. ```js\nuseEffect(() => {})\n``` See [docs](https://react.dev)."
    out = speakable(text)
    assert "```" not in out and "**" not in out and "#" not in out and "https" not in out
    assert "(see the code on screen)" in out and "See docs." in out


# --------------------------------------------------------------------------- API


async def transcribe(user: LoggedIn, data: bytes, **form: str) -> Any:
    return await user.client.post(
        "/api/v1/voice/transcribe",
        headers=user.csrf,
        files={"audio": ("answer.wav", data, "audio/wav")},
        data=form,
    )


async def test_status_reports_engines(client_factory: ClientFactory) -> None:
    alice = await register(client_factory())
    s = (await alice.client.get("/api/v1/voice/status")).json()
    assert s["stt_ready"] and s["tts_ready"] and "hf_alpha" in s["voices"]
    assert s["max_seconds"] == 150


async def test_transcribe_discards_audio_by_default(
    client_factory: ClientFactory, resources: Resources
) -> None:
    alice = await register(client_factory())
    resp = await transcribe(alice, wav(2.0), language="hi")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["text"] == "This is my spoken answer." and body["clip_id"] is None
    assert body["duration_s"] == 2.0
    stt = resources.stt
    assert isinstance(stt, FakeSTT) and stt.calls[-1] == (32_000, "hi")
    root = resources.storage.root  # type: ignore[attr-defined]
    assert not any(root.rglob("*.wav")) if root.exists() else True
    assert (await transcribe(alice, b"garbage" * 10)).status_code == 415
    assert (
        await alice.client.post(
            "/api/v1/voice/transcribe", files={"audio": ("a.wav", wav(), "audio/wav")}
        )
    ).status_code == 403  # CSRF required


async def test_speak_returns_wav_and_strips_markdown(
    client_factory: ClientFactory, resources: Resources
) -> None:
    alice = await register(client_factory())
    resp = await alice.client.post(
        "/api/v1/voice/speak",
        headers=alice.csrf,
        json={"text": "**Bold** answer with `code`.", "lang": "hi"},
    )
    assert resp.status_code == 200 and resp.headers["content-type"] == "audio/wav"
    assert resp.content[:4] == b"RIFF"
    tts = resources.tts
    assert isinstance(tts, FakeTTS)
    text, voice, lang = tts.calls[-1]
    assert text == "Bold answer with code." and voice == "hf_alpha" and lang == "hi"
    bad = await alice.client.post(
        "/api/v1/voice/speak", headers=alice.csrf, json={"text": "x", "voice": "../../etc"}
    )
    assert bad.status_code == 422


@pytest.fixture
def script(fake_llm: Any) -> M5Script:
    s = M5Script()
    fake_llm._script = s
    return s


async def test_recording_requires_consent(client_factory: ClientFactory, script: M5Script) -> None:
    alice = await register(client_factory())
    no_consent = await alice.client.post(
        "/api/v1/interviews",
        headers=alice.csrf,
        json={"voice_mode": True, "record_audio": True, "recording_consent": False},
    )
    assert no_consent.status_code == 422


async def test_consented_recording_is_stored_private_and_purged(
    client_factory: ClientFactory, script: M5Script, resources: Resources
) -> None:
    alice = await register(client_factory())
    bob = await register(client_factory(), email="bob@example.com", name="Bob")
    s = await start(alice, questions=1, voice_mode=True, record_audio=True, recording_consent=True)
    assert s["voice_mode"] and s["record_audio"]
    body = (await transcribe(alice, wav(1.5), session_id=s["id"])).json()
    assert body["clip_id"]
    session = (await alice.client.get(f"/api/v1/interviews/{s['id']}")).json()
    assert [c["transcript"] for c in session["clips"]] == ["This is my spoken answer."]
    clip_url = f"/api/v1/interviews/{s['id']}/clips/{body['clip_id']}"
    assert (await alice.client.get(clip_url)).content[:4] == b"RIFF"
    assert (await bob.client.get(clip_url)).status_code == 404
    assert (await transcribe(bob, wav(), session_id=s["id"])).status_code == 404

    root = resources.storage.root  # type: ignore[attr-defined]
    assert len(list(root.rglob("*.wav"))) == 1
    await alice.client.request(
        "DELETE", "/api/v1/me", json={"password": alice.password}, headers=alice.csrf
    )
    assert list(root.rglob("*.wav")) == []


async def test_transcript_download(client_factory: ClientFactory, script: M5Script) -> None:
    alice = await register(client_factory())
    s = await start(alice, questions=1)
    md = await alice.client.get(f"/api/v1/interviews/{s['id']}/transcript.md")
    assert md.status_code == 200 and "**Interviewer:**" in md.text
    assert "attachment" in md.headers["content-disposition"]


async def test_voice_rate_limit(client_factory: ClientFactory, resources: Resources) -> None:
    resources.settings.transcriptions_per_hour = 1
    try:
        alice = await register(client_factory())
        assert (await transcribe(alice, wav())).status_code == 200
        assert (await transcribe(alice, wav())).status_code == 429
    finally:
        resources.settings.transcriptions_per_hour = 120
