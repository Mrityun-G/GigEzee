"""
Restore a GigEzee backup into an EMPTY database, then check it.

    # 1. A new, empty Postgres (a fresh Supabase project, or a local one)
    # 2. Create the schema there (the backend's own start-up migrations):
    python scripts/restore_database.py --target <url> --create-schema
    # 3. Load the backup and compare every table with the backup's counts:
    python scripts/restore_database.py --target <url> --file db_backups/gigezee_2026...json.gz.enc

Works with both backup formats from backup_database.py:
  *.json.gz[.enc]  rows per table; loaded in foreign-key order
  *.dump[.enc]     pg_dump archive; loaded with pg_restore
Encrypted files (.enc) need GIGEZEE_BACKUP_KEY.

Safety:
  - The target is never taken from DATABASE_URL: it must be given.
  - A target that isn't on this machine needs --confirm-host <its host>,
    typed out, so a restore can't land on production by accident.
  - It refuses a target that already has rows (--allow-nonempty to
    override, e.g. after --create-schema seeded the catalog and settings).
  - It never prints the connection string.

Exit code 0 only when every table has the row count the backup recorded.
"""

import argparse
import base64
import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import MetaData, create_engine, text  # noqa: E402

from scripts.backup_crypto import BackupKeyError, decrypt_file, load_key  # noqa: E402

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")

# Filled by the app at start-up (catalog, settings); they come from the
# backup instead, so they're emptied before loading when --allow-nonempty
SEEDED_TABLES = ("services", "app_config")

BATCH = 500


def host_of(url: str) -> str:
    return urlparse(url.replace("postgresql+psycopg2://", "postgresql://")).hostname or ""


def check_target(url: str, confirm_host: str) -> None:
    host = host_of(url)

    if host not in LOCAL_HOSTS and confirm_host != host:
        raise SystemExit(
            f"The target is on {host}, not this machine. If you really mean to restore there, "
            f"add --confirm-host {host}."
        )


def create_schema(url: str) -> None:
    """Runs the backend's own start-up (tables, migrations, RLS) against the target."""
    env = {**os.environ, "DATABASE_URL": url, "GIGEZEE_NO_LIVE_SERVICES": "1"}
    env.pop("GIGEZEE_ENV", None)
    result = subprocess.run([sys.executable, "-c", "import app.main"], cwd=Path(__file__).resolve().parent.parent,
                            env=env, capture_output=True, text=True)

    if result.returncode != 0:
        raise SystemExit("Creating the schema failed:\n" + result.stderr[-3000:])

    print("Schema created (tables, migrations, row level security).")


def plain_copy(path: Path, workdir: Path) -> Path:
    if not path.name.endswith(".enc"):
        return path

    try:
        key = load_key()
    except BackupKeyError as error:
        raise SystemExit(str(error))

    target = workdir / path.name[:-4]
    decrypt_file(path, target, key)
    print("Decrypted with GIGEZEE_BACKUP_KEY.")
    return target


def expected_counts(original: Path, data: dict = None) -> dict:
    if data and isinstance(data.get("__meta__"), dict):
        return data["__meta__"]["tables"]

    sidecar = original.with_name(original.name + ".counts.json")

    if sidecar.exists():
        return json.loads(sidecar.read_text())["tables"]

    raise SystemExit(f"No row counts for {original.name}: can't check the restore (missing {sidecar.name}).")


def foreign_key_order(connection, tables: list) -> list:
    """Parents before children, from the target's own foreign keys."""
    rows = connection.execute(text("""
        SELECT tc.relname, rc.relname FROM pg_constraint c
        JOIN pg_class tc ON tc.oid = c.conrelid JOIN pg_class rc ON rc.oid = c.confrelid
        JOIN pg_namespace n ON n.oid = tc.relnamespace
        WHERE c.contype = 'f' AND n.nspname = 'public'
    """)).all()
    needs = {table: set() for table in tables}

    for child, parent in rows:
        if child in needs and parent in needs and child != parent:
            needs[child].add(parent)

    ordered, placed = [], set()

    while needs:
        ready = sorted(table for table, parents in needs.items() if parents <= placed)

        if not ready:
            ready = sorted(needs)  # a cycle: load the rest as they come

        for table in ready:
            ordered.append(table)
            placed.add(table)
            needs.pop(table)

    return ordered


