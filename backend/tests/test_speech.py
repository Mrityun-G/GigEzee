"""Tests speech to text with a stand-in for Azure, Sarvam and Gnani: no key is
needed and nothing is sent. Run with: npm test (from the project folder)"""
import io
import json
import sys
import time
import wave
from pathlib import Path
from types import SimpleNamespace

# Lets "import app..." work wherever the script is started from
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import av
import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import azure_speech, gnani, sarvam
from app.authz import require_user
from app.routers import speech

passed = failed = 0


def check(label, ok):
    global passed, failed
    if ok:
        passed += 1
        print(f"PASS {label}")
    else:
        failed += 1
        print(f"FAIL {label}")


CALLS = []
ANSWER = {}


def fake_post(url, **kwargs):
    CALLS.append((url, kwargs))
    if ANSWER.get("raises"):
        raise ANSWER["raises"]
    response = requests.Response()
    response.status_code = ANSWER["status"]
    response._content = ANSWER["body"]
    return response


def answer(status=200, body=None, raises=None):
    ANSWER.clear()
    ANSWER.update(
        status=status, raises=raises,
        body=body if isinstance(body, bytes) else json.dumps(body or {}).encode()
    )


# Both services share the one requests module
requests.post = fake_post

api = FastAPI()
api.include_router(speech.router)
client = TestClient(api)


def say(language="ta", bias="குழாய்,plumb", content_type="audio/webm;codecs=opus", clip=b"clip" * 500, **more):
    return client.post(
        "/speech/transcribe",
        files={"audio": ("speech.webm", clip, content_type)},
        data={"language": language, "bias": bias, **more},
    )


# ---------- who may use it ----------
azure_speech.AZURE_SPEECH_KEY = ""
sarvam.SARVAM_API_KEY = "test-key"
gnani.GNANI_API_KEY = "old-key"

check("signed-out callers are refused", say().status_code in (401, 403) and not CALLS)
api.dependency_overrides[require_user] = lambda: SimpleNamespace(id="u1")

# ---------- which service ----------
check("with a Sarvam key the app is told to record everywhere",
      client.get("/speech/available").json() == {
          "available": True, "preferred": True, "languages": ["en", "kn", "ta"]})

answer(body={"transcript": " குழாய் கசிகிறது ", "language_code": "ta-IN"})
reply = say()
url, sent = CALLS[-1]
check("Sarvam's words come back", reply.json() == {"transcript": "குழாய் கசிகிறது"})
check("the clip goes to Sarvam, with its key",
      url == "https://api.sarvam.ai/speech-to-text" and sent["headers"] == {"api-subscription-key": "test-key"})
check("in the member's language and script",
      (sent["data"]["model"], sent["data"]["mode"], sent["data"]["language_code"])
      == ("saaras:v4", "transcribe", "ta-IN"))
check("with the service words", json.loads(sent["data"]["keyterms"]) == ["குழாய்", "plumb"])
check("as a plain audio type", sent["files"]["file"][2] == "audio/webm")

terms = sarvam.clean_keyterms(["a", "A", " ", "x" * 65, "short  circuit"] + [f"w{i}" for i in range(80)])
check("word list stays inside Sarvam's limits", len(terms) == 50 and terms[:2] == ["a", "short circuit"])

# ---------- when it goes wrong ----------
SECRET = "account 991 has no credit"

for status in (401, 402, 403, 429, 500, 503):
    answer(status, {"error": {"code": "x", "message": SECRET}})
    reply = say()
    check(f"every service failing with {status}: asks them to type, without the reason",
          reply.status_code == 503 and "type instead" in reply.text and SECRET not in reply.text)

answer(502, b"<html>bad gateway</html>")
check("an answer that isn't JSON is handled", say().status_code == 503)
answer(raises=requests.Timeout())
check("a slow answer is handled", say().status_code == 503)
answer(raises=requests.ConnectionError())
check("no connection is handled", say().status_code == 503)
answer(body={"transcript": ""})
check("silence is not reported as a broken service", say().status_code == 422)

# ---------- Azure ----------
azure_speech.AZURE_SPEECH_KEY = "azure-key"
AZURE_URL = "https://centralindia.stt.speech.microsoft.com/speech/recognition/conversation/cognitiveservices/v1"


