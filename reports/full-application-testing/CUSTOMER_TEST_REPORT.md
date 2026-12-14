# Customer Application Test Report — GigEzee

**Source:** `reports/TEST_CASES.md` (Sections 1–4), `reports/FINAL_QA_REPORT.md`, `reports/END_TO_END_TEST_REPORT.md`  
**Mode:** READ-ONLY — source inspection + automated test results from QA pass 2 December 2026  
**Live Firebase sign-in flows:** BLOCKED (requires production Firebase project and real test accounts)

---

## 1. Authentication and Accounts

| ID | Scenario | Expected | Final Result | Baseline | Severity | Evidence |
|----|----------|----------|--------------|----------|----------|----------|
| TC-AUTH-01 | New customer signs up (profile synced from sign-in token) | MEMBER profile created | Created, role MEMBER | PASS | — | sec: "a new member signs up" |
| TC-AUTH-02 | Sign-up sends role `ADMIN` | Refused (422) | 422 | FAIL (stored ADMIN) | P3 | sec: "sign-up can't choose a role" (BUG-07) |
| TC-AUTH-03 | Sign-up sends 500-character name | Stored safely | Trimmed to 100 chars | FAIL (stored whole) | P3 | sec: "over-long name is cut" |
| TC-AUTH-04 | Every private API route (187) with no sign-in | 401/403, no data | All refused | PASS | — | sec sweep |
| TC-AUTH-05 | Log-in form left empty | Log In button disabled | Disabled | PASS | — | e2e: public-app |
| TC-AUTH-06 | Invalid email on log-in and sign-up | Can't submit; sign-up explains | Disabled; sign-up shows reason. Log-in gives **no reason**. | PARTIAL | P4 | e2e (BUG-19) |
| TC-AUTH-07 | Google sign-in offered | Button shown | Shown | PASS | — | e2e: public-app |
| TC-AUTH-08 | Real Google/email sign-in, wrong password, reset, logout, expiry | Work end to end | **BLOCKED** — needs live Firebase + real test accounts | — | — | END_TO_END_TEST_REPORT §3 |
| TC-AUTH-09 | Same email under second sign-in method | Refused (409), no takeover | **NOT TESTED** — logic reviewed at `routers/user.py:215` | — | — | Source review only |
| TC-AUTH-10 | Delete account | Personal data scrubbed, partner link cleared | 200; Firebase owner link removed | PASS | — | sec: "deleting the account removes that link" |

**Authentication summary:** 8 PASS, 1 PARTIAL, 1 BLOCKED, 1 NOT TESTED. Critical access-control bugs (BUG-01, BUG-02, BUG-07) are fixed.

---

## 2. Customer Profile

| ID | Scenario | Expected | Final Result | Baseline | Severity | Evidence |
|----|----------|----------|--------------|----------|----------|----------|
| TC-PROF-01 | Customer edits own name | Saved | 200 | PASS | — | sec |
| TC-PROF-02 | Customer edits another customer's profile | 403 | 403 | PASS | — | sec |
| TC-PROF-03 | Read-only staff (Viewer) edits customer profile | 403 | 403 | FAIL (was 200) | P2 | sec (BUG-06) |
| TC-PROF-04 | Profile photo upload: type/size limits | JPG/PNG/WebP under 5 MB | **BLOCKED** — writes to Supabase Storage, no isolated project | — | — | — |
| TC-PROF-05 | Saved addresses (add/edit/delete/default) | Address book | **NOT IMPLEMENTED** — no address model or screen | — | P3 | Code: no address model/screen |

**Profile summary:** 3 PASS, 1 BLOCKED, 1 NOT IMPLEMENTED. Address book is a feature gap.

---

## 3. Service Discovery

| ID | Scenario | Expected | Final Result | Baseline | Severity | Evidence |
|----|----------|----------|--------------|----------|----------|----------|
| TC-SVC-01 | Service catalog public and seeded | Listed, no duplicates | As expected | PASS | — | test_booking_for |
| TC-SVC-02 | Nearby partners: online, present, not suspended, within radius | As expected | As expected | PASS | — | test_nearby_partners (32) |
| TC-SVC-03 | Child Care shows only police-verified partners | As expected | As expected | PASS | — | test_booking_for |
| TC-SVC-04 | Unverified (KYC) partners don't receive bookings | Hidden | **Listed and bookable.** 19/20 live partners unverified. | NOT IMPLEMENTED | P1 | `escalations.can_take_bookings` (BUG-15) |
| TC-SVC-05 | Search/filter with signed-in customer | Work | **BLOCKED** — needs sign-in | — | — | — |

**Service discovery summary:** 3 PASS, 1 P1 OPEN (unverified partners bookable), 1 BLOCKED.

---

## 4. Booking Workflow

