# GigEzee – Security Configuration Guide

## Overview

This guide documents all security-related configuration options for the GigEzee platform, including Phase 1 and Phase 2 security enhancements.

---

## Environment Variables

### Required for All Environments

| Variable | Description | Example |
|----------|-------------|---------|
| `DATABASE_URL` | PostgreSQL connection string | `postgresql://user:pass@host:5432/db` |
| `GIGEZEE_SECRET_KEY` | 32+ char key for encryption/signing | `a1b2c3...` (min 32 chars) |
| `FIREBASE_PROJECT_ID` | Firebase project for auth | `gigezee-prod` |
| `SUPABASE_URL` | Supabase project URL | `https://xxx.supabase.co` |
| `SUPABASE_SERVICE_ROLE_KEY` | Service role key (server-only) | `eyJ...` |
| `RAZORPAY_KEY_ID` | Razorpay key ID | `rzp_live_...` or `rzp_test_...` |
| `RAZORPAY_KEY_SECRET` | Razorpay secret | `xxx` |
| `RAZORPAY_WEBHOOK_SECRET` | Webhook signature secret | `whsec_...` |

### Required for Production

| Variable | Description | Required |
|----------|-------------|----------|
| `GIGEZEE_ENV` | Must be `production` | Yes |
| `ALLOWED_ORIGINS` | Comma-separated HTTPS origins | Yes |
| `ANTHROPIC_API_KEY` | Claude API key for AI diagnosis | Yes |
| `AZURE_SPEECH_KEY` | Speech-to-text API key | If voice enabled |
| `SARVAM_API_KEY`, `GNANI_API_KEY` | Other speech-to-text services, tried if Azure has no key or fails | No |
| `TWILIO_AUTH_TOKEN` | Twilio webhook validation | If IVR enabled |
| `IVR_PUBLIC_URL` | Public backend URL for IVR | If IVR enabled |
| `FIREBASE_SERVICE_ACCOUNT` | Service account JSON (or file) | If phone booking enabled |

### Optional / Development

| Variable | Description | Default |
|----------|-------------|---------|
| `GIGEZEE_NO_LIVE_SERVICES` | Disable all external calls for tests | `0` |
| `GIGEZEE_FAKE_AI` | Use canned AI responses (dev only) | `0` |
| `GIGEZEE_LOG_LEVEL` | Log level (DEBUG/INFO/WARNING/ERROR) | `INFO` |
| `GIGEZEE_DB_POOL_SIZE` | DB connection pool size | `5` |
| `GIGEZEE_DB_MAX_OVERFLOW` | Pool overflow | `10` |
| `GIGEZEE_THREADS` | Worker thread count | `40` |

---

## Security Settings (Admin Portal)

Accessible via Admin Portal → Settings (requires `settings` permission):

### Job Verification Codes
| Setting | Default | Range | Description |
|---------|---------|-------|-------------|
| `otp_expiry_minutes` | 10 | 1-120 | Code lifetime |
| `otp_max_attempts` | 3 | 1-10 | Wrong tries before lock |
| `otp_max_issues_per_hour` | 6 | 1-30 | New codes per hour per booking |
| `require_server_otp` | 0 | 0/1 | Require backend codes for all bookings |

### Evidence
| Setting | Default | Range | Description |
|---------|---------|-------|-------------|
| `evidence_min_before` | 1 | 0-10 | Required before-service photos |
| `evidence_min_after` | 1 | 0-10 | Required after-service photos |
| `evidence_retention_days` | 365 | 30-3650 | Base retention (per-stage configurable) |

### Refunds & Payouts
| Setting | Default | Range | Description |
|---------|---------|-------|-------------|
| `refund_window_days` | 30 | 1-365 | Refund request window |
| `payout_approval_required` | 0 | 0/1 | Finance approval for withdrawals |
| `refund_second_approver` | 0 | 0/1 | Second finance admin for refunds |

