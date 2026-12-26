"""
Which speech service turns recordings into words. The first one with a key
is asked: Azure (free hours each month), then Sarvam, then Gnani. If it
fails, the next one with a key is tried.
"""

from app import azure_speech, gnani, sarvam
from app.gnani import NothingHeard, SpeechUnavailable

SERVICES = (azure_speech, sarvam, gnani)


def _configured() -> list:
    return [service for service in SERVICES if service.is_configured()]


def is_configured() -> bool:
    return bool(_configured())


def is_preferred() -> bool:
    """
    Whether to record even where the browser can listen for itself. Gnani
    alone isn't worth that: it charges for what the browser does free.
    """
    return azure_speech.is_configured() or sarvam.is_configured()


def transcribe(audio, content_type, only_first=False, **options) -> str:
    """
    only_first: the caller has a free way to listen if this fails (the
    browser's own recognition), so don't spend on the next service.
    """
    services = _configured()

    if not services:
        raise SpeechUnavailable("Voice input isn't set up on the server yet.")

    if only_first:
        services = services[:1]

    first_failure = None

    for service in services:
        try:
            return service.transcribe(audio, content_type, **options)
        except NothingHeard:
            raise
        except SpeechUnavailable as error:
            first_failure = first_failure or error

    raise first_failure
