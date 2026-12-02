# GigEzee test cases

QA pass of 2 December 2026, branch `qa/full-test-pass`.

How to read this file:
- **Baseline** is the result on the code as it was before this pass.
- **Final** is the result after the fixes in `BUG_REPORT.md`.
- **Evidence** names the automated check that produced the result:
  - `sec:` is `backend/tests/test_security_regressions.py`
  - `mkt:` is `backend/tests/test_marketplace.py`
  - `rules:` is `firebase/rules.test.cjs`
  - `e2e:` is `tests/e2e/*.spec.mjs`
  - `live:` is a read-only probe of the live services (see `DATABASE_TEST_REPORT.md`)
  - other suites are named in full.

**Steps:** each automated check is its own reproduction steps; open the named file and search for the check's name.

**Preconditions:** unless a row says otherwise, every check uses a throwaway database seeded by the test itself. For the backend suites that is in-memory SQLite or a local Postgres, with Razorpay, SMS and Firebase replaced by fakes. For the browser tests it is the seeded demo API.

Statuses: PASS, FAIL, BLOCKED, PARTIAL, NOT IMPLEMENTED, NOT TESTED. Severity applies to anything that is not PASS, or that failed at baseline.

## 1. Authentication and accounts

| ID | Scenario | Expected | Actual (final) | Baseline | Final | Sev | Evidence |
|---|---|---|---|---|---|---|---|
| TC-AUTH-01 | New customer signs up (profile synced from the sign-in token) | MEMBER profile created | Created, role MEMBER | PASS | PASS | | sec: "a new member signs up" |
| TC-AUTH-02 | Sign-up sends role `ADMIN` | Refused | 422 | FAIL (stored role ADMIN) | PASS | P3 | sec: "sign-up can't choose a role…" (BUG-07) |
| TC-AUTH-03 | Sign-up sends a 500-character name | Stored safely | Trimmed to 100 characters | FAIL (stored whole) | PASS | P3 | sec: "an over-long name is cut…" |
| TC-AUTH-04 | Every private API route called with no sign-in (187 routes) | 401/403, no data | All refused | PASS | PASS | | sec: sweep "private routes refuse a caller with no sign-in" |
| TC-AUTH-05 | Log-in form left empty | Log In button disabled | Disabled | PASS | PASS | | e2e: public-app "customer login" |
| TC-AUTH-06 | Invalid email on log-in and sign-up | Can't submit; sign-up explains | Disabled; sign-up shows "Enter a valid email address." Log-in gives no reason. | PARTIAL | PARTIAL | P4 | e2e: public-app (BUG-19) |
| TC-AUTH-07 | Google sign-in offered | Button shown | Shown | PASS | PASS | | e2e: public-app |
| TC-AUTH-08 | Real Google / email-password sign-in, wrong password, password reset, logout, session expiry | Work end to end | Not run: these need the live Firebase project and real test accounts | — | BLOCKED | | See END_TO_END_TEST_REPORT §3 |
| TC-AUTH-09 | Same email under a second sign-in method | Refused (409), no takeover | Not executed; the logic was reviewed at `routers/user.py:215` | — | NOT TESTED | | |
| TC-AUTH-10 | Delete account | Personal data scrubbed, partner link cleared | 200; Firebase owner link removed | PASS | PASS | | sec: "deleting the account removes that link" |

## 2. Profile

| ID | Scenario | Expected | Actual (final) | Baseline | Final | Sev | Evidence |
|---|---|---|---|---|---|---|---|
| TC-PROF-01 | Customer edits own name | Saved | 200 | PASS | PASS | | sec: "a customer edits their own profile" |
| TC-PROF-02 | Customer edits another customer's profile | 403 | 403 | PASS | PASS | | sec |
| TC-PROF-03 | Read-only staff (Viewer) edits a customer's profile | 403 | 403 | FAIL (200, name changed) | PASS | P2 | sec (BUG-06) |
| TC-PROF-04 | Profile photo upload: type and size limits | JPG/PNG/WebP under 5 MB | Not run: it writes to Supabase Storage, and there is no isolated project | — | BLOCKED | | |
| TC-PROF-05 | Saved addresses (add, edit, delete, default) | — | The app has no address book; the address is typed or picked per booking | — | NOT IMPLEMENTED | P3 | Code: no address model or screen |

