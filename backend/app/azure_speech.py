"""
Speech to text through Microsoft Azure Speech.

Once AZURE_SPEECH_KEY is set, this is the first service asked to turn a
recorded clip into words (see app/speech_to_text.py). Its free plan (F0)
gives 5 hours of audio a month, one clip at a time; past that Azure
refuses requests until the next month.

The key never leaves the server. A VITE_ variable would be compiled into
the JS bundle and the APK for anyone to read.

Reference (read 2026-12-26):
https://learn.microsoft.com/en-us/azure/ai-services/speech-service/rest-speech-to-text-short
"""

import io
import logging
import threading
import wave
from typing import Optional

import av
import requests

from app.config import AZURE_SPEECH_KEY, AZURE_SPEECH_REGION
from app.gnani import LANGUAGE_CODES, MAX_BYTES, MAX_SECONDS, NothingHeard, SpeechUnavailable

logger = logging.getLogger("gigezee.azure_speech")

STT_PATH = "/speech/recognition/conversation/cognitiveservices/v1"

SAMPLE_RATE = 16000

# What the app's recorders produce: webm (Chrome, Android), mp4 (Safari),
# ogg (Firefox), and plain wav. Only these readers are ever tried on a
# member's upload.
CONTAINERS = ("matroska,webm", "mov,mp4,m4a,3gp,3g2,mj2", "ogg", "wav")

TIMEOUT_SECONDS = 20

# The free plan answers one request at a time, so clips take turns
_turn = threading.Lock()
TURN_SECONDS = 10


def is_configured() -> bool:
    return bool(AZURE_SPEECH_KEY)


def _open(audio: bytes):
    head = audio[:12]

    if head[:4] == b"\x1aE\xdf\xa3":
        container = CONTAINERS[0]
    elif head[4:8] == b"ftyp":
        container = CONTAINERS[1]
    elif head[:4] == b"OggS":
        container = CONTAINERS[2]
    elif head[:4] == b"RIFF":
        container = CONTAINERS[3]
    else:
        raise ValueError("not a recording this app makes")

    return av.open(io.BytesIO(audio), format=container.split(",")[0], metadata_errors="ignore")


def to_wav(audio: bytes) -> bytes:
    """
    The clip as 16 kHz mono WAV: Azure doesn't take the webm and mp4 that
    phones and browsers record. Cut at MAX_SECONDS, whatever the file
    claims, so a small upload can't unpack into hours of sound.
    """
    limit = MAX_SECONDS * SAMPLE_RATE * 2
    sound = bytearray()
    resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)

    def keep(frames):
        for frame in frames:
            # The plane can be padded past the real samples
            sound.extend(bytes(frame.planes[0])[:frame.samples * 2])

    with _open(audio) as recording:
        for frame in recording.decode(audio=0):
            keep(resampler.resample(frame))

            if len(sound) >= limit:
                break

    keep(resampler.resample(None))

    out = io.BytesIO()

    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(bytes(sound[:limit]))

    return out.getvalue() if sound else b""


def transcribe(
    audio: bytes,
    content_type: Optional[str],
    language: str = "en",
    # Azure's short-audio service has nowhere to send these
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

    try:
        wav = to_wav(audio)
    except (av.FFmpegError, ValueError, IndexError) as error:
        logger.warning("could not read a %s clip: %s", content_type, type(error).__name__)
        raise SpeechUnavailable("That recording couldn't be read. Please try again.")

    if not wav:
        raise NothingHeard("No audio was recorded. Please try again.")

    if not _turn.acquire(timeout=TURN_SECONDS):
        raise SpeechUnavailable(
            "Voice input is busy right now. Please wait a moment or type instead."
        )

    try:
        response = requests.post(
            f"https://{AZURE_SPEECH_REGION}.stt.speech.microsoft.com{STT_PATH}",
            params={
                "language": LANGUAGE_CODES.get(language, LANGUAGE_CODES["en"]),
                "format": "simple",
            },
            headers={
                "Ocp-Apim-Subscription-Key": AZURE_SPEECH_KEY,
                "Content-Type": "audio/wav; codecs=audio/pcm; samplerate=16000",
                "Accept": "application/json",
            },
            data=wav,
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
    finally:
        _turn.release()

    try:
        body = response.json()
    except ValueError:
        body = None

    if not isinstance(body, dict):
        body = {}

    status = body.get("RecognitionStatus")

    if response.status_code == 200 and status != "Error":
        # NoMatch, InitialSilenceTimeout and BabbleTimeout have no words
        transcript = str(body.get("DisplayText") or "").strip()

        if status != "Success" or not transcript:
            raise NothingHeard(
                "Nothing was heard. Please speak a little louder and retry."
            )

        return transcript

    # The reason is logged, never shown: a key or free-hours problem is
    # ours to fix, not the member's to read
    logger.error(
        "Azure STT failed (%s, %s): %s",
        response.status_code, status, response.text[:200]
    )

    if response.status_code == 400:
        raise SpeechUnavailable(
            "That recording couldn't be read. Please try again."
        )

    # 401 key or region refused, 403 or 429 free hours used up, 5xx down
    raise SpeechUnavailable(
        "Voice input is unavailable right now. Please type instead."
    )
