# GigEzee final QA report

QA pass of 2 December 2026, on branch `qa/full-test-pass`, made from `marketplace-admin-portal` at `971bfe6`. All changes are uncommitted. Nothing was pushed, deployed or written to a production service.

**Verdict: not production-ready yet.** No critical (P0) defect remains open in the code. But:
- one P1 security fix has to be applied by hand in Supabase (BUG-12);
- the Firebase fix needs an ordered rollout;
- the real-service checks for sign-in, payments, SMS and storage are still blocked.

## 1. Summary of the 123 test cases (`TEST_CASES.md`)

| | Count |
|---|---|
| Total tests | 123 |
| Passed | 90 |
| Failed | 5 |
| Blocked | 7 |
| Partial | 5 |
| Not implemented | 6 |
| Not tested | 10 |

**Before the fixes:** 27 of the 94 cases that could run at baseline failed. They include both P0 money and access bugs.

**Behind the cases:**

| Suite | Result |
|---|---|
| `npm test`, 12 steps | 646 checks plus the production build, all passing |
| Postgres run of the marketplace suite | 192/192 |
| Firebase rules (`npm run test:rules`) | 54/54 |
| Playwright (`npm run test:e2e`) | 12/12 |
| Migration checks on Postgres | 4/4 |
| Live probes | read-only |

**Failed (5):**
- live public upload policy (BUG-12, P1; SQL ready);
- live ledger not backfilled (BUG-17, P2);
- live lifecycle status not backfilled (BUG-17, P3);
- 3 partner rows on MEMBER accounts (BUG-21, P3);
- admin search by booking UUID (BUG-18, P3).

**Blocked (7):** real Firebase sign-in flows; signed-in customer and partner screens; avatar upload; Twilio SMS; Razorpay checkout, webhook, refund and payout end to end; real staff sign-in on the deployed portal; search screens with a sign-in.

## 2. Bugs (`BUG_REPORT.md`)

| | Found | Fixed | Fix ready | Open |
|---|---|---|---|---|
| **Critical** (P0) | 2 | 2 | 0 | 0 |
| **Major** (P1) | 7 | 5 | 1 | 1 (BUG-15, product decision) |
| **Important** (P2) | 10 | 6 | 0 | 4 |
| **Minor** (P3, P4) | 9 | 2 | 0 | 7 |
| **Total** | 28 | 15 | 1 | 12 |

**Critical (P0), fixed:**
- BUG-01: anyone with an order id could rewrite someone's booking.
- BUG-02: the customer's phone decided the bill.

**Major (P1):**
- Firebase booking data was open to every signed-in user (BUG-04, fixed).
- Stored XSS through photo links (BUG-10, fixed).
- A fresh database came up without RLS (BUG-20, fixed).
- Partners could rate their own jobs, and duplicate reviews were made (BUG-03, fixed; 10 live duplicates to clear).
- The evidence camera button didn't capture on Android Chrome (BUG-28, fixed; check on a phone).
- Live public upload policy (BUG-12, SQL ready).
- Unverified partners can take bookings (BUG-15, open).

**Security vulnerabilities:** see `SECURITY_REPORT.md`. 16 of the 27 issues are security or integrity findings:
- 13 fixed;
- 1 ready to apply (BUG-12);
- 2 open (BUG-23 audit IP; BUG-24 photos served without sign-in, by design).

**Performance:**
- Backend: start-up 6.7 s on an empty database; simple reads 6–16 ms locally.
- App start-up bundle: about 1 MB uncompressed (`firebase` 407 kB, `main` 379 kB, `supabase` 226 kB). Supabase is needed only for Google sign-in (BUG-25).
- The map (298 kB) and the admin portal (124 kB) load on demand.
- No load test: there is no isolated environment.

## 3. What changed

**Backend**
| File | Change |
|---|---|
| `routers/booking_sync.py` | Party check against the stored booking; catalog price floor; server-side total; extra-part rules; customer-only ratings; row locks; order id on bills |
| `routers/payment.py` | Unchanged: it already charges `booking.total_amount`, which the server now controls |
| `routers/photo.py` | Parties only; bytes checked; `nosniff` |
| `routers/user.py`, `schemas/user.py` | Profile edits need the `customers` permission; role and lengths validated; partner link written and cleared |
| `routers/partner.py` | Phone number rule; partner link on profile load |
| `routers/diagnosis.py` | Parties only |
| `routers/review.py` | Booking lock |
| `ivr/phone_bookings.py`, `ivr/flow.py` | Phone ratings recorded by the server; phone orders marked |
| `rate_limit.py` | Address-based counting on `/client-errors`; `GIGEZEE_TRUSTED_PROXY_HOPS` |
| `firebase_rtdb.py` | `partnerOwners` link |
| `config.py`, `razorpay_client.py`, `supabase_storage.py`, `messaging.py` | `GIGEZEE_NO_LIVE_SERVICES` |
| `main.py` | No driver errors returned |
| `schema_upgrade.py`, `migrations/004_integrity.sql` (new) | Unique reviews once clean; RLS and revoked browser grants on every table |
| `migrations/002_storage_policies.sql` | Drops the live anon upload policy |
| `scripts/backfill_partner_owners.py` (new) | Fills `partnerOwners` for existing partners |

