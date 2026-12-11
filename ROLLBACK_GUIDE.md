# GigEzee – Phase 2 Rollback Guide

## Overview

This guide provides step-by-step rollback procedures for all Phase 2 security changes. Use only if issues arise in production that cannot be resolved by forward fixes.

---

## Rollback Priority Order

If rolling back multiple changes, follow this order:
1. **Evidence Retention** (least risky)
2. **Admin MFA** (moderate risk - staff may be locked out)
3. **Payout Race Condition** (high risk - financial data)
4. **Database Explorer** (low risk - access control)

---

## 1. Evidence Retention (B-4)

### Files to Revert
- `backend/app/routers/admin_evidence.py`

### Rollback Steps
```bash
# 1. Revert to original purge_expired function
# Original function signature:
# def purge_expired(data: PurgeInput, admin: User = Depends(require_permission("staff")), db: Session = Depends(get_db)):
#     ...
#     (simple dry_run + basic purge logic without stage/age filters)

# 2. Remove new endpoints:
# - GET /admin/evidence/retention/policy
# - POST /admin/evidence/retention/policy
# - POST /admin/evidence/purge/schedule
# - GET /admin/evidence/purge/schedule

# 3. Remove imports:
# - timedelta import (if not used elsewhere)
# - logger import (if not used elsewhere)
```

### Manual Rollback (if needed)
```python
# Restore original purge_expired (from git history):
# git show HEAD:backend/app/routers/admin_evidence.py > /tmp/original.py
# Copy the original purge_expired function back
```

### Verification
- ✅ `/admin/evidence/purge` works with only `dry_run` parameter
- ✅ No retention policy endpoints
- ✅ No scheduled purge endpoints

---

## 2. Admin MFA (F-6)

### Files to Revert
- `backend/app/staff_mfa.py`
- `backend/app/models/security.py`
- `backend/app/routers/admin_core.py`

### Rollback Steps

#### A. Staff MFA Module
```python
# In staff_mfa.py, revert required_for():
def required_for(role: Optional[str]) -> bool:
    level = int(setting("admin_mfa_required"))
    return level >= EVERYONE or (level >= OWNERS and role == "OWNER")

# Remove recovery code functions:
# - generate_recovery_codes()
# - verify_recovery_code()
# - has_recovery_codes()

# Remove constants:
# - RECOVERY_CODE_COUNT
# - RECOVERY_CODE_LENGTH
# - RECOVERY_CODE_CHARS
```

#### B. Security Model
```python
# In models/security.py, revert StaffMfa:
class StaffMfa(Base):
    ...
    # Remove these fields:
    # recovery_codes_hash = Column(String, nullable=True)
    # recovery_codes_generated_at = Column(DateTime, nullable=True)
```

#### C. Admin Core Router
```python
# In admin_core.py:
# 1. Revert start_session() MFA check to original:
#    if staff_mfa.is_enabled(...):
#        staff_mfa.verify(db, lowered, data.mfa_code if data else None)

# 2. Remove endpoints:
# - POST /admin/mfa/recovery/generate
# - POST /admin/mfa/recovery/verify
# - GET /admin/mfa/recovery/status

# 3. Remove imports if unused
```

### Database Rollback (if migration applied)
```sql
-- Remove recovery code columns
ALTER TABLE staff_mfa
DROP COLUMN IF EXISTS recovery_codes_hash,
DROP COLUMN IF EXISTS recovery_codes_generated_at;
```

### Verification
- ✅ MFA optional for non-OWNER at level 1
- ✅ MFA required only for OWNER at level 1
- ✅ No recovery code endpoints
- ✅ Login works with TOTP only

---

## 3. Payout Race Condition (C-6)

### Files to Revert
- `backend/app/routers/payouts.py`
- `backend/app/models/payout.py`

### Rollback Steps

#### A. Payouts Router
```python
# In transfer_job():
# 1. Remove attempt tracking:
#    # payout.transfer_attempt_count = ...
#    # payout.last_transfer_attempt_at = ...

# 2. Remove SENT status before Razorpay call:
#    # payout.status = SENT
#    # payout.sent_at = ...
#    # payout.error = None
#    # db.commit()

# 3. Change with_for_update(nowait=True) back to with_for_update()

# 4. On error, DON'T clear withdrawal_id and razorpay_transfer_id

# In send_route_withdrawal():
# 1. Remove detail_locked re-query and state check

# In send_payout():
# 1. Remove attempt_count increment
# 2. Change idempotency_key back to str(withdrawal.id)
```

