"""
Files in Google Cloud Storage: profile photos and job evidence.

Two buckets, made by deploy/gcp/deploy.sh:

  GCS_PHOTOS_BUCKET     public, like the profile-photos bucket on Supabase
                        it replaces: avatars are shown to the other side of
                        a booking. Files can be opened, not listed.
  GCS_EVIDENCE_BUCKET   private. Files are only shown through signed links.

There is no key to keep: on Cloud Run the server signs in as its own
service account. Leave the settings unset and the app stays on Supabase.
Which buckets are used for NEW files is decided here; an evidence file
already stored is always read from where its row says it is.
"""

import logging
import os
import threading
from datetime import timedelta
from typing import Optional
from urllib.parse import quote

import requests
from google.api_core.exceptions import GoogleAPIError, NotFound, PreconditionFailed
from google.auth.exceptions import GoogleAuthError

from app.config import NO_LIVE_SERVICES

logger = logging.getLogger(__name__)

PHOTOS_BUCKET = (os.getenv("GCS_PHOTOS_BUCKET") or "").strip()
EVIDENCE_BUCKET = (os.getenv("GCS_EVIDENCE_BUCKET") or "").strip()

# Signing a link without a key file needs the full scope, not just storage
SCOPES = ("https://www.googleapis.com/auth/cloud-platform",)

# Marks a file sent straight from the app with the link it was sent with
UPLOAD_TAG = "upload-id"

FAILURES = (GoogleAPIError, GoogleAuthError, requests.RequestException)

_lock = threading.Lock()
_state = {"client": None}


class GoogleStorageError(RuntimeError):
    """Google Cloud Storage couldn't be reached, or refused."""


class AlreadyStored(GoogleStorageError):
    """There is a file at that path, and it was not replaced."""


class NotStored(GoogleStorageError):
    """There is no file at that path."""


def photos_on() -> bool:
    return bool(PHOTOS_BUCKET) and not NO_LIVE_SERVICES


def evidence_on() -> bool:
    return bool(EVIDENCE_BUCKET) and not NO_LIVE_SERVICES


def client():
    """One client for the process. Tests put a fake one in _state."""
    with _lock:
        if _state["client"] is None:
            if NO_LIVE_SERVICES:
                raise GoogleStorageError("Live services are switched off.")

            import google.auth
            from google.cloud import storage

            try:
                credentials, project = google.auth.default(scopes=SCOPES)
            except GoogleAuthError as error:
                raise GoogleStorageError("The server isn't signed in to Google Cloud.") from error

            # Requests are never billed to, or looked up in, a project here,
            # so a missing project name is no reason to fail
            _state["client"] = storage.Client(project=project or "gigezee", credentials=credentials)

        return _state["client"]


def _blob(bucket: str, path: str):
    return client().bucket(bucket).blob(path)


def put(bucket: str, path: str, data: bytes, content_type: str, cache_control: Optional[str] = None) -> None:
    """Store a new file. Never replaces one: raises AlreadyStored instead."""
    try:
        blob = _blob(bucket, path)
        blob.cache_control = cache_control
        # Google compares the checksum before it keeps the file, so a copy
        # damaged on the way is refused
        blob.upload_from_string(data, content_type=content_type, if_generation_match=0,
                                checksum="md5", timeout=120)
    except PreconditionFailed as error:
        raise AlreadyStored(f"{path} is already stored.") from error
    except FAILURES as error:
        raise GoogleStorageError(f"Google Cloud Storage refused the upload ({type(error).__name__}).") from error


def _tagged(bucket: str, path: str, upload_id: str):
    """The file as it is now, if it was sent with that upload link."""
    blob = client().bucket(bucket).get_blob(path, timeout=30)

    if blob is None or (blob.metadata or {}).get(UPLOAD_TAG) != upload_id:
        raise NotStored(f"{path} isn't stored, or was replaced.")

    return blob


def get(bucket: str, path: str) -> bytes:
    try:
        return _blob(bucket, path).download_as_bytes(timeout=120)
    except NotFound as error:
        raise NotStored(f"{path} isn't stored.") from error
    except FAILURES as error:
        raise GoogleStorageError(f"Couldn't read from Google Cloud Storage ({type(error).__name__}).") from error


def get_upload(bucket: str, path: str, upload_id: str, max_bytes: int) -> bytes:
    """A file sent with signed_upload; no more than max_bytes + 1 of it."""
    try:
        blob = _tagged(bucket, path, upload_id)
        # That exact version, should another upload land meanwhile
        return blob.download_as_bytes(end=max_bytes, if_generation_match=blob.generation, timeout=120)
    except PreconditionFailed as error:
        raise NotStored(f"{path} was replaced.") from error
    except NotFound as error:
        raise NotStored(f"{path} isn't stored.") from error
    except FAILURES as error:
        raise GoogleStorageError(f"Couldn't read from Google Cloud Storage ({type(error).__name__}).") from error


def remove(bucket: str, path: str) -> None:
    """Delete a file. One that is already gone counts as deleted."""
    try:
        _blob(bucket, path).delete(timeout=30)
    except NotFound:
        pass
    except FAILURES as error:
        raise GoogleStorageError(f"Google Cloud Storage refused the delete ({type(error).__name__}).") from error


def remove_upload(bucket: str, path: str, upload_id: str) -> None:
    """Delete a file sent with signed_upload, unless a newer one replaced it."""
    try:
        blob = _tagged(bucket, path, upload_id)
        blob.delete(if_generation_match=blob.generation, timeout=30)
    except (NotStored, NotFound, PreconditionFailed):
        pass
    except FAILURES as error:
        raise GoogleStorageError(f"Google Cloud Storage refused the delete ({type(error).__name__}).") from error


def _signed(bucket: str, path: str, seconds: int, **options) -> str:
    try:
        blob = _blob(bucket, path)
        credentials = blob.client._credentials

        # On Cloud Run there is no private key. Google signs for the
        # service account instead, which needs a fresh token and its name
        if not hasattr(credentials, "sign_bytes"):
            from google.auth.transport.requests import Request

            with _lock:
                if not credentials.valid:
                    credentials.refresh(Request())

            options.update(service_account_email=credentials.service_account_email,
                           access_token=credentials.token)

        return blob.generate_signed_url(version="v4", expiration=timedelta(seconds=seconds), **options)
    except FAILURES as error:
        raise GoogleStorageError(f"Couldn't sign a link ({type(error).__name__}).") from error


def signed_url(bucket: str, path: str, seconds: int) -> str:
    """A link that shows a private file for `seconds`."""
    return _signed(bucket, path, seconds, method="GET")


def signed_upload(bucket: str, path: str, upload_id: str, content_type: str, max_bytes: int, seconds: int) -> dict:
    """
    A link the app can send one file to, straight from the phone. Google
    itself refuses a different type or anything over max_bytes, and marks
    the file with upload_id.
    """
    headers = {"Content-Type": content_type, "x-goog-content-length-range": f"0,{max_bytes}",
               f"x-goog-meta-{UPLOAD_TAG}": upload_id}
    # generate_signed_url adds Host to the dictionary it is given
    url = _signed(bucket, path, seconds, method="PUT", headers=dict(headers))
    return {"url": url, "headers": headers}


def public_url(bucket: str, path: str) -> str:
    return f"https://storage.googleapis.com/{bucket}/{quote(path)}"
