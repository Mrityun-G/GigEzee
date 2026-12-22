"""
Where evidence files are kept, and how they are shown.

Production: a private bucket. Google Cloud Storage when
GCS_EVIDENCE_BUCKET is set (app/google_storage.py), otherwise Supabase
Storage (SUPABASE_EVIDENCE_BUCKET, default gigezee-evidence). The backend
never overwrites a file, and the browser never holds a storage key. Files
are shown through signed URLs that last SIGNED_SECONDS, issued only after
the caller's access is checked.

Each row says where its own file is (storage_backend, bucket), so files on
Supabase keep working while scripts/move_files.py copies them to Google.

With neither (local development, tests): the bytes go into the
evidence_blobs table and are served by GET /evidence/{id}/file with a
short-lived HMAC signature in the link, behind the same access checks.
"""

import hashlib
import logging
import os
import time
import uuid
from typing import Optional

import requests
from sqlalchemy.orm import Session

from app import google_storage, supabase_storage
from app.config import SUPABASE_SERVICE_ROLE_KEY, SUPABASE_URL
from app.models.evidence import EvidenceBlob, ServiceEvidence
from app.secrets_util import constant_time_equal, keyed_hash

logger = logging.getLogger(__name__)

BUCKET = (os.getenv("SUPABASE_EVIDENCE_BUCKET") or "gigezee-evidence").strip()

SIGNED_SECONDS = 300

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_VIDEO_BYTES = 40 * 1024 * 1024

IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
VIDEO_TYPES = {"video/mp4": "mp4", "video/webm": "webm", "video/quicktime": "mov"}

GOOGLE = "GOOGLE"
SUPABASE = "SUPABASE"
DATABASE = "DATABASE"

# Set False in tests to leave Supabase out
USE_SUPABASE = True

_bucket_checked = {"done": False}


class StorageError(RuntimeError):
    pass


def backend() -> str:
    """Where a new file goes."""
    if google_storage.evidence_on():
        return GOOGLE

    return SUPABASE if USE_SUPABASE and supabase_storage.is_configured() else DATABASE


def bucket_for(where: str) -> Optional[str]:
    return {GOOGLE: google_storage.EVIDENCE_BUCKET, SUPABASE: BUCKET}.get(where)


def sniff(data: bytes) -> Optional[str]:
    """The real type of a file from its first bytes, whatever it claims to be."""
    head = data[:16]

    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"

    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"

    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"

    if head[4:8] == b"ftyp":
        brand = head[8:12]
        return "video/quicktime" if brand == b"qt  " else "video/mp4"

    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm"

    return None


def check_file(declared_type: str, data: bytes) -> tuple:
    """(content type, IMAGE or VIDEO, extension) or raises StorageError."""
    if not data:
        raise StorageError("The file is empty.")

    actual = sniff(data)

    if actual is None:
        raise StorageError("Only JPEG, PNG or WebP photos and MP4, WebM or MOV videos can be uploaded.")

    # A phone may call an MP4 "quicktime" or the reverse; both are video
    declared = (declared_type or "").split(";")[0].strip().lower()
    same_family = declared.split("/")[0] == actual.split("/")[0]

    if declared and not same_family:
        raise StorageError("The file isn't what it says it is.")

    if actual in IMAGE_TYPES:
        if len(data) > MAX_IMAGE_BYTES:
            raise StorageError("Photos can be up to 8 MB.")
        return actual, "IMAGE", IMAGE_TYPES[actual]

    if len(data) > MAX_VIDEO_BYTES:
        raise StorageError("Videos can be up to 40 MB. Record a shorter clip.")

    return actual, "VIDEO", VIDEO_TYPES[actual]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _headers(extra: Optional[dict] = None) -> dict:
    return {
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "apikey": SUPABASE_SERVICE_ROLE_KEY or "",
        **(extra or {}),
    }