#### B. Payout Model
```python
# In models/payout.py, revert PartnerWithdrawal:
# Remove:
# attempt_count = Column(Integer, nullable=False, default=0)
# last_attempt_at = Column(DateTime, nullable=True)
# idempotency_key = Column(String(100), nullable=True, unique=True)

# Revert BookingPayout:
# Remove:
# transfer_attempt_count = Column(Integer, nullable=False, default=0)
# last_transfer_attempt_at = Column(DateTime, nullable=True)
```

#### C. Import
```python
# Remove Integer import if no longer used
# from sqlalchemy import Column, String, Float, DateTime, ForeignKey, Integer
# →
# from sqlalchemy import Column, String, Float, DateTime, ForeignKey
```

### Database Rollback (if migration applied)
```bash
# Run migration rollback
cd backend
python migrations/005_payout_idempotency.py --dry-run  # Verify

# Or use SQL:
BEGIN;
ALTER TABLE partner_withdrawals
DROP CONSTRAINT IF EXISTS uq_partner_withdrawals_idempotency_key;
DROP INDEX IF EXISTS ix_partner_withdrawals_idempotency_key;
DROP COLUMN IF EXISTS attempt_count;
DROP COLUMN IF EXISTS last_attempt_at;
DROP COLUMN IF EXISTS idempotency_key;

ALTER TABLE booking_payouts
DROP COLUMN IF EXISTS transfer_attempt_count;
DROP COLUMN IF EXISTS last_transfer_attempt_at;
COMMIT;
```

### Verification
- ✅ Concurrent withdrawal requests still blocked by existing lock
- ✅ Transfers work without attempt tracking
- ✅ Idempotency key is withdrawal ID only
- ✅ No unique constraint violations

---

## 4. Database Explorer (A-2)

### Files to Revert
- `backend/app/routers/admin_insight.py`

### Rollback Steps
```python
# In database_tables():
# Remove OWNER role check:
# from app.authz import staff_role, OWNER
# if staff_role(admin) != OWNER:
#     raise HTTPException(...)

# Remove audit.record() call for list_tables

# In database_rows():
# Remove OWNER role check
# Remove SENSITIVE_TABLES blocklist check
# Remove audit.record() call for view
# Revert to original audit message format
```

### Verification
- ✅ ADMIN, FINANCE, OPERATIONS, SUPPORT can access database explorer
- ✅ All tables visible (no blocklist)
- ⚠️ **Warning**: Sensitive data exposed to more roles

---

## Complete Rollback (All Phase 2 Changes)

### Quick Rollback via Git
```bash
# Revert all Phase 2 changes (keeps Phase 1)
git checkout HEAD -- \
  backend/app/routers/admin_insight.py \
  backend/app/routers/payouts.py \
  backend/app/models/payout.py \
  backend/app/staff_mfa.py \
  backend/app/models/security.py \
  backend/app/routers/admin_core.py \
  backend/app/routers/admin_evidence.py \
  backend/app/authz.py \
  backend/app/config.py \
  backend/app/routers/diagnosis.py \
  backend/app/routers/partner.py

# Remove new migration file
rm backend/migrations/005_payout_idempotency.py

# Remove new Android config
rm android/app/src/main/res/xml/network_security_config.xml

# Restore AndroidManifest.xml
git checkout HEAD -- android/app/src/main/AndroidManifest.xml
```

### Post-Rollback Verification
```bash
# Run tests to ensure no regressions
cd backend
python -m pytest tests/test_diagnosis.py -v
# Should pass (Phase 1 fixes preserved)

# Check Phase 1 fixes still in place:
# 1. Diagnosis photo auth (diagnosis.py)
# 2. FAKE_AI guard (config.py)
# 3. Android cleartext false (AndroidManifest.xml)
# 4. KYC docs restricted (partner.py + authz.py)
```

---

## Emergency Rollback Checklist

If production issues occur:

| Time | Action | Responsible |
|------|--------|-------------|
| T+0min | Identify which change caused issue | On-call engineer |
| T+5min | Run targeted rollback for that change | On-call engineer |
| T+10min | Verify fix with smoke tests | On-call engineer |
| T+15min | Monitor error rates | On-call engineer |
| T+30min | Full rollback if needed | Team lead |
| T+60min | Post-incident review | Team |

---

## Contacts

| Role | Contact |
|------|---------|
| On-call Engineer | [See PagerDuty] |
| Team Lead | [See Slack] |
| Database Admin | [See Runbook] |
| Security Team | security@gigezee.in |

---

## Related Documentation

- [Phase 2 Security Remediation Report](./PHASE2_SECURITY_REMEDIATION_REPORT.md)
- [Database Migration Guide](./DATABASE_MIGRATION_GUIDE.md)
- [Security Configuration Guide](./SECURITY_CONFIGURATION_GUIDE.md)
- [Security Test Results](./SECURITY_TEST_RESULTS.md)