## 3. Service discovery

| ID | Scenario | Expected | Actual (final) | Baseline | Final | Sev | Evidence |
|---|---|---|---|---|---|---|---|
| TC-SVC-01 | Service catalog is public and seeded once | Listed, no duplicates | As expected | PASS | PASS | | test_booking_for |
| TC-SVC-02 | Nearby partners: only online, present and not suspended, within their radius | As expected | As expected | PASS | PASS | | test_nearby_partners (32) |
| TC-SVC-03 | Child Care shows only police-verified partners | As expected | As expected | PASS | PASS | | test_booking_for |
| TC-SVC-04 | Partners whose ID check (KYC) isn't approved don't receive bookings | Hidden | They are listed and bookable. 19 of 20 live partners are unverified. | NOT IMPLEMENTED | NOT IMPLEMENTED | P1 | Code: `escalations.can_take_bookings` (BUG-15) |
| TC-SVC-05 | Search and filter screens with a signed-in customer | Work | Not run: needs a sign-in | — | BLOCKED | | |

## 4. Booking

| ID | Scenario | Expected | Actual (final) | Baseline | Final | Sev | Evidence |
|---|---|---|---|---|---|---|---|
| TC-BK-01 | Customer's app records a booking | 200, booking stored | As expected | PASS | PASS | | sec, mkt |
| TC-BK-02 | New booking priced below the catalog (₹1) | Refused | 409 "The price of this service has changed…" | FAIL (stored at ₹1) | PASS | P0 | sec (BUG-02) |
| TC-BK-03 | Another customer syncs A's order id with their own customer id | 403, nothing changes | 403 | FAIL (status set to CANCELLED, address rewritten) | PASS | P0 | sec (BUG-01) |
| TC-BK-04 | Another partner syncs A's order | 403 | 403 | FAIL (status DECLINED) | PASS | P0 | sec (BUG-01) |
| TC-BK-05 | Customer lowers the bill of a recorded booking | Server keeps its bill | Kept | FAIL (total became ₹1) | PASS | P0 | sec (BUG-02) |
| TC-BK-06 | Booking for a child or guest, by the hour | Recipient and duration stored | As expected | PASS | PASS | | test_booking_for (38) |
| TC-BK-07 | Customer adds problem photos before work | Stored as BEFORE evidence | As expected | PASS | PASS | | mkt |
| TC-BK-08 | Wrong file type, a fake image, an oversized photo | Refused | Refused | PARTIAL (fake image accepted) | PASS | P2 | mkt, test_photo "oversized photo refused", sec "a file that isn't really a photo" |
| TC-BK-09 | Billing history shows only the caller's own bills | Others get 403 | As expected | PASS | PASS | | sec sweep |
| TC-BK-10 | Both phones create the same booking at the same moment | One booking | Not load-tested; code retries on the unique order id | — | NOT TESTED | | |
| TC-BK-11 | Requests nobody answers, and jobs left open | Closed by the server | Not done for app bookings: 40 live bookings are open after more than 7 days | NOT IMPLEMENTED | NOT IMPLEMENTED | P2 | live (BUG-16) |
| TC-BK-12 | Cancellation and its refund rules in the app | Per policy | Not run: cancellation happens on the device; refunds are covered under payments | — | NOT TESTED | | |

## 5. Partner

