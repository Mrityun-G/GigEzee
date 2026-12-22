# GigEzee marketplace upgrade: architecture and plan

This document is Phase 1 (inspection) and Phase 2 (architecture) of the
marketplace upgrade. It records what the code actually does today, what
the brief asks for that is missing, and how each gap is closed without
breaking what works.

## 1. What exists today

### Stack as built (differs from the brief in two places)

| Layer | Brief says | Code actually uses |
|---|---|---|
| Sign-in | Supabase Auth | **Firebase Authentication** (Google and email/password). The backend verifies Firebase ID tokens in `backend/app/auth.py`. Supabase is used only as Postgres and for file storage. |
| Live booking state | Supabase | **Firebase Realtime Database** (`orders/<id>`). Devices drive the job; each change is mirrored into Postgres through `POST /bookings/sync`. |
| Database | Supabase Postgres | Supabase Postgres through SQLAlchemy. Tables are created by `create_all` and idempotent `ALTER`s at startup (`backend/app/main.py`). |
| Payments | Razorpay | Razorpay Orders, Route (partner transfers) and RazorpayX (withdrawals). |

The upgrade keeps Firebase sign-in, so Google login, sign-up and existing
accounts are untouched.

### Already production-grade (reused, not rebuilt)

- **Staff access.** `admin_staff` roles, server-side permission checks on
  every `/admin` endpoint, verified-email requirement, `admin_audit_log`.
- **Payment verification.** `POST /payments/verify` checks the Razorpay
  signature, re-reads the payment from Razorpay, compares amount and
  currency, captures authorized payments, and refuses to re-mark a paid
  bill. The app cannot mark a booking paid through sync.
- **Commission.** `platform_commission_percent` and `trust_fee` are admin
  settings; the split is stored on each paid booking.
- **Partner money.** Route linked accounts, per-job `booking_payouts`,
  partner withdrawals paid by RazorpayX or by staff with a UTR.
- **Partner verification.** Aadhaar/PAN/Voter ID and police certificate
  review, verify/reject/deactivate/reactivate, strikes and suspensions.
- **Complaints.** Customer complaint per booking, partner reply window,
  admin uphold/dismiss with penalties.
- **Admin dashboard** at `/admin` with 18 sections, CSV/Excel reports,
  database explorer, audit trail.

### Gaps found against the brief

| Area | Gap | Severity |
|---|---|---|
| OTP | Arrival and completion codes are generated in the browser and stored **in plain text** on the Firebase order. Every signed-in user can read any order (see the known gap in `firebase/database.rules.json`), so a partner can read the arrival code. Verification runs on the partner's device. No attempt limit, no audit. | Critical |
| Admin portal | Served from the customer app's domain at `/admin`. No server-side session, so logout does not end a session and a stolen token works until it expires. No Operations role. | High |
| Payments | No Razorpay webhook, no transaction table, failed payments are not recorded, no idempotent ledger, no refunds. | High |
| Evidence | Only one "repair" photo and part photos, stored as database blobs served publicly by ID. No before/during-service evidence, no review workflow, no retention. | High |
| Bookings | No status history, no reason-logged manual changes, no disputed/refunded states. | Medium |
| Complaints | Customers only, one category list, no assignment, no dispute history. | Medium |
| Customers | No suspend/restore. | Medium |
| Notifications | In-app only, no SMS/email, no delivery log. | Medium |

## 2. Target architecture

```
 Customer app ─┐                      ┌─ Supabase Postgres (records, ledger)
 Partner app ──┼─ Firebase sign-in ──▶│
 Admin portal ─┘   (ID token)         │  FastAPI backend (Render)
  (own domain,                        │   - verifies tokens, roles, sessions
   own session)                       │   - owns OTP, payments, ledger,
                                      │     evidence, refunds, disputes
 Firebase RTDB (live job relay) ◀─────┤   - writes OTP transitions to the
                                      │     live order with a service account
 Supabase Storage (private bucket) ◀──┤
 Razorpay (orders, webhooks, refunds,─┤
   Route, RazorpayX)                  │
 Twilio SMS / SMTP email ◀────────────┘
```

### 2.1 Admin portal

