# Firebase Security Test Report — GigEzee

**Source:** `reports/SECURITY_REPORT.md`, `reports/DATABASE_TEST_REPORT.md`, `reports/security-2026-12-06/DATABASE_RLS_REPORT.md`, `reports/security-2026-12-06/SECURITY_TEST_REPORT.md`, `reports/security-2026-12-06/VULNERABILITY_REPORT.md`  
**Mode:** READ-ONLY — source inspection + emulator test results  
**Live Firebase rules:** NOT deployed (SA-08)

---

## 1. Firebase Project Overview

| Component | Purpose | Status |
|-----------|---------|--------|
| Project ID | `koodam-5c95e` | From deployment context |
| Authentication | Google sign-in + email/password | Configured; ID tokens verified by backend |
| Realtime Database | Live GPS, chat, orders, booking requests | Rules written, NOT deployed |
| Storage | KYC documents, job photos, chat videos | Rules written, NOT deployed |
| Emulators | Ports 9099 (auth), 9000 (database), 9199 (storage) | Available for testing |

---

## 2. Firebase Authentication

| Check | Result | Evidence |
|-------|--------|----------|
| ID token verification | Google keys, audience, issuer, expiry, RS256 | `routers/user.py`, `app/authz.py` |
| Staff email from signed token | Must be verified | `app/authz.py` |
| Sign-up role restriction | MEMBER or PARTNER only | `schemas/user.py` (BUG-07 fixed) |
| Sign-up name length | Trimmed to 100 chars | `schemas/user.py` (BUG-07 fixed) |
| Password reset screens | Same answer for unknown emails | `AppContext.jsx`, `AdminApp.jsx` |
| Email enumeration protection | **NOT VERIFIED** — Firebase console setting | SA-13 (Info, manual check) |
| Real sign-in flows against production | **BLOCKED** — needs production account | END_TO_END_TEST_REPORT §3 |

---

## 3. Firebase Realtime Database Rules (Written, Not Deployed)

### Rule Coverage

| Tree | Read | Write | Changed in Audit |
|------|------|-------|------------------|
| `orders/<id>` | Party (+ old-app rule) | Party; customer uid and partner can't change | No |
| `bookingRequests/<partner>/<id>` | Partner or customer who sent it | Same | No |
| `chats/<order>/messages/<id>` | Party | Add only; sender must be writer | **Yes** (SA-02) |
| `calls/<order>` | Party | Party | No |
| `liveLocations/<order>` | Party | Order's partner only | **Yes** (SA-01 — new) |
| `orderVerifications/<order>` | Party | ✗ (server only) | No |
| `partnerOwners/<partner>` | That partner | ✗ (server only) | No |
| `rulesConfig` | Any signed-in user | ✗ (console only) | No |
| Anything else | ✗ | ✗ | No |

### Old-App Rule (Legacy Clients)

Orders without `customerUid` (pre-2 Dec builds) remain open to any signed-in user while `rulesConfig/legacyClients` isn't `false`. Their chats and live GPS follow the same switch.

**SA-07 (High):** Old-app orders expose arrival/completion codes to the partner. Closes when `require_server_otp=1` AND `legacyClients=false` AND old builds retired.

---

## 4. Firebase Rules Test Results (Emulator)

| Group | Checks | Pass on Branch | Fail on `main` | What Failed on `main` |
|-------|--------|----------------|----------------|----------------------|
| Orders, requests, verifications, owners | 52 | 52 | 0 | – |
| Chat | 12 | 12 | 7 | Posting as other person, editing, deleting, wiping conversation, extra fields |
| Live GPS | 8 | 8 | 4 | Partner couldn't share GPS; customer couldn't follow; partner couldn't stop |
| Old-app orders: chat and GPS | 4 | 4 | 3 | Old-order messages not append-only; old-order GPS blocked; GPS/chat with switch off |
| Storage: job photos | 10 | 10 | 3 | Overwrite by second account; SVG accepted; folder listing |
| Storage: chat videos | 5 | 5 | 2 | Overwrite; folder listing |
| Storage: KYC documents, other paths | 3 | 3 | 0 | – |
| **Total** | **94** | **94** | **19** | |