| ID | Scenario | Expected | Actual (final) | Baseline | Final | Sev | Evidence |
|---|---|---|---|---|---|---|---|
| TC-PT-01 | ID documents: only the partner uploads them, and only staff with the documents permission open them | As expected | As expected | PASS | PASS | | test_gst_and_id_check (43) |
| TC-PT-02 | Partner B calls every customer/partner API route with A's ids | Nothing returned or changed | As expected | FAIL (AI diagnosis leaked) | PASS | P2 | sec sweep (BUG-11) |
| TC-PT-03 | Partner B lists or reads Partner A's booking requests in Firebase | Denied | Denied | FAIL (allowed) | PASS | P1 | rules (BUG-04) |
| TC-PT-04 | Partner approves their own extra part | Ignored | Stays PENDING | FAIL (APPROVED) | PASS | P0 | sec (BUG-02) |
| TC-PT-05 | Partner sends a 5-star rating for their own job | Ignored | No review created | FAIL (review created) | PASS | P1 | sec (BUG-03) |
| TC-PT-06 | Working hours and days off | Saved and enforced | As expected | PASS | PASS | | test_working_hours (16) |
| TC-PT-07 | Withdrawal: approval, masked bank details, UTR, no double payment | As expected | As expected | PASS | PASS | | mkt workflow 5 |
| TC-PT-08 | A customer or another partner reads a partner's phone number | Only someone booking them, or who has booked them | As expected | FAIL (anyone) | PASS | P2 | sec (BUG-08) |
| TC-PT-09 | Suspended or deactivated partner goes online | Refused | Not executed; the check exists at `routers/partner.py` (update_online_status) | — | NOT TESTED | | |
| TC-PT-10 | Partner dashboard screens with a real sign-in | Work | Not run: needs a sign-in | — | BLOCKED | | |

## 6. Booking lifecycle and verification codes

| ID | Scenario | Expected | Actual (final) | Baseline | Final | Sev | Evidence |
|---|---|---|---|---|---|---|---|
| TC-LC-01 | Arrival code sent by SMS to the customer's number | Sent; partner verifies | As expected (fake SMS) | PASS | PASS | | mkt workflow 2 |
| TC-LC-02 | Wrong arrival code | Refused, with tries left | As expected | PASS | PASS | | mkt |
| TC-LC-03 | Codes are never stored readable (database, Firebase, logs) | Salted HMAC only | Full database dump has no code | PASS | PASS | | mkt "no code anywhere in the database" |
| TC-LC-04 | Work can't start without before-photos | Refused | As expected | PASS | PASS | | mkt workflow 3 |
| TC-LC-05 | Completion needs its own code; the arrival code is refused | As expected | As expected | PASS | PASS | | mkt workflow 4 |
| TC-LC-06 | Expired code (Scenario J) | Refused | As expected | PASS | PASS | | mkt workflow 4 |
| TC-LC-07 | Five wrong tries | Locked | As expected | PASS | PASS | | mkt |
| TC-LC-08 | Reusing a code that was already used | Refused | As expected | PASS | PASS | | mkt |
| TC-LC-09 | A device pushes a server-code booking to started or completed (API) | Refused | As expected | PASS | PASS | | mkt |
| TC-LC-10 | Same, directly in Firebase | Refused | As expected | PASS | PASS | | rules (19 original checks) |
| TC-LC-11 | Staff override of a stuck step | Recorded as an override with a reason | As expected | PASS | PASS | | mkt |
| TC-LC-12 | Status history for every change | Recorded with source and actor | As expected | PASS | PASS | | mkt |
| TC-LC-13 | Real SMS through Twilio (India DLT) | Delivered | No Twilio credentials configured | — | BLOCKED | | |
| TC-LC-14 | Rate limit on issuing codes | Limited | Not executed in this pass | — | NOT TESTED | | |

## 7. Photo evidence