def clip(container, codec, seconds, rate=48000):
    """A recording like a phone's: `seconds` of a 440 Hz tone."""
    import math
    import struct

    out = io.BytesIO()
    with av.open(out, "w", format=container) as file:
        stream = file.add_stream(codec, rate=rate)
        stream.layout = "mono"
        tone = struct.pack(f"<{rate}h", *(int(9000 * math.sin(2 * math.pi * 440 * i / rate)) for i in range(rate)))
        resampler = av.AudioResampler(format=stream.format.name, layout="mono", rate=rate,
                                      frame_size=stream.codec_context.frame_size or 960)
        for second in range(seconds):
            frame = av.AudioFrame(format="s16", layout="mono", samples=rate)
            frame.planes[0].update(tone)
            frame.sample_rate = rate
            frame.pts = second * rate
            for part in resampler.resample(frame):
                file.mux(stream.encode(part))
        for part in resampler.resample(None):
            file.mux(stream.encode(part))
        file.mux(stream.encode(None))
    return out.getvalue()


def heard():
    """What Azure was sent: (channels, bytes per sample, rate, seconds)."""
    with wave.open(io.BytesIO(CALLS[-1][1]["data"])) as wav:
        return wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes() / wav.getframerate()


def is_wav_of(seconds):
    channels, width, rate, length = heard()
    return (channels, width, rate) == (1, 2, 16000) and abs(length - seconds) < 0.15


answer(body={"RecognitionStatus": "Success", "DisplayText": "குழாய் கசிகிறது."})
WEBM = clip("webm", "libopus", 3)
CALLS.clear()
reply = say(clip=WEBM)
url, sent = CALLS[-1]
check("Azure is asked first, and its words come back",
      reply.json() == {"transcript": "குழாய் கசிகிறது."} and url == AZURE_URL and len(CALLS) == 1)
check("with its key and the member's language",
      sent["headers"]["Ocp-Apim-Subscription-Key"] == "azure-key" and sent["params"]["language"] == "ta-IN")
check("an Android or Chrome recording arrives as the WAV Azure needs", is_wav_of(3))

for name, container, codec in (("Safari", "mp4", "aac"), ("Firefox", "ogg", "libopus"), ("WAV", "wav", "pcm_s16le")):
    say(clip=clip(container, codec, 2))
    check(f"so does a {name} one", is_wav_of(2))

started = time.monotonic()
say(clip=clip("webm", "libopus", 90))
check("a long recording is cut at 30 seconds", heard()[3] == 30 and time.monotonic() - started < 10)

for status in ("NoMatch", "InitialSilenceTimeout", "BabbleTimeout"):
    answer(body={"RecognitionStatus": status})
    CALLS.clear()
    check(f"{status} means nothing was heard, and no other service is asked",
          say(clip=WEBM).status_code == 422 and len(CALLS) == 1)

CALLS.clear()
answer(429, {"error": {"code": "429", "message": SECRET}})
check("a browser that can listen for itself costs nothing more when the free hours run out",
      say(clip=WEBM, can_listen="true").status_code == 503 and [c[0] for c in CALLS] == [AZURE_URL])


def azure_is_out(url, **kwargs):
    if "microsoft" in url:
        answer(403, b"Quota Exceeded")
    else:
        answer(body={"transcript": "from the next service"})
    return fake_post(url, **kwargs)


requests.post = azure_is_out
CALLS.clear()
check("the Android app gets the next service instead",
      say(clip=WEBM).json() == {"transcript": "from the next service"}
      and [c[0] for c in CALLS] == [AZURE_URL, sarvam.STT_URL])
requests.post = fake_post

CALLS.clear()
answer(body={"RecognitionStatus": "Success", "DisplayText": "x"})
for label, junk in (("nonsense", b"clip" * 500), ("a playlist", b"#EXTM3U\nfile:///etc/passwd\n" * 50),
                    ("a cut-off recording", WEBM[:40])):
    reply = say(clip=junk, can_listen="true")
    check(f"{label} is refused without asking Azure", reply.status_code in (422, 503) and not CALLS)

azure_speech._turn.acquire()
azure_speech.TURN_SECONDS = 0.05
check("a clip waits its turn on the free plan", "busy" in say(clip=WEBM, can_listen="true").text and not CALLS)
azure_speech._turn.release()
check("and the next one goes through", say(clip=WEBM).status_code == 200)
check("the app is told to record everywhere", client.get("/speech/available").json()["preferred"] is True)
azure_speech.AZURE_SPEECH_KEY = ""

# ---------- with neither Azure nor Sarvam ----------
sarvam.SARVAM_API_KEY = ""
answer(body={"transcript": "tap leaking"})
reply = say("en")
check("then Gnani still answers",
      reply.json() == {"transcript": "tap leaking"} and CALLS[-1][0] == gnani.STT_URL)
check("and browsers keep using their own recognition",
      client.get("/speech/available").json()["preferred"] is False)

gnani.GNANI_API_KEY = ""
check("with neither key, voice is off", client.get("/speech/available").json()["available"] is False)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
