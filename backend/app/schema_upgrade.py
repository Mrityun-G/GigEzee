"""
Bringing the database up to date at startup.

The original tables are created by SQLAlchemy as before. The marketplace
tables are created by migrations/003_marketplace.sql, which also carries
the CHECK constraints, the ledger's append-only trigger, row level
security and the private evidence bucket - things the models don't
describe. The file is idempotent, so running it on every start is safe.

Order: original tables first (the new ones reference them), then the SQL,
then create_all once more for anything still missing.
"""

import logging
from pathlib import Path

from sqlalchemy.engine import Engine

from app.database import Base

logger = logging.getLogger(__name__)

MIGRATION = Path(__file__).resolve().parent.parent / "migrations" / "003_marketplace.sql"

# Applied after 003, in the same transaction: unique guards that are only
# added once the data allows them (see the file)
INTEGRITY = Path(__file__).resolve().parent.parent / "migrations" / "004_integrity.sql"

NEW_TABLES = {
    "admin_sessions", "booking_verifications", "verification_attempts",
    "booking_service_reports", "booking_status_history", "service_evidence",
    "evidence_blobs", "payments", "payment_webhook_events", "refunds",
    "financial_ledger", "partner_complaints", "dispute_history",
    "notification_deliveries",
}


def create_original_tables(engine: Engine) -> None:
    Base.metadata.create_all(
        bind=engine,
        tables=[table for table in Base.metadata.sorted_tables if table.name not in NEW_TABLES],
    )


def apply_marketplace_migration(engine: Engine) -> None:
    if engine.dialect.name != "postgresql":
        Base.metadata.create_all(bind=engine)
        return

    sql = MIGRATION.read_text(encoding="utf-8") + "\n" + INTEGRITY.read_text(encoding="utf-8")

    # Straight to the driver with no parameters at all: the file uses
    # format('%I') inside its $$ blocks, which any parameter handling would
    # try to fill in. One transaction, so a failure leaves nothing half done.
    connection = engine.raw_connection()

    try:
        cursor = connection.cursor()
        cursor.execute(sql)
        cursor.close()
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    Base.metadata.create_all(bind=engine)
    logger.info("Marketplace schema is up to date")
