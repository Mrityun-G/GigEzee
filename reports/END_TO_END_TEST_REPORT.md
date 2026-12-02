# GigEzee end-to-end test report

QA pass of 2 December 2026.

## 1. Two layers

- **Browser (Playwright):** `npm run test:e2e` (`playwright.config.mjs`, `tests/e2e/`). It starts five local servers:
  - two seeded demo APIs, one signed in as a Super Admin and one as an ordinary customer;
  - two admin portals;
  - the customer app.

  Nothing connects to Supabase or Firebase data, and the backend's live services are switched off.
- **API workflow:** the marketplace and security suites drive the real routers through each scenario. They use fakes for Razorpay, SMS and the live Firebase order.

Customer and partner screens that need a real Firebase sign-in were **not** run in a browser: the app has no Firebase emulator hook, and signing in would mean creating accounts in the production project. Those scenarios are covered at the API layer, as marked below.

## 2. Scenarios

| Scenario | Browser | API workflow | Overall |
|---|---|---|---|
| **A.** Customer signs up, picks a service, books, adds photos, tracks | Public screens only. Landing at 5 sizes, log-in and sign-up checks: PASS. Signed-in steps BLOCKED. | Booking recorded, catalog price enforced, problem photos as BEFORE evidence, verification state: PASS | PARTIAL |
| **B.** Partner gets the request, accepts, verifies the start code, before photo, progress | BLOCKED (needs sign-in) | Accept, arrival code by SMS, wrong code refused, before photo required, start, during photos: PASS | PARTIAL |
| **C.** After photo, completion requested, customer verifies, booking closes | BLOCKED | Separate completion code, after photos, completion recorded, payment opens: PASS | PARTIAL |
| **D.** Test payment, backend verification, commission, payout record | BLOCKED (real checkout) | Order for the server bill, signature, Razorpay re-read (fake), split, ledger, partner balance, withdrawal: PASS | PARTIAL |
| **E.** Admin finds a booking; views customer, partner, photos, payment and complaint | **PASS** (3 tests) | Evidence case and dispute history: PASS | **PASS** |
| **F.** Customer opens another customer's booking | n/a | Every route refuses customer B. The sync IDOR was found and fixed (BUG-01). | **PASS** |
| **G.** Partner opens another partner's booking | n/a | API sweep refuses partner B; Firebase rules refuse partner B (emulator) | **PASS** |
| **H.** Customer opens the admin portal and admin API | **PASS** (2 tests) | Every admin endpoint refuses customers and partners | **PASS** |
| **I.** Duplicate payment webhook records one payment | n/a | Replay ignored; one CAPTURED row; one journal | **PASS** |
| **J.** Expired verification code | n/a | Refused; completion not recorded | **PASS** |

## 3. Browser results (`npm run test:e2e`, final run: 12 passed, 0 failed)

| Test | Result |
|---|---|
| Admin: dashboard loads with sections; database has bookings | PASS |
| Admin: search by order id, open booking, see Customer, Partner, "The bill and who gets what" | PASS |
| Admin: Payments, Evidence, Disputes, Refunds, Ledger, OTP logs, Audit, Integrity load with no page errors | PASS |
| Customer on the portal: staff-only screen, no sections | PASS |
| Customer on the admin API (5 endpoints, made-up session): 403 | PASS |
| Landing at 320 px, 390 px (iPhone), 412 px (Android), 820 px (tablet), 1366 px (desktop): no page errors, no sideways scroll, no broken images, main button at least 44 px tall | PASS (5) |
| Log-in screen: empty form can't be sent, Google offered, bad email refused; sign-up explains why | PASS |
| Book-by-phone screen opens | PASS |

The first run had 2 failures, both caused by my test code rather than the app: a wrong admin route path, and expecting the email message on log-in, which only sign-up shows (now recorded as BUG-19, P4).

A later run had one failure: a blank admin portal page with "504 Outdated Optimize Dep". The two portal dev servers shared one Vite dependency cache and invalidated each other. Each now has its own cache (`vite.admin.config.js` `cacheDir`, set per server in `playwright.config.mjs`). Two consecutive runs then passed 12/12.

## 4. To run the blocked steps

Two options:
- Point the app at the Firebase emulators behind a development-only flag. The backend would then need an emulator-token mode that is guarded so it can never run in production.
- Use a separate staging Firebase project with test accounts, plus a staging Supabase project and backend.

Either way, Scenarios A to D can then run as one browser journey across two pages (customer and partner), with the Razorpay test card in step D.