def decode(value):
    if isinstance(value, dict) and set(value) == {"$b64"}:
        return base64.b64decode(value["$b64"])
    return value


def target_counts(engine, tables) -> dict:
    with engine.connect() as connection:
        return {table: connection.execute(text(f'SELECT count(*) FROM public."{table}"')).scalar() for table in tables}


def restore_json(engine, path: Path, allow_nonempty: bool) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        data = json.load(handle)

    tables = [name for name in data if name != "__meta__"]
    metadata = MetaData()
    metadata.reflect(bind=engine, schema="public", only=None)
    known = {table.name: table for table in metadata.sorted_tables}
    missing = [name for name in tables if name not in known]

    if missing:
        raise SystemExit(f"The target has no tables {missing}: run --create-schema first.")

    with engine.begin() as connection:
        order = foreign_key_order(connection, tables)
        present = {table: connection.execute(text(f'SELECT count(*) FROM public."{table}"')).scalar() for table in tables}
        busy = {table: count for table, count in present.items() if count}

        if busy:
            if not allow_nonempty or any(table not in SEEDED_TABLES for table in busy):
                raise SystemExit(f"The target already has rows in {sorted(busy)}. Restore into an empty database.")

            for table in busy:
                connection.execute(text(f'DELETE FROM public."{table}"'))

        for table in order:
            rows = data[table]
            columns = {column.name for column in known[table].columns}

            for start in range(0, len(rows), BATCH):
                batch = [{key: decode(value) for key, value in row.items() if key in columns}
                         for row in rows[start:start + BATCH]]

                if batch:
                    connection.execute(known[table].insert(), batch)

            if rows:
                print(f"  {len(rows):>7}  {table}")

    return expected_counts(path, data)


def restore_dump(url: str, path: Path, original: Path) -> dict:
    pg_restore = shutil.which("pg_restore")

    if not pg_restore:
        raise SystemExit("pg_restore isn't installed (install the PostgreSQL client tools).")

    plain_url = url.replace("postgresql+psycopg2://", "postgresql://")
    result = subprocess.run([pg_restore, "--no-owner", "--no-acl", "--exit-on-error", "--dbname", plain_url, str(path)],
                            capture_output=True, text=True)

    if result.returncode != 0:
        raise SystemExit("pg_restore failed:\n" + result.stderr.strip()[-3000:])

    return expected_counts(original)


def main() -> None:
    parser = argparse.ArgumentParser(description="Restore a GigEzee backup into an empty database.")
    parser.add_argument("--target", required=True, help="the database to restore INTO (never taken from DATABASE_URL)")
    parser.add_argument("--file", help="the backup file")
    parser.add_argument("--create-schema", action="store_true", help="create the tables first, with the backend's migrations")
    parser.add_argument("--confirm-host", default="", help="required when the target isn't on this machine")
    parser.add_argument("--allow-nonempty", action="store_true",
                        help="replace the catalog and settings the schema step seeded")
    args = parser.parse_args()

    check_target(args.target, args.confirm_host)

    if args.create_schema:
        create_schema(args.target)

    if not args.file:
        return

    original = Path(args.file)
    engine = create_engine(args.target.replace("postgresql://", "postgresql+psycopg2://", 1)
                           if args.target.startswith("postgresql://") else args.target)
    started = time.monotonic()

    with tempfile.TemporaryDirectory() as workdir:
        path = plain_copy(original, Path(workdir))

        if path.name.endswith(".dump"):
            expected = restore_dump(args.target, path, original)
        else:
            expected = restore_json(engine, path, args.allow_nonempty)

    actual = target_counts(engine, list(expected))
    wrong = {table: (count, actual.get(table)) for table, count in expected.items() if actual.get(table) != count}

    print(f"\nRestored in {time.monotonic() - started:.1f} s. {len(expected)} tables, "
          f"{sum(expected.values())} rows expected, {sum(v or 0 for v in actual.values())} found.")

    if wrong:
        for table, (count, found) in sorted(wrong.items()):
            print(f"  MISMATCH {table}: backup {count}, restored {found}")
        raise SystemExit(1)

    print("Every table matches the backup's row counts.")


if __name__ == "__main__":
    main()