def ensure_bucket() -> None:
    """Create the private bucket on first use if the migration hasn't."""
    if _bucket_checked["done"] or backend() != SUPABASE:
        return

    base = SUPABASE_URL.rstrip("/")

    try:
        response = requests.get(f"{base}/storage/v1/bucket/{BUCKET}", headers=_headers(), timeout=15)

        if response.status_code == 200:
            if response.json().get("public"):
                logger.error("Evidence bucket %s is PUBLIC. Make it private in Supabase.", BUCKET)
            _bucket_checked["done"] = True
            return

        created = requests.post(
            f"{base}/storage/v1/bucket",
            headers=_headers({"Content-Type": "application/json"}),
            json={
                "id": BUCKET,
                "name": BUCKET,
                "public": False,
                "file_size_limit": MAX_VIDEO_BYTES,
                "allowed_mime_types": sorted({*IMAGE_TYPES, *VIDEO_TYPES}),
            },
            timeout=15,
        )

        if created.status_code < 400 or "already exists" in created.text.lower():
            _bucket_checked["done"] = True
    except requests.RequestException:
        logger.warning("Couldn't check the evidence bucket; will try again")


def _keep_in_database(db: Session, evidence: ServiceEvidence, data: bytes) -> None:
    evidence.storage_backend = DATABASE
    evidence.bucket = None
    db.add(EvidenceBlob(evidence_id=evidence.id, data=data))


def put(db: Session, evidence: ServiceEvidence, data: bytes) -> None:
    """Store the file for an evidence row that is already added to the session.

    Tries the bucket first. If it is unreachable or refuses the upload,
    falls back to keeping the bytes in the evidence_blobs table so uploads
    never fail completely when storage is temporarily down.
    """
    if evidence.storage_backend == DATABASE:
        _keep_in_database(db, evidence, data)
        return

    if evidence.storage_backend == GOOGLE:
        try:
            google_storage.put(evidence.bucket, evidence.storage_path, data,
                               evidence.content_type, "private, max-age=300")
        except google_storage.GoogleStorageError as error:
            logger.warning("Evidence upload failed, falling back to database: %s", error)
            _keep_in_database(db, evidence, data)
        return

    ensure_bucket()

    try:
        response = requests.post(
            f"{SUPABASE_URL.rstrip('/')}/storage/v1/object/{evidence.bucket}/{evidence.storage_path}",
            data=data,
            headers=_headers({
                "Content-Type": evidence.content_type,
                # Never replace: evidence is write-once
                "x-upsert": "false",
                "Cache-Control": "private, max-age=300",
            }),
            timeout=120,
        )
    except requests.RequestException as error:
        logger.warning("Supabase storage unreachable, falling back to database: %s", error)
        _keep_in_database(db, evidence, data)
        return

    if response.status_code >= 400:
        logger.warning(
            "Evidence upload refused (%s), falling back to database: %s",
            response.status_code, response.text[:200],
        )
        _keep_in_database(db, evidence, data)


# ---------------------------------------------------------
# Videos too big to pass through the API
#
# Cloud Run refuses any request over 32 MiB, and videos may be 40 MB. The
# app sends a big one straight to a holding folder in the bucket, with a
# link made for that one file, then tells the API to add it to the job.
# The file only becomes evidence there, after the same checks as any
# other: until then nothing points at it, and Google deletes whatever is
# left in the holding folder after a day.
# ---------------------------------------------------------

HOLDING_FOLDER = "incoming"

UPLOAD_LINK_SECONDS = 900


def _holding_path(booking_id, user_id) -> str:
    # Built from the booking and the caller, so an upload can only be
    # claimed by the person who made it, for the job they made it for. One
    # place each: asking for many links can't fill the bucket, because
    # every upload replaces the one before
    return f"{HOLDING_FOLDER}/{booking_id}/{user_id}"


def upload_link(booking_id, user_id, content_type: str) -> Optional[dict]:
    """Where to send a big file, or None when it has to go through the API."""
    if backend() != GOOGLE:
        return None

    upload_id = str(uuid.uuid4())

    try:
        link = google_storage.signed_upload(
            google_storage.EVIDENCE_BUCKET, _holding_path(booking_id, user_id), upload_id,
            content_type, MAX_VIDEO_BYTES, UPLOAD_LINK_SECONDS,
        )
    except google_storage.GoogleStorageError as error:
        raise StorageError("File storage didn't answer. Please try again.") from error

    return {"upload_id": upload_id, "method": "PUT", **link}


