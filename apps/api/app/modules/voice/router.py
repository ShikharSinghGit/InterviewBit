"""Voice API: speech-to-text, text-to-speech, engine status, consented recordings, transcripts.

Privacy: uploaded audio is transcribed in memory and discarded, unless the user enabled
recording (with explicit consent) for that interview session; then the clip is stored privately
and is deletable with the session/account. STT/TTS usage is recorded in ai_runs (latency
observability + rate limits) without any audio or text content.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, Request, Response, UploadFile
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.models import AIRun
from app.ai.voice import AudioFormatError, decode_wav, speakable
from app.core import ratelimit
from app.core.deps import DbDep, SettingsDep, StorageDep
from app.core.errors import ConflictError, NotFoundError
from app.modules.auth.dependencies import CurrentUser
from app.modules.interviews import service as interviews
from app.modules.interviews.models import SessionTurn, VoiceClip
from app.runtime import Resources

router = APIRouter(tags=["voice"])


def _res(request: Request) -> Resources:
    res: Resources = request.app.state.resources
    return res


async def _record(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    purpose: str,
    provider: str,
    model: str,
    latency_ms: int,
    ok: bool,
) -> None:
    db.add(
        AIRun(
            user_id=user_id,
            purpose=purpose,
            provider=provider,
            model=model,
            locality="local",
            status="success" if ok else "error",
            latency_ms=latency_ms,
            est_cost_usd=Decimal(0),
        )
    )
    await db.commit()


class VoiceStatusOut(BaseModel):
    stt_provider: str
    stt_model: str
    stt_ready: bool
    stt_detail: str
    tts_provider: str
    tts_model: str
    tts_ready: bool
    tts_detail: str
    voices: list[str]
    default_voice: str
    max_seconds: int


@router.get("/voice/status", response_model=VoiceStatusOut)
async def voice_status(_: CurrentUser, request: Request, settings: SettingsDep) -> VoiceStatusOut:
    stt, tts = _res(request).voice_stt(), _res(request).voice_tts()
    stt_ok, stt_detail = stt.available()
    tts_ok, tts_detail = tts.available()
    return VoiceStatusOut(
        stt_provider=stt.name,
        stt_model=stt.model,
        stt_ready=stt_ok,
        stt_detail=stt_detail,
        tts_provider=tts.name,
        tts_model=tts.model,
        tts_ready=tts_ok,
        tts_detail=tts_detail,
        voices=tts.voices() if tts_ok else [],
        default_voice=settings.tts_default_voice,
        max_seconds=settings.voice_max_seconds,
    )


class TranscriptOut(BaseModel):
    text: str
    language: str | None
    duration_s: float
    latency_ms: int
    clip_id: uuid.UUID | None = None


@router.post("/voice/transcribe", response_model=TranscriptOut)
async def transcribe(
    user: CurrentUser,
    request: Request,
    db: DbDep,
    settings: SettingsDep,
    storage: StorageDep,
    audio: UploadFile = File(..., description="16 kHz mono PCM16 WAV"),
    language: Literal["auto", "en", "hi"] = Form("en"),
    session_id: uuid.UUID | None = Form(None),
) -> TranscriptOut:
    await ratelimit.enforce(
        db,
        AIRun,
        user_id=user.id,
        limit=settings.transcriptions_per_hour,
        window=timedelta(hours=1),
        what="voice transcriptions",
        where=(AIRun.purpose == "stt",),
    )
    session = None
    if session_id is not None:
        session = await interviews.get_for_user(db, session_id, user.id)
        if session.status != "active":
            raise ConflictError(f"This interview is {session.status}")
    data = await audio.read(settings.voice_max_seconds * 16_000 * 2 + 1024)
    samples = decode_wav(data, max_seconds=settings.voice_max_seconds)
    stt = _res(request).voice_stt()
    try:
        result = await stt.transcribe(samples, language=None if language == "auto" else language)
    except Exception:
        await _record(
            db,
            user_id=user.id,
            purpose="stt",
            provider=stt.name,
            model=stt.model,
            latency_ms=0,
            ok=False,
        )
        raise
    await _record(
        db,
        user_id=user.id,
        purpose="stt",
        provider=stt.name,
        model=stt.model,
        latency_ms=result.latency_ms,
        ok=True,
    )
    clip_id = None
    if session is not None and session.record_audio and result.text:
        key = f"voice/{user.id}/{session.id}/{uuid.uuid4().hex}.wav"
        await storage.put(key, data)
        clip = VoiceClip(
            user_id=user.id,
            session_id=session.id,
            storage_key=key,
            duration_s=Decimal(str(result.duration_s)),
            transcript=result.text,
        )
        db.add(clip)
        await db.commit()
        clip_id = clip.id
    return TranscriptOut(
        text=result.text,
        language=result.language,
        duration_s=result.duration_s,
        latency_ms=result.latency_ms,
        clip_id=clip_id,
    )


class SpeakIn(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    voice: Annotated[str, StringConstraints(pattern=r"^[a-z]{2}_[a-z]+$")] | None = None
    speed: float = Field(default=1.0, ge=0.6, le=1.6)
    lang: Literal["en-us", "en-gb", "hi"] = "en-us"


@router.post("/voice/speak")
async def speak(
    body: SpeakIn, user: CurrentUser, request: Request, db: DbDep, settings: SettingsDep
) -> Response:
    """Returns audio/wav for the given text (markdown/code stripped first)."""
    await ratelimit.enforce(
        db,
        AIRun,
        user_id=user.id,
        limit=settings.tts_requests_per_hour,
        window=timedelta(hours=1),
        what="voice playbacks",
        where=(AIRun.purpose == "tts",),
    )
    tts = _res(request).voice_tts()
    text = speakable(body.text)
    if not text:
        raise AudioFormatError("Nothing to read aloud")
    voice = body.voice or ("hf_alpha" if body.lang == "hi" else settings.tts_default_voice)
    speech = await tts.speak(text, voice=voice, speed=body.speed, lang=body.lang)
    await _record(
        db,
        user_id=user.id,
        purpose="tts",
        provider=tts.name,
        model=tts.model,
        latency_ms=speech.latency_ms,
        ok=True,
    )
    return Response(
        content=speech.wav,
        media_type="audio/wav",
        headers={"Cache-Control": "private, no-store", "X-Audio-Duration": str(speech.duration_s)},
    )


@router.get("/interviews/{session_id}/clips/{clip_id}")
async def get_clip(
    session_id: uuid.UUID, clip_id: uuid.UUID, user: CurrentUser, db: DbDep, storage: StorageDep
) -> Response:
    clip = await db.scalar(
        select(VoiceClip).where(
            VoiceClip.id == clip_id,
            VoiceClip.session_id == session_id,
            VoiceClip.user_id == user.id,
        )
    )
    if clip is None:
        raise NotFoundError("Recording not found")
    return Response(
        content=await storage.get(clip.storage_key),
        media_type="audio/wav",
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/interviews/{session_id}/transcript.md")
async def transcript(session_id: uuid.UUID, user: CurrentUser, db: DbDep) -> Response:
    s = await interviews.get_for_user(db, session_id, user.id)
    turns = list(
        (
            await db.scalars(
                select(SessionTurn).where(SessionTurn.session_id == s.id).order_by(SessionTurn.seq)
            )
        ).all()
    )
    return Response(
        content=interviews.transcript_markdown(s, turns),
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="interview-{s.created_at:%Y%m%d}.md"',
            "Cache-Control": "private, no-store",
        },
    )
