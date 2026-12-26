"""Tests speech to text with a stand-in for Sarvam and Gnani: no key is
needed and nothing is sent. Run with: npm test (from the project folder)"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

# Lets "import app..." work wherever the script is started from
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import gnani, sarvam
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


def say(language="ta", bias="குழாய்,plumb", content_type="audio/webm;codecs=opus"):
    return client.post(
        "/speech/transcribe",
        files={"audio": ("speech.webm", b"clip" * 500, content_type)},
        data={"language": language, "bias": bias},
    )


# ---------- who may use it ----------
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
    check(f"Sarvam {status}: asks them to type, without the reason",
          reply.status_code == 503 and "type instead" in reply.text and SECRET not in reply.text)

answer(502, b"<html>bad gateway</html>")
check("an answer that isn't JSON is handled", say().status_code == 503)
answer(raises=requests.Timeout())
check("a slow answer is handled", say().status_code == 503)
answer(raises=requests.ConnectionError())
check("no connection is handled", say().status_code == 503)
answer(body={"transcript": ""})
check("silence is not reported as a broken service", say().status_code == 422)

# ---------- before the Sarvam key is added ----------
sarvam.SARVAM_API_KEY = ""
answer(body={"transcript": "tap leaking"})
reply = say("en")
check("until then Gnani still answers",
      reply.json() == {"transcript": "tap leaking"} and CALLS[-1][0] == gnani.STT_URL)
check("and browsers keep using their own recognition",
      client.get("/speech/available").json()["preferred"] is False)

gnani.GNANI_API_KEY = ""
check("with neither key, voice is off", client.get("/speech/available").json()["available"] is False)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