### Trust & Abuse
| Setting | Default | Range | Description |
|---------|---------|-------|-------------|
| `require_verified_partner` | 0 | 0/1 | Only ID-verified partners bookable |
| `max_bookings_per_hour` | 10 | 1-100 | Per-customer booking rate limit |

### Admin Portal
| Setting | Default | Range | Description |
|---------|---------|-------|-------------|
| `admin_session_idle_minutes` | 30 | 5-240 | Auto-signout after idle |
| `admin_mfa_required` | 0 | 0-2 | **0=optional, 1=OWNER only, 2=ALL staff** |

### Notifications
| Setting | Default | Range | Description |
|---------|---------|-------|-------------|
| `sms_enabled` | 1 | 0/1 | Send SMS notifications |
| `email_enabled` | 1 | 0/1 | Send email notifications |

---

## Phase 2 Security Features Configuration

### 1. Database Explorer (A-2)
**No configuration required** - Hardcoded restrictions:
- Only OWNER role can access
- 30+ sensitive tables blocked automatically
- All access logged to audit trail

### 2. Payout Race Condition Prevention (C-6)
**No configuration required** - Built-in protections:
- Row-level locking on all transfers
- Idempotency keys: `{withdrawal_id}:{amount_paise}`
- Attempt tracking fields added to DB
- Migration 005 adds required columns

**To enable in production:**
```bash
# Run migration
cd backend && python migrations/005_payout_idempotency.py
```

### 3. Admin MFA (F-6)

#### Enforce MFA for All Staff
```bash
# In production environment
GIGEZEE_ADMIN_MFA_REQUIRED=2
# Or via admin portal: Settings → Admin Portal → Two-step verification = 2
```

#### MFA Levels
| Level | Value | Description |
|-------|-------|-------------|
| Optional | 0 | MFA available but not required |
| OWNER Only | 1 | Super Admins must use MFA |
| All Staff | 2 | **Recommended for production** - OWNER, ADMIN, FINANCE, OPERATIONS, SUPPORT, VIEWER |

#### Recovery Codes
- 10 codes generated per staff member
- Hashed with bcrypt
- One-time use
- Generate via: Admin Portal → Profile → Generate Recovery Codes
- Use at login: Enter 8-char code instead of TOTP

#### Account Recovery (Super Admin)
1. Go to Admin → Staff
2. Find staff member
3. Click "Reset MFA" (requires `staff` permission)
4. Staff member re-enrolls at next login

### 4. Evidence Retention (B-4)

#### Per-Stage Retention Policy
Configured via Admin Portal → Evidence → Retention Policy (OWNER only):

| Stage | Default | Recommended |
|-------|---------|-------------|
| Before Service | 365 days | 365-730 |
| During Service | 365 days | 365-730 |
| After Service | 365 days | 365-730 |
| Complaint | 730 days | 730-1095 |
| Admin Review | 730 days | 730-1095 |

**Base retention** controlled by `evidence_retention_days` setting (30-3650 days).

#### Automated Purge Scheduling
Configure via Admin Portal → Evidence → Purge Schedule (requires `settings` permission):

```json
{
  "enabled": true,
  "interval_hours": 24,
  "dry_run_default": true,
  "stage": null,
  "older_than_days": null
}
```

**Production deployment:** Add to crontab:
```bash
# Daily at 3 AM
0 3 * * * curl -X POST https://api.gigezee.in/admin/evidence/purge \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"dry_run": false}'
```

#### Manual Purge Options
```bash
# Dry run (safe)
curl -X POST https://api.gigezee.in/admin/evidence/purge \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"dry_run": true}'

# Purge only complaint evidence older than 2 years
curl -X POST https://api.gigezee.in/admin/evidence/purge \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"dry_run": false, "stage": "COMPLAINT", "older_than_days": 730}'

# Live purge all expired
curl -X POST https://api.gigezee.in/admin/evidence/purge \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"dry_run": false}'
```

---

## Network Security