- Built separately (`npm run build:admin`) into `admin-portal/dist` and
  deployed as its own Vercel project with `admin-portal/vercel.json`.
  The `/admin` page in the customer app keeps working until that project
  is live, then can be dropped from the main build.
- **Server-side sessions** (`admin_sessions`). `POST /admin/session`
  returns a random token; only its SHA-256 hash is stored. Every admin
  endpoint needs the token in `X-Admin-Session` as well as the Firebase
  token. Sessions expire after an idle period (a setting) and an absolute
  12 hours. Logout revokes the session; a Super Admin can revoke anyone's.
- **Roles.** Owner is shown as Super Admin. New role: Operations Admin.
  Finance Admin and Support Admin keep their current rights plus the new
  permissions listed below. Role permissions can be adjusted by a Super
  Admin within guard rails (staff management stays owner-only).

New permissions: `evidence`, `verification_override`, `refunds`,
`customers`, `ledger`.

### 2.2 Three-stage job verification

- Bookings made by the updated app carry `otpMode: "server"`. Bookings
  from older app versions and phone (IVR) bookings keep the old flow until
  the `require_server_otp` setting is switched on.
- Codes are 6 digits from `secrets`, stored only as
  `HMAC-SHA256(pepper, booking:stage:salt:code)`, never in Firebase,
  never in logs. Each code expires (setting), allows a limited number of
  wrong tries (setting), and is consumed on success. Issuing is
  rate-limited per booking and stage.
- **Arrival.** Partner taps "I have arrived": the backend issues a code
  and sends it by SMS to the customer's registered phone (when SMS is
  configured). The customer app can also fetch a fresh code for its own
  screen. Partner enters the code; the backend verifies it, writes
  `verified/arrivalAt` to the live order and records the partner.
- **Start.** The partner must upload the required before-service
  evidence before the backend lets the job start (`currentStep` 4).
- **Completion.** Partner uploads after-service evidence and completion
  notes, taps "Request completion": a separate code goes to the customer.
  Partner enters it; the backend marks the booking Completed and payment
  opens.
- Every issue and attempt is in `verification_attempts`. Admins with
  `verification_override` can complete a stuck stage with a reason, which
  is recorded as an override, never as a code match.
- The backend also writes each verified step to `orderVerifications/<order>`
  in Firebase, which no device can write. Firebase rules stop a device from
  moving a server-code order to `currentStep` 4 or 5 unless the matching
  time is there, and from removing or changing the order's `otpMode`.
  These rules are tested on the Firebase emulator (`npm run test:rules`).

### 2.3 Evidence

- Private bucket: Google Cloud Storage when `GCS_EVIDENCE_BUCKET` is set,
  otherwise Supabase Storage bucket `gigezee-evidence`. Each row records
  where its own file is. Paths
  `<booking-id>/<stage>/<evidence-id>.<ext>`. Uploads go through the
  backend, which never overwrites, and the browser holds no storage key.
  On Google, videos over 25 MB go to a holding folder through a signed link
  for that one file, and the backend checks them before they count. Viewing uses 5-minute signed URLs issued
  after an access check.
- With neither configured (local development and tests) files are
  kept in an `evidence_blobs` table and served through short-lived,
  HMAC-signed backend links. Same API either way.
- `service_evidence` keeps metadata, a SHA-256 of the file, optional
  location, stage, category, review status and `retain_until`. There is
  no delete endpoint for partners or customers. Retention purge is a
  Super Admin action that skips anything under dispute or investigation.

### 2.4 Money

- `payments`: one row per payment attempt (Razorpay order, payment id,
  method, amounts, status, failure reason, refund status). Unique on
  Razorpay order and payment ids.
- `payment_webhook_events`: every webhook, signature-checked, unique on
  Razorpay's event id so a replay is ignored.
- `financial_ledger`: double-entry journal lines with a unique
  `entry_ref` per line, so posting the same event twice is a no-op. A
  Postgres trigger refuses `UPDATE` and `DELETE`; corrections are new
  adjusting entries.

