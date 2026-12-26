"""
Turning a recorded clip into words.

With Azure or Sarvam set up, every voice button in the app comes here. Without it,
only devices whose browser cannot listen for itself do: the Android app,
where WebView has no SpeechRecognition.

Signed in on purpose: a recording is somebody's voice describing a fault
in their home, and an open endpoint here would also be a free
transcription service for anyone who found it, billed to GigEzee.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool

from app.authz import require_user
from app.gnani import (
    ACCEPTED_TYPES,
    LANGUAGE_CODES,
    MAX_BYTES,
    NothingHeard,
    SpeechUnavailable,
)
from app.models.user import User
from app.speech_to_text import is_configured, is_preferred, transcribe

logger = logging.getLogger("gigezee.speech")

router = APIRouter(prefix="/speech", tags=["Speech"])


@router.get("/available")
def speech_available():
    """
    Whether recorded clips can be transcribed at all. The app asks before
    showing a mic it would not be able to honour. `preferred` tells it to
    record even where the browser has its own speech recognition.
    """
    return {
        "available": is_configured(),
        "preferred": is_preferred(),
        "languages": sorted(LANGUAGE_CODES),
    }


@router.post("/transcribe")
async def transcribe_speech(
    audio: UploadFile = File(...),
    language: str = Form("en"),
    # The words to weight, from the same keyword list the app matches
    # on, comma-separated. Optional.
    bias: Optional[str] = Form(None),
    # The device can listen for itself if this fails, so only the first
    # speech service is tried
    can_listen: bool = Form(False),
    caller: User = Depends(require_user)
):
    if audio.content_type and audio.content_type.split(";")[0] not in ACCEPTED_TYPES:
        raise HTTPException(
            status_code=400,
            detail="That audio format isn't supported."
        )

    # One byte past the speech service's own limit is enough to refuse it
    data = await audio.read(MAX_BYTES + 1)

    if len(data) > MAX_BYTES:
        raise HTTPException(status_code=400, detail="That recording is too long. Please try a shorter one.")

    try:
        # In a thread: the wait for the speech service must not hold up
        # every other request
        transcript = await run_in_threadpool(
            transcribe,
            data,
            audio.content_type,
            only_first=can_listen,
            language=language,
            bias=bias.split(",") if bias else None,
            filename=audio.filename or "speech.webm"
        )
    except NothingHeard as error:
        raise HTTPException(status_code=422, detail=str(error))
    except SpeechUnavailable as error:
        # 503 rather than 500: the app treats it as "use another way in"
        raise HTTPException(status_code=503, detail=str(error))

    logger.info(
        "transcribed %s bytes of %s for user %s",
        len(data), language, caller.id
    )

    return {"transcript": transcript}
