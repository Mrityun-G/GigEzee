# GigEzee – Database Migration Guide (Phase 2)

## Overview

This guide covers the database migrations required for Phase 2 security enhancements, specifically the payout idempotency fields.

---

## Migration 005: Payout Idempotency

### Purpose
Adds fields to track payout attempts and prevent duplicate processing:
- `partner_withdrawals.attempt_count` - Tracks RazorpayX payout attempts
- `partner_withdrawals.last_attempt_at` - Timestamp of last attempt
- `partner_withdrawals.idempotency_key` - Unique key for idempotency
- `booking_payouts.transfer_attempt_count` - Tracks Route transfer attempts
- `booking_payouts.last_transfer_attempt_at` - Timestamp of last transfer attempt

### Files
- **Migration script**: `backend/migrations/005_payout_idempotency.py`
- **Model changes**: `backend/app/models/payout.py`

### SQL Equivalent
```sql
-- partner_withdrawals table
ALTER TABLE partner_withdrawals
  ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 0,
  ADD COLUMN last_attempt_at TIMESTAMP,
  ADD COLUMN idempotency_key VARCHAR(100);

CREATE INDEX IF NOT EXISTS ix_partner_withdrawals_idempotency_key
  ON partner_withdrawals (idempotency_key);

ALTER TABLE partner_withdrawals
  ADD CONSTRAINT uq_partner_withdrawals_idempotency_key
  UNIQUE (idempotency_key);

-- booking_payouts table
ALTER TABLE booking_payouts
  ADD COLUMN transfer_attempt_count INTEGER NOT NULL DEFAULT 0,
  ADD COLUMN last_transfer_attempt_at TIMESTAMP;
```

---

## Pre-Migration Checklist

### 1. Backup Database
```bash
# Using pg_dump
pg_dump -h <host> -U <user> -d <database> > backup_pre_migration_005_$(date +%Y%m%d_%H%M%S).sql

# Or using Supabase dashboard: Database → Backups → Create backup
```

### 2. Verify Current Schema
```sql
-- Check current columns
SELECT column_name, data_type, is_nullable, column_default
FROM information_schema.columns
WHERE table_name IN ('partner_withdrawals', 'booking_payouts')
ORDER BY table_name, ordinal_position;
```

### 3. Check for Existing Data Conflicts
```sql
-- Ensure no duplicate idempotency keys exist (should be empty)
SELECT idempotency_key, COUNT(*)
FROM partner_withdrawals
WHERE idempotency_key IS NOT NULL
GROUP BY idempotency_key
HAVING COUNT(*) > 1;
```

---

## Running the Migration

### Option 1: Python Script (Recommended)
```bash
cd backend

# Dry run first
python migrations/005_payout_idempotency.py --dry-run

# Apply migration
python migrations/005_payout_idempotency.py
```

### Option 2: Direct SQL (Production)
```sql
-- Run in transaction
BEGIN;

-- partner_withdrawals
ALTER TABLE partner_withdrawals
  ADD COLUMN IF NOT EXISTS attempt_count INTEGER NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS last_attempt_at TIMESTAMP,
  ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(100);

-- booking_payouts
ALTER TABLE booking_payouts
  ADD COLUMN IF NOT EXISTS transfer_attempt_count INTEGER NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS last_transfer_attempt_at TIMESTAMP;

-- Index
CREATE INDEX IF NOT EXISTS ix_partner_withdrawals_idempotency_key
  ON partner_withdrawals (idempotency_key);

-- Unique constraint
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

COMMIT;
```

### Option 3: Supabase Dashboard
1. Go to Database → SQL Editor
2. Paste the SQL from Option 2
3. Run

---

## Post-Migration Verification

