# Security test report (6 December 2026)

Every number below comes from a run on 6 December 2026, on branch `security/audit-2026-12-06`, on the developer's Windows machine.

**What these tests could touch:** only local emulators, an in-memory SQLite database, a throwaway local Postgres and a throwaway SQLite demo API. The backend suites run with `GIGEZEE_NO_LIVE_SERVICES=1` and an unreachable `DATABASE_URL`. Against production, the only requests were read-only `GET`s of public pages and endpoints.

## 1. Summary

| Suite | Command | Executed | Passed | Failed |
|---|---|---|---|---|
| Regression: build plus 12 backend and frontend suites | `npm test` (`node tests/run-all.mjs`) | 754 | 754 | 0 |
| Realtime Database rules | `npm run test:rules` (first half) | 76 | 76 | 0 |
| Storage rules (new) | `npm run test:rules` (second half) | 18 | 18 | 0 |
| Marketplace on real Postgres | `test_marketplace.py` with `GIGEZEE_TEST_DATABASE_URL` | 192 | 192 | 0 |
| Ledger trigger, direct SQL | `UPDATE` and `DELETE` on `financial_ledger` | 2 | 2 | 0 |
| Production builds, debug logging removed | `npm run build`, `npm run build:admin`, then a search of the bundles | 2 | 2 | 0 |
| **Total for this branch** | | **1,044** | **1,044** | **0** |
| Browser end-to-end (Playwright) | `npm run test:e2e` | 12 | 11 | 1 (environment; see §5) |

**Control run:** the new rules tests were also run against `main`'s rules, to prove they detect the flaws. 94 executed, 75 passed, 19 failed, as expected (§3).

## 2. Regression suite (`npm test`)

| # | Suite | Result |
|---|---|---|
| 1 | Build the app | OK |
| 2 | Booking screen tests | 23 / 23 |
| 3 | Server tests | 38 / 38 |
| 4 | AI diagnosis tests | 27 / 27 |
| 5 | Job photo tests | 24 / 24 |
| 6 | Nearby partner tests | 32 / 32 |
| 7 | Open booking tests | 12 / 12 |
| 8 | GST and ID check tests | 43 / 43 |
| 9 | Working hours tests | 16 / 16 |
| 10 | Admin dashboard tests | 186 / 186 |
| 11 | Marketplace workflow tests (payments, refunds, ledger, codes) | 192 / 192 |
| 12 | Security regression tests (route-wide sweeps: no sign-in, unrelated customer, unrelated partner, Viewer) | 53 / 53 |
| 13 | Security hardening tests (2FA, rate limits, request guard, security events, backups) | 108 / 108 |

The run ended with `ALL TESTS PASSED` and exit code 0. A traceback in the output is deliberate: `test_hardening.py` crashes a route (`GET /boom`, with a fake password in the message) to check that the answer leaks nothing.

## 3. Firebase rules: before and after

`firebase/rules.test.cjs` and the new `firebase/storage.test.cjs` run on the Firebase emulators (database, auth, Storage), with anonymous test accounts as customers, partners and strangers.

| Group | Checks | Pass on this branch | Fail on `main`'s rules | What failed on `main` |
|---|---|---|---|---|
| Orders, requests, verifications, owners (unchanged) | 52 | 52 | 0 | – |
| Chat | 12 | 12 | 7 | posting as the other person (both ways); editing; deleting; wiping the conversation; extra fields; the original message survived |
| Live GPS | 8 | 8 | 4 | the partner couldn't share at all, standing still or moving; the customer couldn't follow; the partner couldn't stop |
| Old-app orders: chat and GPS | 4 | 4 | 3 | old-order messages weren't append-only; old-order GPS was blocked; GPS and chat with the switch off |
| Storage: job photos | 10 | 10 | 3 | overwrite by a second account; SVG accepted; folder listing |
| Storage: chat videos | 5 | 5 | 2 | overwrite; folder listing |
| Storage: KYC documents, other paths | 3 | 3 | 0 | – |
| **Total** | **94** | **94** | **19** | |

To repeat the control run, put `git show main:firebase/database.rules.json` and `git show main:firebase/storage.rules` next to copies of the two test files and a `firebase.json` pointing at them. Then run the same `emulators:exec` command there with `NODE_PATH` set to the project's `node_modules`.

## 4. Other checks

| Check | Result |
|---|---|
| `npm audit` | Before: 7 (5 High, 2 Moderate). After: 3 (1 High, 2 Moderate), all inside the Capacitor build tool (SA-10, accepted) |
| `pip-audit -r backend/requirements.txt` | No known vulnerabilities (13 pinned packages) |
| Secret patterns in git history (12 patterns: Anthropic, Razorpay live and test, private keys, service-account keys, Postgres URLs with passwords, Supabase service-role JWTs, Twilio, Gnani, GIGEZEE and Razorpay secrets assigned in files, Firebase web keys) across all 220 commits | 0 matches. The search was confirmed to work by matching a known string (37 files) |
| The same patterns inside the two committed APKs (unpacked) | 0 matches |
| Built bundles after the change | `dist`: 0 `console.log`, 0 `console.debug`, 0 `PARTNER BOOKING DATA`. `admin-portal/dist`: 0, 0, 0 |
| Live web app bundle (before deploy) | `PARTNER BOOKING DATA` present; 13 `console.log` calls; no TURN servers |
| Live API headers (`GET /health`) | CSP, HSTS, `nosniff`, `DENY`, `no-referrer` present |
| Live admin portal headers | HSTS, `nosniff`, `DENY`, `X-Robots-Tag`, `Permissions-Policy`, `no-store` present |
| Live `GET /config` | Only public settings (fees, GST number, switches) |
| Ledger function on Postgres | `search_path=""`; not `SECURITY DEFINER`; trigger present |

## 5. Browser end-to-end tests

`npm run test:e2e` starts two demo APIs (throwaway SQLite, live services off), two admin portals and the customer app on Vite's dev server.

| Run | Passed | Failed | Failing test, and what the page showed |
|---|---|---|---|
| This branch, run 1 | 11 | 1 | Dashboard: `page.goto` timed out after 60 s on first load (most likely Vite rebuilding its dependency cache after the lockfile change) |
| This branch, run 2 | 11 | 1 | "Find a booking": page stuck on "Opening Bookings…" past the 15 s limit |
| This branch, run 3 | 11 | 1 | Dashboard: "Opening Dashboard…" past 15 s |
| **`main`'s admin config** (A/B) | 10 | **2** | Both of the above, the same way |

The failures move between the first screens each portal compiles, and happen just as often (more, in fact) with `main`'s Vite configuration. They come from the dev server compiling screens slowly on this machine (the project sits in a OneDrive-synced folder), not from this branch. The other 11 tests pass in every run, including the customer-is-refused scenario (H), the public app's sign-in form and the phone-booking screen.

**Not done:** e2e on a production build. That would remove the dev-server compile time, but the Playwright config only serves the dev server.

## 6. Not tested, and why

| What | Why |
|---|---|
| The live Realtime Database as a signed-in stranger | It needs a production account, and execution rule 10 forbids touching production data. The emulator runs the same rules file |
| Deploying the new rules | Not authorized (execution rule 20). The owner deploys after merge |
| Real Razorpay, Twilio, SMS | Test doubles only; real payment testing is listed in `PAYMENT_SECURITY_REPORT.md` §4 |
| Load and denial-of-service | Not run against production (spec). A local load test was part of the hardening pass |
| The Android build with Capacitor | Needs the Android SDK; the web bundle it wraps is built and tested above |
