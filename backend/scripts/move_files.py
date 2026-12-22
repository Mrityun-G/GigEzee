"""
Copy profile photos and job evidence from Supabase Storage to Google Cloud
Storage, and point the database at the copies.

deploy/gcp/deploy.sh move-files runs this as a Cloud Run job:

    python scripts/move_files.py check-access PHOTOS_BUCKET EVIDENCE_BUCKET
    python scripts/move_files.py copy PHOTOS_BUCKET EVIDENCE_BUCKET

`check-access` stores, opens and deletes a test file in each bucket the way
the app does. It changes nothing else.

`copy` takes one file at a time. A file is read from Supabase, checked
(evidence against the size and SHA-256 recorded when it was uploaded),
stored on Google, and only then does its database row change, so the app
can open every file throughout. Nothing on Supabase is changed or deleted.
It can be stopped and run again: files already moved are skipped.

Files are named in the output by record ID only, never by link.
"""

import os
import sys
import time
import traceback
import uuid
from pathlib import Path
from urllib.parse import quote, unquote

import requests
from sqlalchemy import String, cast, func, inspect, literal_column, select, table

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.models  # noqa: E402,F401
from app import evidence_store, google_storage  # noqa: E402
from app.config import SUPABASE_SERVICE_ROLE_KEY, SUPABASE_URL  # noqa: E402
from app.google_storage import AlreadyStored, GoogleStorageError  # noqa: E402

# The public bucket for profile photos on Supabase
OLD_PHOTOS = "profile-photos"

ACCESS_WAIT_SECONDS = 420

# This many failures in a row means something is down, not a bad file
GIVE_UP_AFTER = 5


class CantCopy(RuntimeError):
    """Why one file couldn't be copied."""


def supabase_base() -> str:
    return (SUPABASE_URL or "").rstrip("/")


def read_supabase(bucket: str, path: str) -> bytes:
    try:
        response = requests.get(
            f"{supabase_base()}/storage/v1/object/{bucket}/{quote(path)}",
            headers={"Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}", "apikey": SUPABASE_SERVICE_ROLE_KEY},
            timeout=120,
        )
    except requests.RequestException as error:
        raise CantCopy(f"Supabase didn't answer ({type(error).__name__})") from error

    if response.status_code != 200:
        raise CantCopy(f"Supabase answered {response.status_code}: {response.text[:120]}")

    return response.content


def read_public_photo(path: str) -> bytes:
    """
    Read without the server's key. People can set their own photo link, so
    it may name any file: this way it only ever reaches what is public.
    """
    try:
        response = requests.get(f"{supabase_base()}/storage/v1/object/public/{OLD_PHOTOS}/{quote(path)}", timeout=120)
    except requests.RequestException as error:
        raise CantCopy(f"Supabase didn't answer ({type(error).__name__})") from error

    if response.status_code != 200:
        raise CantCopy(f"Supabase answered {response.status_code}: {response.text[:120]}")

    return response.content


def store(bucket: str, path: str, data: bytes, content_type: str, cache_control: str) -> None:
    try:
        google_storage.put(bucket, path, data, content_type, cache_control)
    except AlreadyStored:
        # An earlier run got this far; make sure it is the same file
        if google_storage.get(bucket, path) != data:
            raise CantCopy("a different file is already stored on Google under this name")


def each(rows, move) -> tuple:
    """Runs move(row) for every row. (moved, [(id, reason)])"""
    moved, failed, in_a_row = 0, [], 0

    for row in rows:
        try:
            moved += 1 if move(row) else 0
            in_a_row = 0
        except (CantCopy, GoogleStorageError) as error:
            failed.append((row.id, str(error)))
            in_a_row += 1

            if in_a_row == GIVE_UP_AFTER:
                print(f"  Stopping: {GIVE_UP_AFTER} files in a row failed.", flush=True)
                break

    return moved, failed


def copy_evidence(session) -> tuple:
    from app.models.evidence import ServiceEvidence as Evidence

    waiting = (Evidence.storage_backend == evidence_store.SUPABASE, Evidence.purged_at.is_(None))
    rows = session.query(Evidence.id, Evidence.bucket, Evidence.storage_path, Evidence.content_type,
                         Evidence.size_bytes, Evidence.sha256).filter(*waiting).all()
    session.commit()
    print(f"Evidence files on Supabase: {len(rows)}", flush=True)

    def move(row) -> bool:
        data = read_supabase(row.bucket, row.storage_path)

        if len(data) != row.size_bytes or evidence_store.sha256(data) != row.sha256:
            raise CantCopy("the file on Supabase isn't the one that was uploaded (its SHA-256 differs)")

        target = google_storage.EVIDENCE_BUCKET
        store(target, row.storage_path, data, row.content_type, "private, max-age=300")

        changed = session.query(Evidence).filter(Evidence.id == row.id, *waiting).update(
            {"storage_backend": evidence_store.GOOGLE, "bucket": target}, synchronize_session=False)
        session.commit()

        if not changed:
            # Staff purged it in the meantime, so the copy must go as well
            google_storage.remove(target, row.storage_path)

        return bool(changed)

    return each(rows, move)