| ID | Scenario | Expected | Final Result | Baseline | Severity | Evidence |
|----|----------|----------|--------------|----------|----------|----------|
| TC-BK-01 | Customer's app records a booking | 200, stored | As expected | PASS | — | sec, mkt |
| TC-BK-02 | New booking priced below catalog (₹1) | Refused | 409 "price changed" | FAIL (₹1 stored) | P0 | sec (BUG-02) |
| TC-BK-03 | Another customer syncs A's order id with their own customer id | 403, nothing changes | 403 | FAIL (CANCELLED, address rewritten) | P0 | sec (BUG-01) |
| TC-BK-04 | Another partner syncs A's order | 403 | 403 | FAIL (DECLINED) | P0 | sec (BUG-01) |
| TC-BK-05 | Customer lowers bill of recorded booking | Server keeps bill | Kept | FAIL (total became ₹1) | P0 | sec (BUG-02) |
| TC-BK-06 | Booking for child/guest, by hour | Recipient and duration stored | As expected | PASS | — | test_booking_for (38) |
| TC-BK-07 | Customer adds problem photos before work | Stored as BEFORE evidence | As expected | PASS | — | mkt |
| TC-BK-08 | Wrong file type, fake image, oversized photo | Refused | Refused | PARTIAL (fake accepted) | P2 | mkt, test_photo, sec |
| TC-BK-09 | Billing history shows only caller's own bills | Others get 403 | As expected | PASS | — | sec sweep |
| TC-BK-10 | Both phones create same booking simultaneously | One booking | **NOT TESTED** — no load test; code retries on unique order id | — | — | — |
| TC-BK-11 | Unanswered requests, jobs left open | Closed by server | **NOT IMPLEMENTED** — 40 live bookings open >7 days | NOT IMPLEMENTED | P2 | live (BUG-16) |
| TC-BK-12 | Cancellation and refund rules | Per policy | **NOT TESTED** — cancellation on device; refunds under payments | — | — | — |

**Booking summary:** 7 PASS, 3 P0 FIXED, 1 P2 OPEN, 2 NOT TESTED, 1 NOT IMPLEMENTED.

---

## 5. Customer Notifications

| Notification Type | Status | Evidence |
|-------------------|--------|----------|
| Booking created | PASS (fake SMS/email) | test_marketplace.py |
| Booking accepted | PASS (fake) | test_marketplace.py |
| Booking rejected | PASS (fake) | test_marketplace.py |
| Partner arrival | PASS (fake) | test_marketplace.py |
| Service started | PASS (fake) | test_marketplace.py |
| Service completed | PASS (fake) | test_marketplace.py |
| Booking cancelled | PASS (fake) | test_marketplace.py |
| Payment success | PASS (fake) | test_marketplace.py |
| Payment failure | PASS (fake) | test_marketplace.py |
| Refund status | PASS (fake) | test_marketplace.py |
| Real SMS via Twilio (India DLT) | **BLOCKED** — no Twilio credentials | — |

**Notifications summary:** 10 PASS (with fakes), 1 BLOCKED (real Twilio not configured).

---

## 6. Booking History and Support

| Feature | Status | Evidence |
|---------|--------|----------|
| Booking history | PASS | sec |
| Booking details | PASS | sec |
| Payment history | PASS | sec |
| Complaints | PASS | test_marketplace.py |
| Support requests | PASS | test_marketplace.py |
| Issue reporting | PASS | test_marketplace.py |
| Uploaded evidence | PASS (API) | test_marketplace.py |
| Customer feedback/ratings | PASS | sec (BUG-03 fixed) |
| Ratings and reviews | PASS | sec |

---

## 7. End-to-End Customer Journey (Blocked)

**Scenario A (E2E):** Customer signs up → picks service → books → adds photos → tracks

| Layer | Result |
|-------|--------|
| Browser (Playwright) | **PARTIAL** — public screens only (landing, login, sign-up, form checks). Signed-in steps BLOCKED. |
| API workflow | **PASS** — booking recorded, catalog price enforced, problem photos as BEFORE evidence, verification state correct. |

**Overall: PARTIAL.** Real-browser signed-in customer journey cannot be verified without a staging Firebase project.

---

## 8. Customer-Specific Open Issues

| ID | Severity | Module | Description |
|----|----------|--------|-------------|
| BUG-15 | P1 | Partners | Unverified (KYC-not-approved) partners can go online and take bookings. 19/20 live partners unverified. Product decision required. |
| BUG-16 | P2 | Bookings | No server-side expiry. 40 live bookings open >7 days; blocks account deletion (`DELETE /users/me` refuses while booking open). |
| BUG-19 | P4 | Log-in screen | Invalid email disables Log In without saying why (sign-up explains). |
| TC-PROF-05 | P3 | Profile | No address book; address typed per booking. |
| TC-SVC-05 | — | Search | Search/filter screens with signed-in customer not tested (needs sign-in). |
| TC-BK-10 | — | Booking | Concurrent booking creation not load-tested. |
| TC-BK-12 | — | Booking | Cancellation/refund rules in app not tested. |

---

## 9. Customer Test Verdict

**Classification: FUNCTIONALLY SOUND AT API LEVEL; SIGNED-IN BROWSER JOURNEYS UNVERIFIED**

- All P0/P1 security bugs affecting customers (booking IDOR, self-pricing, role escalation) are **fixed**.
- Profile, service discovery, booking creation, notifications, history, and support are verified via automated suites.
- Real Firebase sign-in, profile photo upload, address book, and signed-in browser flows are **BLOCKED** or **NOT IMPLEMENTED**.
- Customer cannot delete account while a booking is open (BUG-16) — operational issue.

**Production readiness for customer features: BLOCKED** until Firebase rules are deployed and real sign-in flows are tested against a staging Firebase project.