**Firebase rules tests:** 94/94 pass on current branch rules; 19/94 fail on `main`'s rules (proving the fixes work).

---

## 5. Firebase Storage Rules (Written, Not Deployed)

| Folder | Read | Upload | Overwrite/Delete |
|--------|------|--------|------------------|
| `partnerDocuments/<uid>/` | Owner only | Owner only; image or PDF, < 5 MB | Owner |
| `repairPhotos/<order>/` | One file at a time, signed in | Signed in; JPEG/PNG/WebP, < 5 MB | ✗ Refused |
| `chatVideos/<order>/` | One file at a time, signed in | Signed in; video, < 50 MB | ✗ Refused |
| Anything else | ✗ | ✗ | ✗ |

**SA-03 (Medium, fixed):** Before the fix, any signed-in user could overwrite files, SVG was accepted, and folders could be listed. After fix: `allow get` only (no listing), `allow create` only when `resource == null` (no overwrite), photos limited to `image/(jpeg\|png\|webp)`.

---

## 6. Firebase-Specific Findings

| ID | Severity | Area | Finding | Status |
|----|----------|------|---------|--------|
| SA-01 | High | Firebase rules | Live GPS (`liveLocations`) had no rule; deploying old rules would block live tracking | Fixed (new rule added) |
| SA-02 | Medium | Firebase rules | Chat messages could be edited, deleted, or posted as other person | Fixed (append-only, sender validation) |
| SA-03 | Medium | Firebase Storage | Any signed-in user could overwrite job photos/chat videos; folders listable; SVG accepted | Fixed (create-only, type-limited, no listing) |
| SA-07 | High | Verification codes | Old-app orders keep arrival/completion codes in Firebase where partner can read them | **Manual** — requires `require_server_otp=1` + `legacyClients=false` + old builds retired |
| SA-08 | Medium | Deployment | Repository's Firebase rules not deployed; protections not live | **Manual** — deploy after backfill |

---

## 7. Firebase Data Consistency with Supabase

| Concern | Status |
|---------|--------|
| Firebase and Supabase data consistency | Not tested live — requires production access |
| `partnerOwners` link written by backend | `app/firebase_rtdb.link_partner_owner()` — backfill script available |
| Backfill script | `backend/scripts/backfill_partner_owners.py` (dry run + --apply) |
| Deployment order | Backend → backfill → release app → deploy Firebase rules (FINAL_QA_REPORT §6) |

---

## 8. Firebase Open Issues

| ID | Severity | Description |
|----|----------|-------------|
| SA-08 | Medium | Firebase rules not deployed to production |
| SA-07 | High | Old-app codes exposed until switches flipped |
| TC-FB-07 | — | Deployed rules vs repository rules not verified (needs service account against production) |
| Push notifications (FCM) | P2 | Not implemented (BUG-27) |
| Email enumeration protection | Info | Not verified in Firebase console (SA-13) |

---

## 9. Firebase Security Verdict

**Classification: RULES WRITTEN AND VERIFIED ON EMULATOR; NOT DEPLOYED TO PRODUCTION**

- 94 Firebase rules checks pass on emulators (database 76 + storage 18).
- Chat messages are append-only with sender validation (SA-02 fixed).
- Live GPS has proper rule with validation (SA-01 fixed).
- Storage prevents overwrites, limits file types, refuses listing (SA-03 fixed).
- **CRITICAL:** Rules exist only in repository — not deployed (SA-08).
- **CRITICAL:** Old-app verification codes exposed until `require_server_otp=1` and `legacyClients=false` (SA-07).
- Partner-owner backfill must run before Firebase rules deployment (order dependency).

**Blocker:** Deploy Firebase Database + Storage rules after running partner-owner backfill.
