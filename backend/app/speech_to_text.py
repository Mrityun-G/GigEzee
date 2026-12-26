"""
Which speech service turns recordings into words: Sarvam once
SARVAM_API_KEY is set, otherwise Gnani if it still has a key.
"""

from app import gnani, sarvam


def uses_sarvam() -> bool:
    return sarvam.is_configured()


def is_configured() -> bool:
    return sarvam.is_configured() or gnani.is_configured()


def transcribe(audio, content_type, **options) -> str:
    service = sarvam if sarvam.is_configured() else gnani

    return service.transcribe(audio, content_type, **options)