| ID | Scenario | Expected | Actual (final) | Baseline | Final | Sev | Evidence |
|---|---|---|---|---|---|---|---|
| TC-EV-01 | Stage windows (before, during, after) | Enforced | As expected | PASS | PASS | | mkt workflow 3 |
| TC-EV-02 | Signed links: work, and refuse when tampered or expired | As expected | As expected | PASS | PASS | | mkt |
| TC-EV-03 | Someone outside the job lists or uploads evidence | 403 | As expected | PASS | PASS | | sec sweep |
| TC-EV-04 | No delete or replace route for customers or partners | None exists | None in the 200-route inventory | PASS | PASS | | route inventory |
| TC-EV-05 | Private Supabase bucket upload on the real project | Works | A partner's phone saved 4 photos to the live private bucket on 2 Dec, 21:19–21:22 IST (`storage_backend = SUPABASE`). Signed-URL viewing not separately checked. | — | PASS | | live, read-only look at `service_evidence` |
| TC-EV-06 | Customer attaches a photo to a complaint | From the bill screen | Built in this pass; the API is tested, the screen was not run with a sign-in | NOT IMPLEMENTED | PASS (API) | P3 | sec "attaches a photo to the complaint" |
| TC-EV-07 | Staff see every piece of evidence on a disputed case | 12 parts shown | As expected | PASS | PASS | | mkt workflow 6 |
| TC-EV-08 | A stranger attaches a photo to someone's job | 403 | 403 | FAIL (200) | PASS | P2 | sec (BUG-05) |
| TC-EV-09 | AI diagnosis photo and notes requested by someone outside the job | 403 | 403 | FAIL (returned) | PASS | P2 | sec (BUG-11) |
| TC-EV-11 | Partner taps the evidence button on Android Chrome and the camera opens, for a photo and for a video | Camera opens; file saved | Fixed in code (one kind of file per camera button); not yet checked on a phone | FAIL (reported from a phone) | PARTIAL | P1 | BUG-28 |
| TC-EV-10 | A `javascript:` link as a repair or part photo | Refused, and never rendered as a link | Rules refuse it; the app drops it | FAIL (rendered as a clickable link) | PASS | P1 | rules, code (BUG-10) |

## 8. Payments and money

| ID | Scenario | Expected | Actual (final) | Baseline | Final | Sev | Evidence |
|---|---|---|---|---|---|---|---|
| TC-PAY-01 | Payment order for less than the bill | Refused | 409 | PASS | PASS | | sec, mkt |
| TC-PAY-02 | Payment order amount taken from the server's bill | Server total | ₹(price+fee+part) in paise | FAIL (the device could set the bill) | PASS | P0 | sec (BUG-02) |
| TC-PAY-03 | Forged checkout signature | Refused | As expected | PASS | PASS | | mkt workflow 1 |
| TC-PAY-04 | Captured payment: checked with Razorpay, recorded once, balanced journal | As expected | As expected | PASS | PASS | | mkt |
| TC-PAY-05 | Webhook replay or duplicate (Scenario I) | Ignored | As expected | PASS | PASS | | mkt |
| TC-PAY-06 | Webhook with a bad signature | Refused and logged | As expected | PASS | PASS | | mkt |
| TC-PAY-07 | A second payment for the same bill | Flagged as a duplicate | As expected | PASS | PASS | | mkt |
| TC-PAY-08 | Failed payment | Recorded with its reason | As expected | PASS | PASS | | mkt |
| TC-PAY-09 | Commission on ₹1,000 at 10% | ₹100 to GigEzee, ₹900 to the partner | Exactly that; the ₹20 trust fee is separate | PASS | PASS | | `calculate_split` run, PAYMENT_TEST_REPORT §2 |
| TC-PAY-10 | GST at the booking's rate on an approved part | Same arithmetic as the app | As expected | PASS | PASS | | sec "an approved part is taxed…", test_gst_and_id_check |
| TC-PAY-11 | Refund raised by support, approved by finance, recovered from the partner | As expected | As expected | PASS | PASS | | mkt workflow 6 |
| TC-PAY-12 | The person who raised a refund approves it too | Refused | Allowed, but recorded in the audit log | NOT IMPLEMENTED | NOT IMPLEMENTED | P2 | delivery doc |
| TC-PAY-13 | Razorpay test-mode keys work | 200 | `GET /v1/orders` 200 (read-only) | — | PASS | | PAYMENT_TEST_REPORT §3 |
| TC-PAY-14 | Real test-mode checkout, webhook delivery, refund and payout | Work end to end | Needs a public webhook address and an isolated backend | — | BLOCKED | | |
| TC-PAY-15 | Discounts and coupons | — | No logic exists | — | NOT IMPLEMENTED | P3 | |
| TC-PAY-16 | Cash payment on phone bookings | Recorded once | Not executed in this pass | — | NOT TESTED | | |

