# Repository Architecture Map — GigEzee

**Date:** QA pass 2 December 2026 / Security audit 6 December 2026  
**Branch:** `edge` (commit `21feeec257784f1568d9bd8cb8406cf8a8efba04`)  
**Mode:** READ-ONLY source inspection

---

## 1. Top-Level Repository Structure

| Path | Purpose |
|------|---------|
| `src/` | Customer & partner web frontend (React 18, Vite, Tailwind) |
| `src/admin/` | Admin portal frontend (separate Vite build) |
| `backend/` | FastAPI backend + migrations + scripts + tests |
| `admin-portal/` | Vercel deployment root for admin portal (dist only) |
| `android/` | Capacitor Android wrapper |
| `apks/` | Committed APK builds (tracked, public repo — SA-09) |
| `firebase/` | Realtime Database + Storage rules, rule tests |
| `tests/` | Frontend tests (Playwright e2e, booking logic, chunk reload) |
| `backend/tests/` | Backend Python test suites |
| `docs/` | Architecture, delivery, API, admin portal docs |
| `reports/` | QA, security, payment, database test reports |
| `tools/` | Build scripts (APK building) |
| `public/` | Static assets (images, service cards) |
| `package.json` | Frontend dependency manifest |
| `backend/requirements.txt` | Python dependency manifest |

---

## 2. System Components

### 2.1 Customer Frontend (Web)
- **Location:** `src/` (React 18 + Vite + Tailwind)
- **Entry:** `src/main.jsx`
- **Routes:** Landing, Login/Sign-up, Search, Booking, Profile, Settings, Billing, Chat, Live Tracking, Diagnose, Offline Mode
- **Build command:** `npm run build` (Vite)
- **Deploy:** Vercel (`koodam-app`), production `https://koodam-app.vercel.app`

### 2.2 Partner Frontend (Web)
- **Location:** `src/` — shares code with customer app via route (`/partner`)
- **Key screens:** PartnerDashboard, PartnerJobPanel (arrival, evidence, start, completion)
- **Deploy:** Same Vercel project, `/partner` route

### 2.3 Admin Frontend (Portal)
- **Location:** `src/admin/` (separate Vite config `vite.admin.config.js`)
- **Entry:** `src/admin/main.jsx`
- **Sections:** 18 sections (Dashboard, Bookings, Payments, Ledger, StaffAccess, SystemSettings, Evidence, Disputes, etc.)
- **Deploy:** Separate Vercel project `gigezee-admin-portal`, `https://gigezee-admin-portal.vercel.app`
- **Build:** `npm run build:admin`

### 2.4 FastAPI Backend
- **Location:** `backend/app/`
- **Entry:** `backend/app/main.py`
- **Framework:** FastAPI + SQLAlchemy 2.0 + uvicorn
- **Routes:** 210 total (193 authenticated, 17 public)
- **Routers (29):** user, partner, service, booking, payment, payouts, escalations, jobs, diagnosis, me, app_config, client_errors, speech, admin_core, admin_people, admin_ops, admin_money, admin_insight, admin_jobs, admin_evidence, admin_finance, admin_disputes, admin_dashboard, booking_sync, ivr, photo, review, emergency, service, partner_service
- **Deploy:** Render (`koodam-api`), `https://koodam-api.onrender.com` (free plan, spins down when idle)

### 2.5 Android Application
- **Location:** `android/` (Capacitor 8)
- **Wrapper:** WebView wrapping the React web app
- **Config:** `capacitor.config.json` (bundle ID `in.gigezee.app`)
- **Build:** `npm run apk`
- **Voice input:** Gnani Speech-to-Text (WebView has no SpeechRecognition)
- **Deploy:** APKs committed to `apks/` (public repo — SA-09)

### 2.6 Supabase (PostgreSQL + Storage)
- **40 public tables** + RLS on every table
- **Buckets:** `gigezee-evidence` (private), `profile-photos` (public read, insecure upload — BUG-12)
- **Anon key:** ships in browser bundle (public by design)
- **Backend:** connects as table owner (bypasses RLS)
- **Migrations:** `001`–`005` marketplace, `002` RLS, `002` storage policies, `003` marketplace, `004` integrity, `005` payout idempotency (pending)

### 2.7 Firebase (Auth + Realtime Database + Storage)
- **Project ID:** `koodam-5c95e` (from deployment context)
- **Auth:** Google sign-in + email/password (Firebase ID tokens)
- **Realtime Database:** 8 trees (orders, bookingRequests, chats, calls, liveLocations, orderVerifications, partnerOwners, rulesConfig)
- **Storage:** 3 folders (partnerDocuments, repairPhotos, chatVideos)
- **Rules:** Exist in repository, NOT deployed (SA-08)
- **Emulators:** Ports 9099 (auth), 9000 (database), 9199 (storage)