### 1. Verify Columns Exist
```sql
SELECT table_name, column_name, data_type, is_nullable, column_default
FROM information_schema.columns
WHERE table_name IN ('partner_withdrawals', 'booking_payouts')
  AND column_name IN (
    'attempt_count', 'last_attempt_at', 'idempotency_key',
    'transfer_attempt_count', 'last_transfer_attempt_at'
  )
ORDER BY table_name, column_name;
```

### 2. Verify Index and Constraint
```sql
-- Index
SELECT indexname, indexdef
FROM pg_indexes
WHERE tablename = 'partner_withdrawals'
  AND indexname = 'ix_partner_withdrawals_idempotency_key';

-- Unique constraint
SELECT conname, contype
FROM pg_constraint
WHERE conname = 'uq_partner_withdrawals_idempotency_key';
```

### 3. Test Application Integration
```bash
# Run tests
cd backend
python -m pytest tests/test_diagnosis.py -v
# or run full test suite
python -m pytest tests/ -v -k "not firebase"
```

---

## Rollback Procedure

### If Migration Fails or Causes Issues

#### Option 1: Python Script (if tables not yet used)
```bash
# The migration is idempotent and safe to re-run
# For full rollback, use SQL:
```

#### Option 2: SQL Rollback
```sql
BEGIN;

-- Drop unique constraint first
ALTER TABLE partner_withdrawals
DROP CONSTRAINT IF EXISTS uq_partner_withdrawals_idempotency_key;

-- Drop index
DROP INDEX IF EXISTS ix_partner_withdrawals_idempotency_key;

-- Drop columns
ALTER TABLE partner_withdrawals
DROP COLUMN IF EXISTS attempt_count,
DROP COLUMN IF EXISTS last_attempt_at,
DROP COLUMN IF EXISTS idempotency_key;

ALTER TABLE booking_payouts
DROP COLUMN IF EXISTS transfer_attempt_count,
DROP COLUMN IF EXISTS last_transfer_attempt_at;

COMMIT;
```

#### Option 3: Restore from Backup
```bash
# Restore from pg_dump backup
psql -h <host> -U <user> -d <database> < backup_pre_migration_005_*.sql
```

---

## Migration History

| Version | Description | Date | Status |
|---------|-------------|------|--------|
| 001 | Normalize schema | 2024-10-02 | Applied |
| 002 | Row Level Security | 2024-12-06 | Applied |
| 002 | Storage Policies | 2024-12-06 | Applied |
| 003 | Marketplace tables | 2024-12-06 | Applied |
| 004 | Integrity constraints | 2024-12-06 | Applied |
| 005 | **Payout Idempotency** | **2025-12-12** | **Pending** |

---

## Troubleshooting

### Migration Fails: "relation does not exist"
- Table names are case-sensitive in PostgreSQL
- Ensure tables are named `partner_withdrawals` and `booking_payouts` (lowercase)

### Migration Fails: "duplicate key value violates unique constraint"
- Existing data has duplicate idempotency_key values
- Resolve duplicates before applying constraint:
```sql
-- Find duplicates
SELECT idempotency_key, COUNT(*)
FROM partner_withdrawals
WHERE idempotency_key IS NOT NULL
GROUP BY idempotency_key
HAVING COUNT(*) > 1;

-- Resolve by setting to NULL or unique values
UPDATE partner_withdrawals
SET idempotency_key = NULL
WHERE id IN (/* duplicate IDs */);
```

### Migration Fails: "column already exists"
- Migration is idempotent (uses IF NOT EXISTS)
- Safe to re-run after manual column creation

### Application Errors After Migration
- Restart backend to reload SQLAlchemy models
- Check that `attempt_count` defaults to 0 in new records

---

## Related Documentation

- [Phase 2 Security Remediation Report](./PHASE2_SECURITY_REMEDIATION_REPORT.md)
- [Security Configuration Guide](./SECURITY_CONFIGURATION_GUIDE.md)
- [Rollback Guide](./ROLLBACK_GUIDE.md)
- [Security Test Results](./SECURITY_TEST_RESULTS.md)