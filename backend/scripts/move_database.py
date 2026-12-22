"""
Move the GigEzee database from Supabase to Cloud SQL.

deploy/gcp/deploy.sh runs this as a Cloud Run job, so neither database has
to be opened to the internet for it. By hand, from the backend folder:

    python scripts/move_database.py trial       # practice copy; the app carries on
    python scripts/move_database.py final       # stop changes, copy, check
    python scripts/move_database.py unfreeze    # let Supabase take changes again

SOURCE_DATABASE_URL is the database being left, TARGET_DATABASE_URL the new
one. DATABASE_URL is never used, so a normal app setting can't be the target
by accident, and neither address is ever printed.

`trial` only reads the source. Each run replaces the previous copy.

`final` first freezes the source: a trigger on every table refuses inserts,
updates and deletes. Without it, anything still connected to Supabase (the
old Render server, an API that hasn't restarted) would keep taking bookings
into a database nobody reads any more. If the copy then fails, the freeze is
taken off again and the app carries on where it was.

After a successful `final` the target is marked as live. Both copy commands
refuse a target with that mark, so running one again later can't replace
real bookings with an old copy.

Every table is compared by row count and by a hash of its contents, read in
the same snapshot the copy was taken from.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import psycopg2
from psycopg2 import sql

BACKEND = Path(__file__).resolve().parent.parent

FREEZE_SCHEMA = "gigezee_freeze"
FREEZE_TRIGGER = "gigezee_frozen"
FROZEN_MESSAGE = "This database has moved to Google Cloud SQL and no longer accepts changes"

# Outside `public`, so the app and the backup's table list never see it
MARK_SCHEMA = "gigezee_ops"

LOCK_TIMEOUT = "20s"


def plain_url(name: str) -> str:
    value = os.getenv(name, "").strip()

    if not value:
        raise SystemExit(f"{name} isn't set.")

    return value.replace("postgresql+psycopg2://", "postgresql://", 1)


def connect(url: str):
    connection = psycopg2.connect(url, connect_timeout=15)

    with connection.cursor() as cursor:
        # The same text for the same value on both servers, whatever their
        # defaults: the content hashes are taken over it
        cursor.execute(
            "SET TimeZone = 'UTC'; SET DateStyle = 'ISO, YMD'; SET IntervalStyle = 'postgres'; "
            "SET bytea_output = 'hex'; SET extra_float_digits = 1; SET statement_timeout = 0"
        )

    connection.commit()
    return connection


def server_id(cursor) -> tuple:
    cursor.execute("SELECT system_identifier::text FROM pg_control_system()")
    identifier = cursor.fetchone()[0]
    cursor.execute("SELECT current_database()")
    return identifier, cursor.fetchone()[0]


def same_database(source_url: str, target_url: str) -> bool:
    if source_url == target_url:
        return True

    try:
        ids = []

        for url in (source_url, target_url):
            connection = connect(url)

            with connection.cursor() as cursor:
                ids.append(server_id(cursor))

            connection.close()

        return ids[0] == ids[1]
    except psycopg2.errors.InsufficientPrivilege:
        # pg_control_system() is closed on some hosts; compare addresses
        parts = [(urlparse(url).hostname, urlparse(url).path, urlparse(url).query) for url in (source_url, target_url)]
        return parts[0] == parts[1]


def table_names(cursor) -> list:
    cursor.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') ORDER BY 1"
    )
    return [row[0] for row in cursor.fetchall()]


def contents(cursor) -> dict:
    """{table: (rows, hash of the rows in any order)}"""
    found = {}

    for table in table_names(cursor):
        cursor.execute(sql.SQL(
            "SELECT count(*), coalesce(sum(hashtextextended(t::text, 0)::numeric), 0)::text FROM public.{} t"
        ).format(sql.Identifier(table)))
        found[table] = cursor.fetchone()

    return found


# ---------------------------------------------------------
# Freezing the old database
# ---------------------------------------------------------

def freeze(url: str) -> None:
    connection = connect(url)

    with connection, connection.cursor() as cursor:
        # Wait for work in progress, but not for ever
        cursor.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
        cursor.execute(f"CREATE SCHEMA IF NOT EXISTS {FREEZE_SCHEMA}")
        cursor.execute(
            f"CREATE OR REPLACE FUNCTION {FREEZE_SCHEMA}.refuse() RETURNS trigger "
            "LANGUAGE plpgsql SET search_path = '' AS "
            f"$$ BEGIN RAISE EXCEPTION '{FROZEN_MESSAGE}' USING ERRCODE = '25006'; END $$"
        )

        for table in table_names(cursor):
            name = sql.Identifier(table)
            cursor.execute(sql.SQL(f"DROP TRIGGER IF EXISTS {FREEZE_TRIGGER} ON public.{{}}").format(name))
            cursor.execute(sql.SQL(
                f"CREATE TRIGGER {FREEZE_TRIGGER} BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE "
                f"ON public.{{}} FOR EACH STATEMENT EXECUTE FUNCTION {FREEZE_SCHEMA}.refuse()"
            ).format(name))

    connection.close()
    print("Supabase no longer accepts changes.", flush=True)


def unfreeze(url: str) -> None:
    connection = connect(url)

    with connection, connection.cursor() as cursor:
        cursor.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
        # The triggers depend on the function, so they go with it
        cursor.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (FREEZE_SCHEMA,))

        if cursor.fetchone():
            cursor.execute(f"DROP SCHEMA {FREEZE_SCHEMA} CASCADE")

    connection.close()
    print("Supabase accepts changes again.", flush=True)


# ---------------------------------------------------------
# The copy
# ---------------------------------------------------------

def exists(url: str, query: str, value: str) -> bool:
    connection = connect(url)

    with connection, connection.cursor() as cursor:
        cursor.execute(query, (value,))
        found = cursor.fetchone()[0]

    connection.close()
    return bool(found)


def is_live(target_url: str) -> bool:
    return exists(target_url, "SELECT to_regclass(%s) IS NOT NULL", f"{MARK_SCHEMA}.live_since")


def is_frozen(source_url: str) -> bool:
    return exists(source_url, "SELECT count(*) FROM pg_namespace WHERE nspname = %s", FREEZE_SCHEMA)


def refuse_live_target(url: str) -> None:
    if is_live(url):
        raise SystemExit("Cloud SQL is already the live database. Copying over it would erase real bookings, so nothing was done.")


def mark_live(url: str) -> None:
    connection = connect(url)

    with connection, connection.cursor() as cursor:
        cursor.execute(f"CREATE SCHEMA IF NOT EXISTS {MARK_SCHEMA}")
        cursor.execute(f"CREATE TABLE {MARK_SCHEMA}.live_since AS SELECT now() AS at")

    connection.close()


def run(command: list, what: str) -> str:
    result = subprocess.run(command, capture_output=True, text=True)

    if result.returncode != 0:
        # The command line carries passwords; only its output is shown
        raise SystemExit(f"{what} failed:\n{result.stderr.strip()[-3000:]}")

    return result.stdout


def wanted(entry: str) -> bool:
    """Which lines of the archive's contents list to restore."""
    # `public` is already there. Policies name Supabase's own roles, which
    # Cloud SQL doesn't have; the app owns its tables, so none apply to it.
    words = entry.split(";", 1)[-1].split()[2:]

    if words[:1] in (["SCHEMA"], ["POLICY"]) or words[:3] == ["COMMENT", "-", "SCHEMA"]:
        return False

    return not (words[:1] == ["TRIGGER"] and FREEZE_TRIGGER in words)