### 2.8 Payment Integration
- **Provider:** Razorpay (Checkout + Route + RazorpayX)
- **Modes:** Test keys (`rzp_test_`) currently; live keys pending
- **Webhook:** `POST /payments/webhook` (HMAC verified)
- **Ledger:** Append-only double-entry (`financial_ledger`, Postgres trigger)
- **Commission:** 10% platform, ₹20 trust fee, GST on approved parts

### 2.9 Notification Systems
- **SMS:** Twilio (India DLT required) — arrival/completion codes, payment updates, KYC status
- **Email:** SMTP (SendGrid/Postmark/AWS SES) — payment receipts, refunds, complaints, ID/police decisions
- **In-app:** `notifications` table + bell UI (partner notifications added Dec 7)
- **Push:** NOT implemented (FCM missing — BUG-27)

### 2.10 AI / ML Functionality
- **Provider:** Anthropic Claude (`claude-opus-5-5`)
- **Purpose:** Photo-based fault diagnosis/triage for household repairs
- **Fallback:** `GIGEZEE_FAKE_AI` canned responses (dev only)
- **Frontend:** `ai: ^7.1.1` SDK, `ANTHROPIC_API_KEY` (backend-only)
- **Status:** Unset in production → fake AI active

### 2.11 External Dependencies Summary

| Service | Purpose | Status |
|---------|---------|--------|
| Supabase | DB + auth + avatar storage | Configured, RLS on, storage policy pending |
| Firebase | Sign-in + live GPS + chat + KYC storage | Configured, rules NOT deployed |
| Razorpay | Customer payments + partner payouts | Test mode only |
| Twilio | SMS codes + IVR phone booking | Not configured (DLT needed) |
| SMTP | Email notifications | Not configured |
| Anthropic | AI diagnosis | Key unset → fake AI |
| Gnani | Android speech-to-text | Key unset |
| Sentry | Crash reporting (optional) | DSN unset |
| Vercel | Frontend hosting | Customer app + admin portal |
| Render | Backend hosting | Free tier, spins down |

---

## 3. Feature Inventory

