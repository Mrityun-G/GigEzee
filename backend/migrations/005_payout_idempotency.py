"""
Add idempotency and retry protection fields to payout tables.

This migration adds fields to track payout attempts and prevent duplicate processing:
- partner_withdrawals: attempt_count, last_attempt_at, idempotency_key
- booking_payouts: transfer_attempt_count, last_transfer_attempt_at

Run from the backend folder: python migrations/005_payout_idempotency.py
Safe to run more than once. It changes no data.
"""

import sys
from pathlib import Path

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import engine  # noqa: E402


TABLES_TO_UPDATE = [
    (
        "partner_withdrawals",
        [
            "attempt_count INTEGER NOT NULL DEFAULT 0",
            "last_attempt_at TIMESTAMP",
            "idempotency_key VARCHAR(100)",
        ]
    ),
    (
        "booking_payouts",
        [
            "transfer_attempt_count INTEGER NOT NULL DEFAULT 0",
            "last_transfer_attempt_at TIMESTAMP",
        ]
    ),
]


def column_exists(connection, table: str, column: str) -> bool:
    result = connection.execute(text(f"""
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = '{table}' AND column_name = '{column}'
    """))
    return result.scalar() is not None


def main(dry_run: bool = False) -> None:
    with engine.begin() as connection:
        for table, columns in TABLES_TO_UPDATE:
            # Check if table exists
            result = connection.execute(text(f"""
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = '{table}'
            """))
            if not result.scalar():
                print(f"Table {table} does not exist, skipping")
                continue

            for col_def in columns:
                col_name = col_def.split()[0]
                if column_exists(connection, table, col_name):
                    print(f"Column {table}.{col_name} already exists")
                else:
                    print(f"Adding column {table}.{col_name}")
                    if not dry_run:
                        connection.execute(text(f'ALTER TABLE public."{table}" ADD COLUMN {col_def}'))

        # Create index on idempotency_key for fast lookups
        if not dry_run:
            try:
                connection.execute(text('''
                    CREATE INDEX IF NOT EXISTS ix_partner_withdrawals_idempotency_key
                    ON partner_withdrawals (idempotency_key)
                '''))
                print("Created index on partner_withdrawals.idempotency_key")
            except Exception as e:
                print(f"Index creation skipped: {e}")

        # Add unique constraint on idempotency_key if not exists
        if not dry_run:
            try:
                connection.execute(text('''
                    DO $$ BEGIN
                        IF NOT EXISTS (
                            SELECT 1 FROM pg_constraint
                            WHERE conname = 'uq_partner_withdrawals_idempotency_key'
                        ) THEN
                            ALTER TABLE partner_withdrawals
                            ADD CONSTRAINT uq_partner_withdrawals_idempotency_key
                            UNIQUE (idempotency_key);
                        END IF;
                    END $$;
                '''))
                print("Added unique constraint on partner_withdrawals.idempotency_key")
            except Exception as e:
                print(f"Unique constraint creation skipped: {e}")

    print("\nDone. Migration applied successfully.")


if __name__ == "__main__":
    main(dry_run="--dry-run" in sys.argv)