### Android App
- `android:usesCleartextTraffic="false"` enforced
- Network Security Config: `res/xml/network_security_config.xml`
- Allowed domains: `api.gigezee.in`, `gigezee.in`, `koodam-api.onrender.com`
- Debug builds allow localhost/10.0.2.2

### Backend CORS
```python
# Production: Only ALLOWED_ORIGINS
# Development: localhost + ALLOWED_ORIGINS
ALLOWED_ORIGINS = [
    "https://gigezee.vercel.app",
    "https://admin.gigezee.in",
    # Add all production frontend URLs
]
```

### Supabase Storage
- Evidence bucket: `gigezee-evidence` (private)
- Profile photos bucket: `profile-photos` (public read, server write)
- All access via signed URLs (300s TTL)

---

## Monitoring & Alerting

### Security Events to Monitor
| Event Type | Severity | Action |
|------------|----------|--------|
| `admin.mfa_failed` | WARNING/CRITICAL | Investigate repeated failures |
| `admin.mfa_locked` | CRITICAL | Account locked, user needs Super Admin reset |
| `admin.mfa_recovery_used` | INFO | Normal recovery flow |
| `admin.mfa_recovery_failed` | WARNING | Invalid recovery code attempt |
| `admin.mfa_reset` | WARNING | Super Admin reset someone's MFA |
| `database.view.blocked` | WARNING | Attempted sensitive table access |
| `payment.amount_mismatch` | CRITICAL | Razorpay webhook amount mismatch |
| `webhook.signature_invalid` | WARNING | Forged webhook attempt |
| `evidence.purge` | INFO | Retention purge completed |

### Audit Trail
All security-relevant actions logged to `admin_audit_log`:
- Who (staff email, role, IP)
- What (action, target type/ID)
- When (timestamp)
- Details (before/after state)

---

## Deployment Checklist

### Pre-Production
- [ ] Run migration 005 on staging database
- [ ] Set `GIGEZEE_ENV=production`
- [ ] Set `ALLOWED_ORIGINS` to production URLs only
- [ ] Set `admin_mfa_required=2` in production
- [ ] Verify `ANTHROPIC_API_KEY` is set (FAKE_AI will fail if not)
- [ ] Configure evidence purge cron job
- [ ] Test MFA enrollment flow for all staff roles
- [ ] Verify Android app builds with network security config
- [ ] Load test concurrent payout scenarios
- [ ] Penetration test admin portal

### Post-Deployment
- [ ] Monitor security events for first 48 hours
- [ ] Verify audit trail completeness
- [ ] Confirm evidence purge runs on schedule
- [ ] Check MFA adoption rate across staff
- [ ] Review database explorer access logs

---

## Troubleshooting

### MFA Issues
| Problem | Solution |
|---------|----------|
| Staff locked out (5 failures) | Super Admin: Admin → Staff → Reset MFA |
| Lost authenticator app | Use recovery codes, then re-enroll |
| No recovery codes | Super Admin reset MFA, staff re-enrolls |
| Time sync issues | Server uses NTP; codes valid ±30 seconds |

### Payout Issues
| Problem | Solution |
|---------|----------|
| Duplicate transfer attempt | Idempotency key prevents; check attempt_count |
| Transfer stuck PROCESSING | `refresh_withdrawal` retries automatically |
| Job paid twice | `withdrawal_id` on BookingPayout prevents |

### Evidence Purge Issues
| Problem | Solution |
|---------|----------|
| Files not deleting | Check Supabase service role key, bucket permissions |
| Open cases not protected | Verify complaint/partner_complaint statuses |
| Purge failing silently | Check logs for `StorageError`, review audit trail |

---

## References

- [Phase 1 Security Remediation Report](./PHASE1_SECURITY_REMEDIATION_REPORT.md)
- [Phase 2 Security Remediation Report](./PHASE2_SECURITY_REMEDIATION_REPORT.md)
- [Security Test Results](./SECURITY_TEST_RESULTS.md)
- [Database Migration Guide](./DATABASE_MIGRATION_GUIDE.md)
- [Rollback Guide](./ROLLBACK_GUIDE.md)