| # | Feature | Frontend Location | Backend API | DB Tables | Auth Required | Authz Required | External Deps | Existing Tests | Status |
|---|---------|---|---|---|---|---|---|---|---|
| 1 | Customer signup/login | `src/screens/AuthScreen.jsx` | `routers/user.py` | `users` | Firebase ID token | MEMBER/PARTNER role | Firebase | `test_admin_dashboard.py`, e2e | PASS (API), BLOCKED (live Firebase) |
| 2 | Customer profile | `src/screens/ProfileScreen.jsx` | `routers/user.py` | `users` | Firebase ID token | Owner or `customers` perm | Firebase | sec suite | PASS |
| 3 | Address management | — | — | — | — | — | — | — | NOT IMPLEMENTED (TC-PROF-05) |
| 4 | Service discovery | `src/screens/SearchScreen.jsx` | `routers/service.py` | `services`, `partner_services` | None (public) | None | — | `test_booking_for.py` | PASS |
| 5 | Nearby partners | `src/screens/NearbyMapScreen.jsx` | `routers/partner.py` | `partners`, `partner_services` | None | None | Supabase | `test_nearby_partners.py` | PASS |
| 6 | Booking creation | `src/screens/BookingScreen.jsx` | `routers/booking.py`, `booking_sync.py` | `bookings`, `booking_details` | Firebase ID token | Customer/partner party | Firebase RTDB | `test_booking_for.py`, `test_marketplace.py` | PASS (API) |
| 7 | Booking for family | `src/screens/BookingScreen.jsx` | `routers/booking_sync.py` | `booking_recipients` | Firebase ID token | Customer | — | `test_booking_for.py` (38) | PASS |
| 8 | Problem photos | `src/components/CustomerCodePanel.jsx` | `routers/photo.py` | `photos`, `booking_extra_charges` | Firebase ID token | Booking party | Supabase | `test_photo.py` (24) | PASS |
| 9 | Verification codes (arrival/completion) | `src/components/CustomerCodePanel.jsx` | `app/otp.py`, `routers/booking_sync.py` | `orderVerifications` | Firebase ID token | Booking party | Firebase RTDB | `test_marketplace.py` (workflow 2,4) | PASS |
| 10 | Live GPS tracking | `src/screens/LiveTrackingScreen.jsx` | `app/firebase_rtdb.py` | `liveLocations` (RTDB) | Firebase ID token | Booking party | Firebase RTDB | Firebase rules tests | Rules NOT deployed |
| 11 | Chat | `src/components/ChatModal.jsx` | `app/firebase_rtdb.py` | `chats` (RTDB) | Firebase ID token | Booking party | Firebase RTDB | Firebase rules tests | Rules NOT deployed |
| 12 | Video calls | `src/components/VideoCall.jsx` | — | — | Firebase ID token | Booking party | TURN (optional) | Source only | NOT TESTED |
| 13 | AI diagnosis | `src/screens/DiagnoseScreen.jsx` | `routers/diagnosis.py`, `app/ai_diagnosis.py` | `diagnoses` | Firebase ID token | Booking party | Anthropic | `test_diagnosis.py` (27) | PASS (fake), Real NOT TESTED |
| 14 | Payment (customer) | `src/screens/PaymentScreen.jsx` | `routers/payment.py` | `payments`, `booking_details` | Firebase ID token | Booking party | Razorpay | `test_marketplace.py` (workflow 1) | PASS (fake), Live BLOCKED |
| 15 | Partner dashboard | `src/screens/PartnerDashboard.jsx` | `routers/partner.py` | `partners`, `partner_services` | Firebase ID token | Partner role | Firebase | sec suite | PASS (API) |
| 16 | Partner KYC | `src/screens/ProfileScreen.jsx` (partner) | `routers/partner.py` | `partner_documents` | Firebase ID token | Partner | Firebase Storage | `test_gst_and_id_check.py` (43) | PASS |
| 17 | Partner job management | `src/components/PartnerJobPanel.jsx` | `routers/jobs.py`, `app/lifecycle.py` | `bookings`, `booking_status_history` | Firebase ID token | Partner | Firebase RTDB | `test_marketplace.py` (workflow 2,3) | PASS |
| 18 | Partner earnings/payouts | `src/components/PartnerPayouts.jsx` | `routers/payouts.py` | `partner_withdrawals`, `booking_payouts` | Firebase ID token | Partner / Finance | RazorpayX | `test_marketplace.py` (workflow 5) | PASS (fake) |
| 19 | Admin login/session | `src/admin/AdminApp.jsx` | `routers/admin_core.py` | `admin_staff`, `admin_sessions` | Server session (`X-Admin-Session`) | Staff email allow-list | Firebase | `test_admin_dashboard.py` (186) | PASS |
| 20 | Admin MFA | `src/admin/mfa.jsx` | `backend/app/staff_mfa.py` | `staff_mfa` | Server session | OWNER/ALL staff | — | `test_hardening.py` | PASS |
| 21 | Admin dashboard | `src/admin/sections/Dashboard.jsx` | `routers/admin_dashboard.py` | All tables (counts) | Server session | Super Admin | — | `test_admin_dashboard.py` | PASS |
| 22 | Admin database explorer | `src/admin/sections/DatabaseExplorer.jsx` | `routers/admin_core.py` | All tables (blocked list) | Server session | OWNER only | — | `test_admin_dashboard.py` | PASS |
| 23 | Admin ledger | `src/admin/sections/Ledger.jsx` | `routers/admin_finance.py` | `financial_ledger` | Server session | Finance/Super Admin | — | `test_marketplace.py` | PASS |
| 24 | Admin refunds | `src/admin/sections/Refunds.jsx` | `routers/admin_finance.py` | `refunds` | Server session | Finance | — | `test_marketplace.py` | PASS |
| 25 | Admin payouts | `src/admin/sections/PartnerPayouts.jsx` | `routers/admin_money.py` | `partner_withdrawals` | Server session | Finance | RazorpayX | `test_marketplace.py` | PASS |
| 26 | Admin disputes | `src/admin/sections/Disputes.jsx` | `routers/admin_disputes.py` | `complaints`, `dispute_history` | Server session | Support/Finance | — | `test_marketplace.py` | PASS |
| 27 | Admin evidence | `src/admin/sections/ServiceEvidence.jsx` | `routers/admin_evidence.py` | `service_evidence` | Server session | OWNER | Supabase | `test_marketplace.py` | PASS |
| 28 | Admin audit log | `src/admin/sections/AuditLogs.jsx` | `app/audit.py` | `admin_audit_log` | Server session | OWNER/Viewer | — | `test_admin_dashboard.py` | PASS |
| 29 | Admin staff management | `src/admin/sections/StaffAccess.jsx` | `routers/admin_people.py` | `admin_staff` | Server session | Super Admin | — | `test_admin_dashboard.py` | PASS |
| 30 | Admin partner verification | `src/admin/sections/PartnerVerification.jsx` | `routers/admin_ops.py` | `partner_documents` | Server session | Super Admin | — | `test_admin_dashboard.py` | PASS |
| 31 | Add partner (staff) | `src/admin/sections/AddPartnerDialog.jsx` | `routers/admin_core.py` (`POST /admin/partners`) | `partners`, `users` | Server session | `partners` permission | Firebase (sign-in) | e2e Scenario I | PASS |
| 32 | Phone booking (IVR) | `src/screens/OfflineModeScreen.jsx` | `app/ivr/phone_bookings.py`, `routers/ivr.py` | `bookings` (source=phone) | None (server-only) | Server | Twilio | Source reviewed | NOT TESTED (no credentials) |
| 33 | Push notifications | — | — | `notifications` | Firebase ID token | User | FCM (missing) | — | NOT IMPLEMENTED (BUG-27) |
| 34 | Referrals | — | — | — | — | — | — | — | NOT IMPLEMENTED |
| 35 | Discounts/coupons | — | `app/tax.py` | `booking_details` (discount column) | — | — | — | — | NOT IMPLEMENTED |
| 36 | Evidence retention purge | `src/admin/sections/` | `app/evidence_store.py` | `service_evidence` | Server session | OWNER | Supabase | `test_marketplace.py` | Button only, no schedule |
| 37 | Android app (Capacitor) | `android/` | — | — | Firebase ID token | — | Capacitor, Gnani | Source inspected | Device build NOT TESTED |