**App**
| File | Change |
|---|---|
| `lib/repairPhoto.js`, `RepairBill.jsx`, `LiveTrackingScreen.jsx` | Safe photo links |
| `context/AppContext.jsx` | `customerUid` on new orders |
| `ComplaintPanel.jsx`, `PartnerJobPanel.jsx` | Complaint photo and video upload, the pending item |

**Firebase:** `database.rules.json` (party-only access, legacy switch, link validation); `rules.test.cjs` (35 new checks).

**Tests and tooling:**
- `backend/tests/test_security_regressions.py` (new, 53 checks);
- three older suites now book at the catalog price, with their assertions unchanged;
- `tests/run-all.mjs` can't reach live services;
- `backend/tests/dev_admin_demo.py` gains a customer mode and a port setting;
- Playwright: `playwright.config.mjs`, `tests/e2e/`, `npm run test:e2e`.

## 4. Acceptance criteria (brief, Part 20)

| # | Criterion | Status |
|---|---|---|
| 1 | Customer authentication works | BLOCKED: backend side passes; the real Firebase flow was not run |
| 2 | Partner authentication works | BLOCKED (same) |
| 3 | Booking creation works | PASS at API level, with the price floor; UI blocked |
| 4 | Partner acceptance works | PASS at API level and in the Firebase rules; UI blocked |
| 5 | Verification codes are secure | PASS |
| 6 | Photo evidence stored securely | PASS on the database fallback; the real private bucket is BLOCKED |
| 7 | Customer payment verification | PASS with fake Razorpay; test-mode end-to-end BLOCKED |
| 8 | Commission correct | PASS |
| 9 | Partner payout workflow | PASS with fakes; RazorpayX BLOCKED |
| 10 | Admin authorization | PASS |
| 11 | Admin can inspect evidence and transactions | PASS |
| 12 | Database permissions correct | PASS in code and on a fresh database; **live: BUG-12 still to apply** |
| 13 | Firebase notifications work | NOT IMPLEMENTED: no push notifications |
| 14 | No unresolved critical security issue | No P0 open. One P1 waits on a manual SQL step (BUG-12). |
| 15 | Critical E2E workflows pass | PARTIAL: API workflows pass; signed-in browser journeys blocked |
| 16 | Production build succeeds | PASS |
| 17 | Backend tests pass | PASS (646 checks) |
| 18 | No regression of working features | PASS: every existing suite passes; three suites' test data moved to catalog prices |

## 5. Manual configuration remaining

1. **Supabase SQL editor:** run `backend/migrations/002_storage_policies.sql` (BUG-12).
2. **Supabase:** decide on, and if agreed run, the duplicate-review cleanup in `DATABASE_TEST_REPORT.md` §5.
3. **Render:** deploy this branch's backend. Optionally set `GIGEZEE_TRUSTED_PROXY_HOPS` (default 1) if Render has more than one proxy in front.
4. **Admin portal, after the deploy:** Data Integrity → rebuild the ledger and backfill lifecycle status (BUG-17).
5. **Firebase:** follow the rollout in §6.
6. **Product decisions:**
   - unverified partners (BUG-15);
   - stale-booking expiry (BUG-16);
   - refund second approver (BUG-26);
   - push notifications (BUG-27);
   - payment at booking.
7. **Staging for the blocked tests:** a Firebase test project or emulator wiring, a staging Supabase project, and a public staging backend for the Razorpay webhook. Then run `PAYMENT_TEST_REPORT.md` §4.
8. **Not configured locally:** Twilio (DLT-registered sender and template), SMTP, `RAZORPAY_WEBHOOK_SECRET`, `GIGEZEE_SECRET_KEY`.

## 6. Firebase rules rollout (order matters)

1. Deploy the backend. It writes `partnerOwners` whenever a partner signs in or opens the app.
2. `cd backend` and run `.venv\Scripts\python scripts\backfill_partner_owners.py`, a dry run that prints counts. Then run it again with `--apply`.
3. Release the web app and APKs. New orders carry `customerUid`.
4. Deploy the rules with `firebase deploy --only database`. Older APKs keep working: their booking requests already carry the customer's uid, and their orders fall under the legacy rule.
5. Once every phone runs the update, set `rulesConfig/legacyClients` to `false` in the Firebase console.
