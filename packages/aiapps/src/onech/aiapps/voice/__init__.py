"""ASEAN voice transcription and WER evaluation (`M19-VOICE`)."""

from onech.aiapps.voice.transcribe import (
    SUPPORTED_VOICE_LANGUAGES,
    AudioTranscriber,
    VoiceTranscriptResult,
    transcribe,
    word_error_rate,
)

__all__ = [
    "SUPPORTED_VOICE_LANGUAGES",
    "AudioTranscriber",
    "VoiceTranscriptResult",
    "transcribe",
    "word_error_rate",
]
