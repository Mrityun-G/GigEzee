# Database / RLS Security Test Report — GigEzee

**Source:** `reports/DATABASE_TEST_REPORT.md`, `reports/SECURITY_REPORT.md`, `reports/security-2026-12-06/DATABASE_RLS_REPORT.md`, `reports/security-2026-12-06/VULNERABILITY_REPORT.md`  
**Mode:** READ-ONLY — source inspection + read-only live probes + automated migration tests  
**Destructive SQL:** NOT executed (per safety rules)

---

## 1. Database Overview

| Store | Tables/Buckets | Protection |
|-------|---------------|------------|
| Supabase Postgres | 40 public tables (38 app tables + `print_job_files` unknown table) | RLS on ALL tables, no policies, browser grants revoked |
| Supabase Storage | `gigezee-evidence` (private), `profile-photos` (public read) | Evidence: service role only; profile-photos: **insecure upload policy** |
| Firebase Realtime Database | 8 trees (orders, bookingRequests, chats, calls, liveLocations, orderVerifications, partnerOwners, rulesConfig) | `firebase/database.rules.json` (written, NOT deployed) |
| Firebase Storage | 3 folders (partnerDocuments, repairPhotos, chatVideos) | `firebase/storage.rules` (written, NOT deployed) |

---

## 2. Supabase Postgres RLS

### RLS Coverage (verified 2 Dec, read-only)

| Check | Result |
|-------|--------|
| RLS on every table | **PASS** — all 39 tables |
| Anon key reads through REST API | **PASS** — 0 rows visible on all tables |
| Anon key lists storage | **PASS** — nothing returned |
| Browser role grants revoked | **PASS** — `anon` and `authenticated` revoked |
| `SECURITY DEFINER` functions | **PASS** — none |
| Function `search_path` pinned | **PASS** — `gigezee_ledger_is_append_only()` has `SET search_path = ''` |
| Ledger append-only trigger | **PASS** — refuses `UPDATE` and `DELETE` |
| SQL injection | **PASS** — all queries via SQLAlchemy or bound parameters |

### Migration Tests on Real Postgres (local)

| Test | Result |
|------|--------|
| `test_marketplace.py` on Postgres with migrations 003+004 | **192/192 PASS** |
| Migration 004 with duplicate review present | No index created; both rows kept (safe) |
| Migration 004 run twice | Index created once; second review refused |
| Backend start on empty database with Supabase roles | **PASS** — RLS on all 38 tables; anon selects from none |
| Unique guards present | `uq_booking_extra_charge`, `uq_booking_verifications_done`, `uq_escalation_booking_source`, `uq_partner_complaint_booking`, `uq_partner_document_type`, `uq_reviews_booking_id` |

### Role and Permission Tests

| Rule | Result |
|------|--------|
| Customer A can't read Customer B's records | **PASS** (API sweep) |
| Partner A can't read Partner B's jobs | **PASS** (API sweep + Firebase rules) |
| Partner can't change money records | **PASS** — payment state only set by Razorpay verification |
| Customer can't reach admin data | **PASS** (sweep + browser) |
| Unauthorized user can't read private evidence | **PASS** |
| Staff see only what their role allows | **PASS** (Viewer sweep + marketplace role tests) |
| RLS never disabled | **PASS** — only turned on |

---

## 3. Live Database Read-Only Probes (2 Dec 2026)

| Check | Result | Severity |
|-------|--------|----------|
| Tables: 39 public tables | 38 app tables + `print_job_files` (unknown, 0 rows) | INFO |
| RLS on all 39 tables | **PASS** | — |
| Anon REST reads all tables | **PASS** — 0 rows visible | — |
| Anon storage list | **PASS** — nothing returned | — |
| `pg_policies`: `Allow profile photo uploads` | **FAIL** — anon INSERT into `profile-photos` bucket | **P1 (BUG-12 / SEC-18)** |
| Marketplace migration applied | **PASS** — 14 tables, trigger, 30 CHECK constraints, 59 FKs, 137 indexes | — |
| `financial_ledger` rows | **0** — while 43 paid bookings exist | **P2 (BUG-17)** |
| `lifecycle_status` | **Empty** on all 117 bookings | **P3 (BUG-17)** |
| Paid bookings with commission split | **PASS** — 43/43 add up | — |
| Bookings without booking_details | **PASS** — 0 | — |
| Duplicate extra-part rows | **PASS** — 0 | — |
| Duplicate payouts per booking | **PASS** — 0 | — |
| Ratings outside 1–5; negative amounts | **PASS** — 0 | — |
| Open bookings >7 days | **FAIL** — 40 (11 PENDING, 19 ACCEPTED, 10 IN_PROGRESS) | **P2 (BUG-16)** |
| Partner rows on MEMBER accounts | **FAIL** — 3 | **P3 (BUG-21)** |
| Withdrawals | 3 PAID, 1 FAILED, 1 REJECTED | INFO |