## 9. Admin portal

| ID | Scenario | Expected | Actual (final) | Baseline | Final | Sev | Evidence |
|---|---|---|---|---|---|---|---|
| TC-ADM-01 | Separate portal loads; dashboard shows database figures | As expected | As expected | PASS | PASS | | e2e Scenario E, test_admin_dashboard (186) |
| TC-ADM-02 | Find a booking by its order id; open customer, partner, bill and history (Scenario E) | As expected | As expected | PASS | PASS | | e2e |
| TC-ADM-03 | Find a booking by its booking UUID | Found | The search doesn't match the booking UUID | — | FAIL | P3 | code: `routers/admin_ops.py` list_bookings search columns (BUG-18) |
| TC-ADM-04 | Payments, evidence, disputes, refunds, ledger, OTP logs, audit and integrity pages | Load without error | As expected | PASS | PASS | | e2e |
| TC-ADM-05 | Customers and partners call every admin endpoint | 403 | As expected | PASS | PASS | | sec sweep, e2e Scenario H |
| TC-ADM-06 | Customer opens the admin portal (Scenario H) | Turned away | Staff-only screen, no sections | PASS | PASS | | e2e |
| TC-ADM-07 | Viewer tries every admin change | Refused before any data is touched | As expected | PASS | PASS | | sec sweep |
| TC-ADM-08 | Sessions: missing, made up, someone else's, signed out, idle, revoked | Refused | As expected | PASS | PASS | | mkt workflow 7 |
| TC-ADM-09 | Staff actions are written to the audit log | Logged | As expected | PASS | PASS | | test_admin_dashboard, mkt |
| TC-ADM-10 | Real staff sign-in on the deployed portal | Works | Not run: needs production Firebase | — | BLOCKED | | |

## 10. Database (live checks are read-only)

| ID | Scenario | Expected | Actual (final) | Baseline | Final | Sev | Evidence |
|---|---|---|---|---|---|---|---|
| TC-DB-01 | Live: RLS on for every table | On | On for all 39 | PASS | PASS | | live |
| TC-DB-02 | Live: anon key reads table rows through the REST API | Nothing | 0 rows visible on every table | PASS | PASS | | live |
| TC-DB-03 | Live: anon key lists storage | Nothing | Nothing | PASS | PASS | | live |
| TC-DB-04 | Live: anon key uploads to storage | Refused | The policy allows any file into the public `profile-photos` bucket | FAIL | FAIL (fix written, not applied) | P1 | live (BUG-12) |
| TC-DB-05 | Fresh database: RLS on every table after backend start | On | On for all 38; browser roles revoked | FAIL (21 tables without RLS) | PASS | P1 | startup check on local Postgres (BUG-20) |
| TC-DB-06 | Live: marketplace migration applied | 14 tables, trigger, checks | Present | PASS | PASS | | live |
| TC-DB-07 | One review per booking | Enforced | Code enforces it; database guard is added once the 10 live duplicates are cleared | FAIL (10 duplicates live) | PARTIAL | P1 | live, Postgres migration check (BUG-03) |
| TC-DB-08 | Live: paid bookings carry a split that adds up | Every one | 43 of 43 | PASS | PASS | | live |
| TC-DB-09 | Live: ledger covers paid bookings | Every one | Ledger empty; 43 paid bookings not posted | FAIL | FAIL (manual step) | P2 | live (BUG-17) |
| TC-DB-10 | Live: lifecycle status filled | Every booking | Empty on all 117 | FAIL | FAIL (manual step) | P3 | live (BUG-17) |
| TC-DB-11 | Live: partner rows belong to PARTNER accounts | All | 3 belong to MEMBER accounts | FAIL | FAIL | P3 | live (BUG-21) |
| TC-DB-12 | Migrations 003 and 004 on real Postgres | Constraints, trigger, guards work; re-runnable | As expected | — | PASS | | local Postgres |
| TC-DB-13 | Money columns | Exact types | New finance tables use NUMERIC(14,2); 15 original columns are floating point | PARTIAL | PARTIAL | P3 | live (BUG-22) |
| TC-DB-14 | Live: Firebase read without sign-in | Denied | Denied on every tree | PASS | PASS | | live |