def copy(source_url: str, target_url: str) -> dict:
    for tool in ("pg_dump", "pg_restore"):
        if not shutil.which(tool):
            raise SystemExit(f"{tool} isn't installed (install the PostgreSQL client tools).")

    source = connect(source_url)
    source.set_session(isolation_level="REPEATABLE READ", readonly=True)

    with tempfile.TemporaryDirectory() as workdir:
        archive = str(Path(workdir) / "move.dump")
        listing = Path(workdir) / "contents.txt"

        with source.cursor() as cursor:
            # The counts and the dump see exactly the same moment
            cursor.execute("SELECT pg_export_snapshot()")
            snapshot = cursor.fetchone()[0]
            expected = contents(cursor)

            if not expected:
                raise SystemExit("The source has no tables. Is SOURCE_DATABASE_URL right?")

            print(f"Copying {len(expected)} tables, {sum(rows for rows, _ in expected.values())} rows...", flush=True)
            run(["pg_dump", "--format=custom", "--schema=public", "--no-owner", "--no-acl",
                 f"--snapshot={snapshot}", "--file", archive, source_url], "Reading Supabase")

        source.rollback()
        source.close()

        entries = run(["pg_restore", "--list", archive], "Reading the copy").splitlines()
        listing.write_text("\n".join(
            line for line in entries if line.strip() and not line.startswith(";") and wanted(line)
        ) + "\n", encoding="utf-8")

        target = connect(target_url)

        with target, target.cursor() as cursor:
            cursor.execute("DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public")

        target.close()

        run(["pg_restore", "--no-owner", "--no-acl", "--exit-on-error", "--single-transaction",
             "--use-list", str(listing), "--dbname", target_url, archive], "Writing to Cloud SQL")

    return expected