---

## 4. Data Flow Summary

```
Customer/Partner App (React) 
    │
    ├── Firebase Auth (sign-in) ──→ Firebase ID Token
    │
    ├── FastAPI Backend (REST) ────→ Supabase Postgres (owner bypasses RLS)
    │                                  ├─ anon key (browser): RLS blocks all reads
    │                                  └─ service_role key (backend): full access
    │
    ├── Firebase Realtime Database ──→ liveLocations, chats, orders, bookingRequests
    │                                      (rules: customer/partner party only)
    │
    ├── Firebase Storage ─────────────→ repairPhotos, chatVideos, partnerDocuments
    │                                      (rules: append-only, type-limited)
    │
    ├── Razorpay Checkout ───────────→ payments, financial_ledger (append-only)
    │
    └── Supabase Storage ───────────→ profile-photos (public read, insecure write — BUG-12)
```

---

## 5. Security Boundaries

| Boundary | Protection | Status |
|----------|-----------|--------|
| Supabase REST API (anon key) | RLS on all 40 tables, grants revoked | On (live verified 2 Dec) |
| Supabase Storage `profile-photos` | Bucket policy (insecure upload allowed) | **NOT SECURED** (BUG-12) |
| Supabase Storage `gigezee-evidence` | Private, signed links | Secured |
| Firebase Realtime Database | `firebase/database.rules.json` | Written, NOT deployed |
| Firebase Storage | `firebase/storage.rules` | Written, NOT deployed |
| FastAPI routes | Firebase ID token / server session / permissions | 193 of 210 protected |
| Razorpay webhook | HMAC signature verification | Implemented |
| Twilio webhook | Twilio signature verification | Implemented (untested) |
| Admin MFA | TOTP + recovery codes (bcrypt) | Implemented, optional |
| Secrets in bundle | Only public Firebase/Supabase/Razorpay key IDs | Verified (0 secrets in 220 commits) |

---

## 6. Known Architectural Gaps

| Gap | Impact | Report Reference |
|-----|--------|------------------|
| No address book model | Customers type address per booking | TC-PROF-05 |
| Floating-point money in original tables | Precision risk on legacy columns | BUG-22 |
| No push notifications (FCM) | Updates only while app open | BUG-27 |
| No discounts/coupons logic | Column exists, no implementation | TC-PAY-15 |
| No scheduled evidence retention purge | Manual button only | BUG-17 context |
| Rate limiter is per-process | No Redis for multi-worker scaling | GO-LIVE.md "Still open" |
| Bundle 1.4 MB (365 KB gzip) | Slow first load on weak connections | GO-LIVE.md "Still open" |
| Old APKs in public repo | Old builds use insecure code paths | SA-09 |
| Firebase rules not deployed | Protections not live | SA-08 |
| `profile-photos` public upload | Anyone can upload any file | BUG-12 / SEC-18 |
