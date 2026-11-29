# ADR-0008: Voice interviews (local STT/TTS, browser VAD, consent-gated recording)

- **Status:** Accepted (M7; implements M0 §7.3–7.5)

## Pipeline
```
Browser: mic → Silero VAD v5 (onnxruntime-web, assets self-hosted under /vad) → speech segment
         → 16 kHz mono PCM16 WAV → POST /voice/transcribe
Server : strict WAV validation → mlx-whisper (large-v3-turbo, Apple GPU) → text (+ optional
         consented clip storage) → returned to the editable answer box
Answer : user reviews/edits, sends → existing mock-interviewer turn (ADR-0006)
Speech : interviewer turns → POST /voice/speak → Kokoro (ONNX, int8, CPU) → 24 kHz WAV → <audio>
Barge-in: VAD onSpeechStart stops playback immediately (client-side)
```

## Decisions
1. **Turn-based voice on top of the existing interviewer**, not a separate real-time agent:
   the interviewer's reasoning is a structured, non-streaming call (10–20 s on a local 8B
   model), so a full-duplex stream wouldn't make it faster. What we optimise is the speech
   edges (≈1 s STT, ≈0.3–1.5 s TTS) and natural turn-taking.
2. **Never cut the candidate off:** generous end-of-phrase wait (1.6 s), transcripts are
   appended to an editable draft, and the candidate explicitly sends the answer.
3. **No ffmpeg anywhere:** the browser produces 16 kHz PCM WAV; the server returns WAV.
4. **Privacy:** audio is transcribed in memory and discarded by default. Storing recordings
   requires voice mode + explicit per-session consent (`recording_consented_at`); clips are
   owner-only, `Cache-Control: private, no-store`, and deleted with the session/account.
   VAD assets are served from our own origin (no third-party CDN).
5. **Provider independence:** `STT`/`TTS` protocols with `build_stt`/`build_tts`; env-selected
   (`STT_PROVIDER/STT_MODEL`, `TTS_PROVIDER/TTS_MODEL_PATH/...`). Fakes are used in tests.
6. **Observability & limits:** each STT/TTS call is an `ai_runs` row (purpose `stt`/`tts`,
   latency) and per-user hourly limits are counted from those rows.
7. **Languages:** English and Hindi (Hindi voices `hf_*`/`hm_*`; Whisper `hi`); auto-detect
   available. Code-mixed Hinglish transcribes with English tech terms kept in Latin script.
8. **Microphone policy:** `Permissions-Policy: microphone=(self)` (was `()` since M1).

## Measured on the dev machine
- Kokoro: 4.7 s of speech synthesised in 1.3–1.7 s (first call includes model load).
- mlx-whisper turbo: ~1 s per short answer once warm (~5 s first call).
- English round trip (TTS→STT) was word-for-word; Hindi correct with English loanwords.

## Licensing (flag)
`kokoro-onnx` is MIT, but depends on `phonemizer` and a bundled `libespeak-ng`, both
**GPL-3.0**, loaded in the API process. GPL obligations trigger on *distribution*; running it
on our own servers (SaaS) does not distribute it. If InterviewReady is ever shipped as
desktop/on-prem software, isolate TTS in a separate service or replace it.

## Limitations
- Not sub-second full-duplex conversation; the interviewer's think time dominates.
- STT/TTS run in the API process (serialised per engine). Move to a dedicated voice worker
  if concurrent users grow.
- Whisper may download/check model files via Hugging Face on first load; set
  `HF_HUB_OFFLINE=1` after models are downloaded for fully offline operation.