def copy_photos(session) -> tuple:
    from app.models.user import User

    prefix = f"{supabase_base()}/storage/v1/object/public/{OLD_PHOTOS}/"
    rows = session.query(User.id, User.avatar).filter(User.avatar.startswith(prefix, autoescape=True)).all()
    session.commit()
    print(f"Profile photos on Supabase: {len(rows)}", flush=True)

    def move(row) -> bool:
        path = unquote(row.avatar[len(prefix):].split("?")[0])

        if not all(part.strip(".") for part in path.split("/")) or "\\" in path:
            raise CantCopy("its link isn't a normal photo link")

        data = read_public_photo(path)
        content_type = evidence_store.sniff(data)

        # The browser used to write to this bucket itself, so it may hold
        # things that aren't photos. They don't belong in a public bucket
        if content_type not in evidence_store.IMAGE_TYPES:
            raise CantCopy("it isn't a JPEG, PNG or WebP photo")

        store(google_storage.PHOTOS_BUCKET, path, data, content_type, "public, max-age=86400")

        # Only if they haven't picked a new photo in the meantime
        changed = session.query(User).filter(User.id == row.id, User.avatar == row.avatar).update(
            {"avatar": google_storage.public_url(google_storage.PHOTOS_BUCKET, path)}, synchronize_session=False)
        session.commit()
        return bool(changed)

    return each(rows, move)


def other_links(session) -> dict:
    """{table.column: rows} still holding a link to a Supabase file."""
    found = {}
    connection = session.connection()
    inspector = inspect(connection)

    for name in inspector.get_table_names():
        for column in inspector.get_columns(name):
            if not isinstance(column["type"], String):
                continue

            quoted = connection.dialect.identifier_preparer.quote(column["name"])
            rows = session.execute(
                select(func.count()).select_from(table(name))
                .where(cast(literal_column(quoted), String).like(f"{supabase_base()}/storage/v1/%"))
            ).scalar()

            if rows:
                found[f"{name}.{column['name']}"] = rows

    session.commit()
    return found


def copy(session) -> int:
    if not (SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY):
        raise SystemExit("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY aren't set.")

    problems = 0

    for what, run in (("evidence files", copy_evidence), ("profile photos", copy_photos)):
        moved, failed = run(session)
        problems += len(failed)
        print(f"  {moved} {what} moved, {len(failed)} not moved", flush=True)

        for record, reason in failed[:20]:
            print(f"  NOT MOVED {record}: {reason}")

    left = other_links(session)

    for place, rows in left.items():
        print(f"  Still linking to Supabase: {place} ({rows})")

    if problems or left:
        print("\nNot everything has moved, so keep Supabase running.")
        return 1

    print("\nEvery file the app uses is on Google Cloud Storage.")
    return 0


def try_buckets() -> None:
    """The things the app does with each bucket, on a small test file."""
    data, name = b"GigEzee access check", f"incoming/access-check/{uuid.uuid4()}"

    def expect(what: str, response) -> None:
        if response.status_code != 200:
            raise GoogleStorageError(f"{what} answered {response.status_code}: {response.text[:300]}")

    evidence, photos = google_storage.EVIDENCE_BUCKET, google_storage.PHOTOS_BUCKET

    try:
        link = google_storage.signed_upload(evidence, name, "check", "video/mp4", 1024, 300)
        expect("Uploading with a link", requests.put(link["url"], data=data, headers=link["headers"], timeout=30))

        if google_storage.get_upload(evidence, name, "check", 1024) != data:
            raise GoogleStorageError("The test file came back different.")

        expect("Opening a signed link", requests.get(google_storage.signed_url(evidence, name, 300), timeout=30))

        if requests.get(google_storage.public_url(evidence, name), timeout=30).status_code == 200:
            raise SystemExit("The evidence bucket is PUBLIC. Stop and make it private.")

        google_storage.put(photos, name, data, "text/plain", "no-store")
        expect("Opening a profile photo", requests.get(google_storage.public_url(photos, name), timeout=30))
    except requests.RequestException as error:
        raise GoogleStorageError(f"Google Cloud Storage didn't answer ({type(error).__name__}).") from error
    finally:
        for bucket in (evidence, photos):
            try:
                google_storage.remove(bucket, name)
            except GoogleStorageError:
                pass


def check_access() -> int:
    deadline = time.monotonic() + ACCESS_WAIT_SECONDS

    while True:
        try:
            try_buckets()
            print("The app can store, open and delete files in both buckets.")
            return 0
        except GoogleStorageError as error:
            if time.monotonic() > deadline:
                print(f"Still refused: {error} {error.__cause__ or ''}")
                return 1

            print(f"Not yet: {error} {error.__cause__ or ''}", flush=True)
            time.sleep(20)


def main() -> int:
    if len(sys.argv) != 4 or sys.argv[1] not in ("check-access", "copy"):
        raise SystemExit(__doc__)

    google_storage.PHOTOS_BUCKET, google_storage.EVIDENCE_BUCKET = sys.argv[2:4]

    if sys.argv[1] == "check-access":
        return check_access()

    from app.database import SessionLocal

    with SessionLocal() as session:
        return copy(session)


def finish(run) -> None:
    """
    Run the step, and end the process with its result straight away.

    Python normally takes every loaded library apart first. On Cloud Run
    one of the compiled ones crashed there ("signal 11"), after the work was
    done, and deploy.sh took that for a failed step. Nothing is left to
    clean up by then: files are stored and rows committed one at a time.
    """
    code = 1

    try:
        code = run()
    except SystemExit as stop:
        if isinstance(stop.code, str):
            print(stop.code, file=sys.stderr)
        else:
            code = stop.code or 0
    except BaseException:
        traceback.print_exc()
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)


if __name__ == "__main__":
    finish(main)