| Event | Debit | Credit |
|---|---|---|
| Online payment captured | Gateway | Commission, Trust fee, GST payable, Partner payable |
| Cash payment (partner holds cash) | Partner payable | Commission, Trust fee, GST payable |
| Route transfer or withdrawal paid | Partner payable | Gateway |
| Transfer or payout reversed | Gateway | Partner payable |
| Refund processed | Refunds | Gateway |
| Refund recovered from partner | Partner payable | Refunds |
| Manual adjustment | as entered, with reason | |

- `refunds`: request, approve, Razorpay refund with our reference as
  receipt, status from API or webhook. Cash refunds are recorded with a
  manual reference.
- Payout approval: with `payout_approval_required` on, withdrawals wait
  for a Finance Admin to approve before RazorpayX is called.

Funds are never described as escrow. GigEzee collects the payment as the
platform and pays the partner's share out through Route or RazorpayX.

### 2.5 Bookings, complaints, customers

- `booking_status_history` records every lifecycle change with source
  (device sync, OTP, payment, admin, system), actor and reason.
- Lifecycle shown to staff: Pending, Partner Accepted, Partner Rejected,
  Partner Arrived, Service In Progress, Completion Requested, Completed,
  Cancelled, Disputed, Refunded. It is stored on `booking_details` so it
  can be filtered.
- Manual status changes need `bookings` permission and a reason.
- Customer complaints gain a category from the brief's list, an
  assignee, a priority and resolution notes. Partner complaints have their
  own table (`partner_complaints`), so the existing reply window and
  penalties for customer complaints are untouched. `dispute_history` keeps
  every step of both. A booking under investigation
  (`booking_service_reports.under_investigation`) is held out of partner
  payouts.
- Customers can be suspended and restored with a reason. A suspended
  account can still sign in and read its data but cannot change anything.

### 2.6 Notifications

`app/messaging.py` sends SMS through Twilio and email through SMTP when
configured and switched on in settings, and records every delivery in
`notification_deliveries` with a masked destination. OTP messages store
the template name only, never the text.

## 3. Database changes

All changes are additive. No existing column is dropped or retyped. The
only existing rows the migration writes are `complaints.category` (set
from each complaint's reason) and one `app_config` row that appends six
new complaint reasons once.

New tables (14): `admin_sessions`, `booking_status_history`,
`booking_verifications`, `verification_attempts`,
`booking_service_reports`, `service_evidence`, `evidence_blobs`,
`payments`, `payment_webhook_events`, `financial_ledger`, `refunds`,
`partner_complaints`, `dispute_history`, `notification_deliveries`.

New columns: `users.account_status`, `users.suspended_at`,
`users.suspension_reason`, `users.suspended_by`;
`booking_details.lifecycle_status`, `booking_details.verification_mode`;
`complaints.category`, `complaints.priority`, `complaints.assigned_to`,
`complaints.resolution_notes`; `partners.review_started_at`,
`partners.review_started_by`.

Database-level safeguards: CHECK constraints on every status, money and
stage column; a partial unique index so a stage can be verified only
once; unique Razorpay order, payment and refund ids; unique ledger line
references; an append-only trigger on `financial_ledger`; row level
security on with the browser roles' grants revoked on every new table.

The SQL is in `backend/migrations/003_marketplace.sql`. The backend also
applies it at startup, the same way it already applies its `ALTER`s.

How the brief's suggested tables map to the schema:

| Brief | Table |
|---|---|
| profiles, customers | `users` |
| partners, partner_documents | `partners`, `partner_documents` |
| partner_bank_accounts | `partner_payout_accounts` (last 4 digits only) |
| services, service_categories | `services` (category column) |
| bookings, booking_assignments | `bookings`, `booking_details` |
| partner_payouts | `booking_payouts`, `partner_withdrawals` |
| reviews | `reviews` |
| admin_users, admin_roles, admin_permissions | `admin_staff` plus role matrix in `app/authz.py` and the `role_permissions` setting |
| admin_activity_logs | `admin_audit_log` |
| platform_settings | `app_config` |

## 4. Phases

1. Inspect (done, this document).
2. Architecture (this document).
3. Admin portal build, sessions, roles.
4. Customer, partner, booking and payment management.
5. Arrival and completion OTP.
6. Evidence storage and review.
7. Ledger, refunds, payouts.
8. Complaints, disputes, audit.
9. Dashboard, reports, exports.
10. Tests and deployment notes.
