"""
Add recovery code columns to staff_mfa table.

These columns were added to the SQLAlchemy model but the table was already
created in production before they existed. This migration safely adds them.

Run from the backend folder:  python migrations/006_staff_mfa_recovery_codes.py
Safe to run more than once. It changes no data.
"""

import sys
from pathlib import Path

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import engine  # noqa: E402


def column_exists(connection, table: str, column: str) -> bool:
    result = connection.execute(text(f"""
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = '{table}' AND column_name = '{column}'
    """))
    return result.scalar() is not None


def main(dry_run: bool = False) -> None:
    with engine.begin() as connection:
        # Check if table exists
        result = connection.execute(text("""
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = 'staff_mfa'
        """))
        if not result.scalar():
            print("Table staff_mfa does not exist, skipping")
            return

        # Column definitions matching the SQLAlchemy model
        columns_to_add = [
            ("recovery_codes_hash", "VARCHAR", True, None),
            ("recovery_codes_generated_at", "TIMESTAMP", True, None),
        ]

        for col_name, col_type, nullable, default in columns_to_add:
            if column_exists(connection, "staff_mfa", col_name):
                print(f"Column staff_mfa.{col_name} already exists")
            else:
                null_str = "NULL" if nullable else "NOT NULL"
                default_str = f" DEFAULT {default}" if default is not None else ""
                sql = f'ALTER TABLE public."staff_mfa" ADD COLUMN {col_name} {col_type} {null_str}{default_str}'
                print(f"Adding column staff_mfa.{col_name} ({col_type} {null_str}{default_str})")
                if not dry_run:
                    connection.execute(text(sql))

    print("\nDone. Migration applied successfully.")


if __name__ == "__main__":
    main(dry_run="--dry-run" in sys.argv)