---

## 4. Live Data Integrity Issues

| ID | Severity | Description |
|----|----------|-------------|
| BUG-12 | P1 | `profile-photos` bucket allows anonymous INSERT of any file — SQL fix ready, NOT applied |
| BUG-16 | P2 | 40 live bookings open >7 days; no server-side expiry; blocks account deletion |
| BUG-17 | P2 | Live ledger empty (43 paid bookings unposted); lifecycle status empty on all 117 |
| BUG-21 | P3 | 3 partner rows belong to MEMBER accounts |
| BUG-22 | P3 | Money in original tables is floating-point (`double precision`) |

---

## 5. Storage Security

| Bucket | Access | Policy Status |
|--------|--------|---------------|
| `gigezee-evidence` | Private; service role only; signed links expire in minutes | **SECURED** |
| `profile-photos` | Public read; **anon INSERT allowed** | **INSECURE** (BUG-12) — fix in `002_storage_policies.sql` not applied |

---

## 6. Firebase Realtime Database Rules (Not Deployed)

| Tree | Read | Write | Changed in Audit |
|------|------|-------|------------------|
| `orders/<id>` | Party (+ old-app rule) | Party; customer uid and partner can't change | No |
| `bookingRequests/<partner>/<id>` | Partner or customer who sent it | Same | No |
| `chats/<order>/messages/<id>` | Party | Add only; sender must be writer | **Yes** (SA-02) |
| `calls/<order>` | Party | Party | No |
| `liveLocations/<order>` | Party | Order's partner only | **Yes** (SA-01 — new rule) |
| `orderVerifications/<order>` | Party | ✗ (server only) | No |
| `partnerOwners/<partner>` | That partner | ✗ (server only) | No |
| `rulesConfig` | Any signed-in user | ✗ (console only) | No |
| Anything else | ✗ | ✗ | No |

**Rules status:** Written and verified on emulator (94 checks pass), but **NOT deployed** to production (SA-08).

**Old-app rule:** Orders without `customerUid` (pre-2 Dec builds) remain open to any signed-in user while `rulesConfig/legacyClients` isn't `false`.

---

## 7. Database RLS Open Issues

| ID | Severity | Description | Status |
|----|----------|-------------|--------|
| BUG-12 | P1 | Public upload into `profile-photos` bucket | SQL fix ready, NOT applied |
| BUG-16 | P2 | No server-side expiry for stale bookings | Open — product decision |
| BUG-17 | P2 | Live ledger and lifecycle not backfilled | Open — manual admin step |
| BUG-21 | P3 | 3 partner rows on MEMBER accounts | Open — review in portal |
| BUG-22 | P3 | Floating-point money in original tables | Open — planned migration |
| SA-06 | Info | Ledger trigger `search_path` | Fixed (`SET search_path = ''`) |

---

## 8. Database Security Verdict

**Classification: RLS ARCHITECTURE SOUND; LIVE STORAGE POLICY NOT APPLIED; RULES NOT DEPLOYED**

- RLS is correctly implemented on all Supabase tables; browser roles cannot read data.
- Append-only ledger trigger verified.
- Migration tests pass on real Postgres (192/192).
- **Critical gap:** `profile-photos` bucket allows anonymous uploads (BUG-12) — SQL fix written but not applied.
- **Critical gap:** Firebase Realtime Database + Storage rules written but not deployed (SA-08).
- **Data integrity gaps:** 40 stale bookings, empty ledger, empty lifecycle status, 3 mismatched partner rows.

**Blocker:** Run `002_storage_policies.sql` in Supabase SQL Editor as Project Owner, then deploy Firebase rules.