## 11. API

| ID | Scenario | Expected | Actual (final) | Baseline | Final | Sev | Evidence |
|---|---|---|---|---|---|---|---|
| TC-API-01 | Backend starts on an empty database; `/docs` and `/openapi.json` | Start, 200 | 6.7 s; 181 documented paths | — | PASS | | API_TEST_REPORT §2 |
| TC-API-02 | Input limits on sync (part amount ≥ 0, known statuses), sign-up (role, lengths) | 422 | As expected | FAIL | PASS | P3 | sec |
| TC-API-03 | `/database-test` on failure | Generic message | Fixed in code; the success path was executed, the failure branch was not | FAIL (returned driver error text) | PARTIAL | P3 | BUG-13 |
| TC-API-04 | Rate limit with made-up tokens or a spoofed `X-Forwarded-For` on `/client-errors` | 429 after the limit | As expected | FAIL | PASS | P2 | sec (BUG-09) |
| TC-API-05 | CORS | Only localhost and the configured origins | Reviewed in code; not executed | — | NOT TESTED | | |
| TC-API-06 | Load and concurrency | Hold up | No isolated load environment | — | NOT TESTED | | |

## 12. Firebase

| ID | Scenario | Expected | Actual (final) | Baseline | Final | Sev | Evidence |
|---|---|---|---|---|---|---|---|
| TC-FB-01 | Booking requests: only the customer who sent one and its partner | As expected | 13 checks pass | FAIL | PASS | P1 | rules (BUG-04) |
| TC-FB-02 | Orders, chats, calls and verifications: only the two people on the booking | As expected | 18 checks pass | FAIL | PASS | P1 | rules (BUG-04) |
| TC-FB-03 | Nobody can claim a partner id | Denied | As expected | — | PASS | | rules |
| TC-FB-04 | Older app versions keep working until the legacy switch is turned off | As expected | As expected | — | PASS | | rules |
| TC-FB-05 | The server records the partner link at sign-in | Written | As expected (fake Firebase) | — | PASS | | sec |
| TC-FB-06 | Push notifications (FCM) | — | Not in the app; notifications are in-app only | — | NOT IMPLEMENTED | P2 | code |
| TC-FB-07 | Deployed rules match the repository | Same | Not checked: it needs the service account against production | — | NOT TESTED | | |

## 13. UI and devices

| ID | Scenario | Expected | Actual (final) | Baseline | Final | Sev | Evidence |
|---|---|---|---|---|---|---|---|
| TC-UI-01 | Landing page at 320, 390, 412, 820 and 1366 px | Loads; no sideways scroll, broken images or page errors; button at least 44 px tall | As expected at all five sizes | PASS | PASS | | e2e (5 tests) |
| TC-UI-02 | Book-by-phone screen from the landing page | Opens | As expected | PASS | PASS | | e2e |
| TC-UI-03 | Signed-in screens on phone and tablet; slow or offline network; keyboard and contrast audit | — | Not run | — | NOT TESTED | | |