def verify(target_url: str, expected: dict) -> None:
    target = connect(target_url)

    with target, target.cursor() as cursor:
        actual = contents(cursor)

    target.close()

    wrong = []

    for table, (rows, digest) in expected.items():
        got_rows, got_digest = actual.get(table, (None, None))
        same = (got_rows, got_digest) == (rows, digest)
        print(f"  {'ok   ' if same else 'WRONG'} {rows:>7}  {table}")

        if not same:
            wrong.append(table)

    if wrong:
        raise SystemExit(f"These tables don't match the original: {', '.join(wrong)}")

    print(f"All {len(expected)} tables match the original.", flush=True)


def check_app_starts(target_url: str) -> None:
    """The backend's own start-up (its migrations included) against the copy."""
    env = {**os.environ, "DATABASE_URL": target_url, "GIGEZEE_NO_LIVE_SERVICES": "1"}

    for name in ("GIGEZEE_ENV", "SOURCE_DATABASE_URL", "TARGET_DATABASE_URL"):
        env.pop(name, None)

    result = subprocess.run([sys.executable, "-c", "import app.main"], cwd=BACKEND, env=env,
                            capture_output=True, text=True)

    if result.returncode != 0:
        raise SystemExit("The backend can't start on the new database:\n" + result.stderr[-3000:])

    print("The backend starts on the new database.")


def trial(source_url: str, target_url: str) -> None:
    refuse_live_target(target_url)
    verify(target_url, copy(source_url, target_url))
    check_app_starts(target_url)
    print("\nPractice copy complete. The app is still using Supabase.")


def final(source_url: str, target_url: str) -> None:
    # A second run after the first one worked, e.g. Cloud Shell lost its
    # connection before the API was switched: carry on from there
    if is_live(target_url) and is_frozen(source_url):
        print("Everything was already moved to Cloud SQL.")
        return

    refuse_live_target(target_url)

    try:
        freeze(source_url)
        verify(target_url, copy(source_url, target_url))
        mark_live(target_url)
    except BaseException:
        print("\nThe move didn't finish, so Supabase stays the live database.", flush=True)
        unfreeze(source_url)
        raise

    print("\nEverything is in Cloud SQL. Supabase is kept, unchanged, as a fallback.")


def main() -> None:
    action = sys.argv[1] if len(sys.argv) == 2 else ""

    if action not in ("trial", "final", "unfreeze"):
        raise SystemExit(__doc__)

    source_url = plain_url("SOURCE_DATABASE_URL")

    if action == "unfreeze":
        unfreeze(source_url)
        return

    target_url = plain_url("TARGET_DATABASE_URL")

    if urlparse(source_url).port == 6543:
        raise SystemExit("SOURCE_DATABASE_URL uses Supabase's transaction pooler (port 6543), which can't be "
                         "copied from. Use the session pooler: the same address with port 5432.")

    if same_database(source_url, target_url):
        raise SystemExit("The source and the target are the same database.")

    (trial if action == "trial" else final)(source_url, target_url)


if __name__ == "__main__":
    main()
