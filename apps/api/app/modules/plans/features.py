"""Quota-metered features. Keys are used in config/plans.yaml and the usage ledger."""

from __future__ import annotations

FEATURES: dict[str, str] = {
    "mentor_messages": "mentor messages",
    "mentor_images": "image uploads",
    "kit_generations": "kit generations",
    "kit_proposals": "AI change requests",
    "resume_uploads": "resume uploads",
    "practice_answers": "practice answers",
    "mock_interviews": "mock interviews",
    "voice_transcriptions": "voice transcriptions",
    "voice_playbacks": "voice playbacks",
    "illustrations": "illustrations",
}

# Which ai_runs purposes belong to which feature (for per-provider usage/cost reporting).
FEATURE_PURPOSES: dict[str, tuple[str, ...]] = {
    "mentor_messages": ("mentor_chat",),
    "mentor_images": ("vision",),
    "kit_generations": ("kit_generation",),
    "kit_proposals": ("kit_modification",),
    "resume_uploads": ("resume_extraction",),
    "practice_answers": ("answer_evaluation",),
    "mock_interviews": ("interviewer",),
    "voice_transcriptions": ("stt",),
    "voice_playbacks": ("tts",),
}