def claim_upload(booking_id, user_id, upload_id: uuid.UUID) -> bytes:
    """The bytes of a file sent with upload_link."""
    if backend() != GOOGLE:
        raise StorageError("The upload wasn't found. Please send the file again.")

    try:
        return google_storage.get_upload(google_storage.EVIDENCE_BUCKET, _holding_path(booking_id, user_id),
                                         str(upload_id), MAX_VIDEO_BYTES)
    except google_storage.NotStored as error:
        raise StorageError("The upload wasn't found. Please send the file again.") from error
    except google_storage.GoogleStorageError as error:
        raise StorageError("File storage didn't answer. Please try again.") from error


def discard_upload(booking_id, user_id, upload_id: uuid.UUID) -> None:
    """Best effort: the holding folder empties itself after a day."""
    try:
        google_storage.remove_upload(google_storage.EVIDENCE_BUCKET, _holding_path(booking_id, user_id), str(upload_id))
    except google_storage.GoogleStorageError as error:
        logger.warning("Couldn't empty the holding folder: %s", error)


def _link_signature(evidence_id, expires: int) -> str:
    return keyed_hash("evidence-link", f"{evidence_id}:{expires}")


def signed_url(evidence: ServiceEvidence, seconds: int = SIGNED_SECONDS) -> Optional[str]:
    """
    A link that shows the file for `seconds`. Bucket links are absolute;
    database links are a backend path the apps put their backend URL in
    front of (the same as /photos/... links).
    """
    if evidence.purged_at is not None:
        return None

    if evidence.storage_backend == DATABASE:
        expires = int(time.time()) + seconds
        return f"/evidence/{evidence.id}/file?expires={expires}&sig={_link_signature(evidence.id, expires)}"

    if evidence.storage_backend == GOOGLE:
        try:
            return google_storage.signed_url(evidence.bucket, evidence.storage_path, seconds)
        except google_storage.GoogleStorageError as error:
            logger.warning("No link for evidence %s: %s", evidence.id, error)
            return None

    try:
        response = requests.post(
            f"{SUPABASE_URL.rstrip('/')}/storage/v1/object/sign/{evidence.bucket}/{evidence.storage_path}",
            headers=_headers({"Content-Type": "application/json"}),
            json={"expiresIn": seconds},
            timeout=15,
        )
    except requests.RequestException:
        return None

    if response.status_code >= 400:
        return None

    signed = response.json().get("signedURL") or response.json().get("signedUrl")

    if not signed:
        return None

    if signed.startswith("http"):
        return signed

    return f"{SUPABASE_URL.rstrip('/')}/storage/v1{signed if signed.startswith('/') else '/' + signed}"


def link_is_valid(evidence_id, expires: int, signature: str) -> bool:
    if expires < int(time.time()):
        return False

    return constant_time_equal(signature or "", _link_signature(evidence_id, expires))


def read_blob(db: Session, evidence: ServiceEvidence) -> Optional[bytes]:
    blob = db.get(EvidenceBlob, evidence.id)
    return blob.data if blob else None


def purge_file(db: Session, evidence: ServiceEvidence) -> None:
    """Remove the stored file (retention purge). The metadata row stays."""
    if evidence.storage_backend == DATABASE:
        blob = db.get(EvidenceBlob, evidence.id)

        if blob is not None:
            db.delete(blob)
        return

    if evidence.storage_backend == GOOGLE:
        try:
            google_storage.remove(evidence.bucket, evidence.storage_path)
        except google_storage.GoogleStorageError as error:
            raise StorageError("Couldn't reach file storage.") from error
        return

    try:
        requests.delete(
            f"{SUPABASE_URL.rstrip('/')}/storage/v1/object/{evidence.bucket}",
            headers=_headers({"Content-Type": "application/json"}),
            json={"prefixes": [evidence.storage_path]},
            timeout=30,
        )
    except requests.RequestException as error:
        raise StorageError("Couldn't reach file storage.") from error
