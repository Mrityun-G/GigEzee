"""
Speech to text through Sarvam (api.sarvam.ai).

Once SARVAM_API_KEY is set, this is what turns speech into words in the
app: the phone or browser records a clip, it comes here, and the
transcript goes back. Until then app/speech_to_text.py uses Gnani.

The key never leaves the server. A VITE_ variable would be compiled into
the JS bundle and the APK for anyone to read.

Reference: https://docs.sarvam.ai/api-reference/speech-to-text/transcribe
(read 2026-12-26).
"""

import json
import logging
from typing import Optional

import requests

from app.config import SARVAM_API_KEY
from app.gnani import LANGUAGE_CODES, MAX_BYTES, NothingHeard, SpeechUnavailable

logger = logging.getLogger("gigezee.sarvam")

STT_URL = "https://api.sarvam.ai/speech-to-text"

MODEL = "saaras:v4"

# Sarvam's own limits on the words it is asked to listen for
MAX_KEYTERMS = 50
MAX_KEYTERM_LENGTH = 64

# It answers in a second or so; past this, typing is quicker
TIMEOUT_SECONDS = 20


def is_configured() -> bool:
    return bool(SARVAM_API_KEY)


def clean_keyterms(words) -> list:
    """The first MAX_KEYTERMS different words or phrases it will accept."""
    cleaned = {}

    for word in words or []:
        term = " ".join(str(word).split())

        if term and len(term) <= MAX_KEYTERM_LENGTH:
            cleaned.setdefault(term.lower(), term)

        if len(cleaned) >= MAX_KEYTERMS:
            break

    return list(cleaned.values())


def transcribe(
    audio: bytes,
    content_type: Optional[str],
    language: str = "en",
    bias: Optional[list] = None,
    filename: str = "speech.webm"
) -> str:
    """The words in `audio`, or a SpeechUnavailable with why not."""
    if not is_configured():
        raise SpeechUnavailable("Voice input isn't set up on the server yet.")

    if not audio:
        raise NothingHeard("No audio was recorded. Please try again.")

    if len(audio) > MAX_BYTES:
        raise SpeechUnavailable(
            "That recording is too long. Please keep it under 30 seconds."
        )

    fields = {
        "model": MODEL,
        # What was said, in the language and script it was said in, which
        # is what voiceIntent.js matches on
        "mode": "transcribe",
        "language_code": LANGUAGE_CODES.get(language, LANGUAGE_CODES["en"]),
    }

    keyterms = clean_keyterms(bias)

    if keyterms:
        fields["keyterms"] = json.dumps(keyterms, ensure_ascii=False)

    # "audio/webm;codecs=opus" -> "audio/webm"
    media_type = (content_type or "audio/webm").split(";")[0].strip()

    try:
        response = requests.post(
            STT_URL,
            headers={"api-subscription-key": SARVAM_API_KEY},
            data=fields,
            files={"file": (filename, audio, media_type)},
            timeout=TIMEOUT_SECONDS
        )
    except requests.Timeout:
        raise SpeechUnavailable(
            "Voice input is taking too long. Please type instead."
        )
    except requests.RequestException:
        raise SpeechUnavailable(
            "Couldn't reach the voice service. Please type instead."
        )

    try:
        body = response.json()
    except ValueError:
        body = None

    if not isinstance(body, dict):
        body = {}

    if response.status_code == 200:
        transcript = str(body.get("transcript") or "").strip()

        if not transcript:
            raise NothingHeard(
                "Nothing was heard. Please speak a little louder and retry."
            )

        return transcript

    # The reason is logged, never shown: a key or credit problem is ours
    # to fix, not the member's to read
    error = body.get("error")
    error = error if isinstance(error, dict) else {}

    logger.error(
        "Sarvam STT failed (%s, %s): %s",
        response.status_code, error.get("code"), str(error.get("message", ""))[:200]
    )

    if response.status_code == 429:
        raise SpeechUnavailable(
            "Voice input is busy right now. Please wait a moment or type instead."
        )

    if response.status_code in (400, 413, 415, 422):
        raise SpeechUnavailable(
            "That recording couldn't be read. Please try again."
        )

    # 402 no credit left, 401/403 key refused, 5xx down
    raise SpeechUnavailable(
        "Voice input is unavailable right now. Please type instead."
    )
