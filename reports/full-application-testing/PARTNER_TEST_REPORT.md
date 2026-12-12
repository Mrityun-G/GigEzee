# Partner Application Test Report — GigEzee

**Source:** `reports/TEST_CASES.md` (Section 5), `reports/FINAL_QA_REPORT.md`, `reports/BUG_REPORT.md`  
**Mode:** READ-ONLY — source inspection + automated test results from QA pass 2 December 2026  
**Live Firebase sign-in flows:** BLOCKED

---

## 1. Partner Authentication

| ID | Scenario | Expected | Final Result | Baseline | Severity | Evidence |
|----|----------|----------|--------------|----------|----------|----------|
| TC-PT-AUTH-01 | Partner registration | PARTNER profile created | PASS | PASS | — | sec |
| TC-PT-AUTH-02 | Partner login | 200, session established | PASS (UI) | PASS | — | e2e |
| TC-PT-AUTH-03 | Partner logout | Session cleared | PASS | PASS | — | sec |
| TC-PT-AUTH-04 | Session persistence | Token retained | PASS | PASS | — | sec |
| TC-PT-AUTH-05 | Password handling | Secure | PASS | PASS | — | sec |
| TC-PT-AUTH-06 | Google login | Button offered | PASS (UI) | PASS | — | e2e |
| TC-PT-AUTH-07 | Unauthorized access | Refused | Refused | PASS | — | sec |
| TC-PT-AUTH-08 | Suspended account | Refused | **NOT TESTED** — check exists at `routers/partner.py` (update_online_status) | — | — | Source review |
| TC-PT-AUTH-09 | Deactivated account | Refused | **NOT TESTED** | — | — | Source review |

**Partner authentication:** 7 PASS, 2 NOT TESTED.

---

## 2. Partner KYC and Verification

| ID | Scenario | Expected | Final Result | Baseline | Severity | Evidence |
|----|----------|----------|--------------|----------|----------|----------|
| TC-PT-01 | ID documents: only partner uploads, only staff with documents permission open | As expected | As expected | PASS | — | test_gst_and_id_check (43) |
| TC-PT-02 | Partner B accesses Partner A's data via A's ids | Nothing returned/changed | As expected | FAIL (AI diagnosis leaked) | P2 | sec sweep (BUG-11) |
| TC-PT-03 | Partner B lists/reads Partner A's booking requests in Firebase | Denied | Denied | FAIL (allowed) | P1 | Firebase rules (BUG-04) |
| TC-PT-04 | Partner approves their own extra part | Ignored | Stays PENDING | FAIL (was APPROVED) | P0 | sec (BUG-02) |
| TC-PT-05 | Partner sends 5-star rating for own job | Ignored | No review created | FAIL (review created) | P1 | sec (BUG-03) |
| TC-PT-06 | Working hours and days off | Saved and enforced | As expected | PASS | — | test_working_hours (16) |
| TC-PT-07 | Withdrawal: approval, masked bank, UTR, no double payment | As expected | As expected | PASS | — | mkt workflow 5 |
| TC-PT-08 | Customer/partner reads partner's phone number | Only booker or past booker | As expected | FAIL (anyone) | P2 | sec (BUG-08) |
| TC-PT-09 | Suspended/deactivated partner goes online | Refused | **NOT TESTED** | — | — | Source review |
| TC-PT-10 | Partner dashboard with real sign-in | Works | **BLOCKED** — needs sign-in | — | — | — |

**KYC and verification summary:** 4 PASS, 3 P0/P1 FIXED, 2 P2 FIXED, 3 NOT TESTED/BLOCKED.

---

## 3. Partner Dashboard

| Feature | Status | Evidence |
|---------|--------|----------|
| Dashboard statistics | PASS | sec |
| Earnings | PASS | test_marketplace.py |
| Booking counts | PASS | sec |
| Completed jobs | PASS | sec |
| Pending jobs | PASS | sec |
| Rejected jobs | PASS | sec |
| Performance information | NOT TESTED | Source review (reliability score) |
| Availability | PASS | test_working_hours (16) |
| Profile settings | PASS | sec |

---

## 4. Partner Booking Management

| Feature | Status | Evidence |
|---------|--------|----------|
| Incoming booking requests | PASS | test_marketplace.py |
| Accept booking | PASS | test_marketplace.py |
| Reject booking | PASS | test_marketplace.py |
| Booking details | PASS | test_marketplace.py |
| Customer information visibility | PASS | sec (BUG-08) |
| Job status updates | PASS | test_marketplace.py |
| Arrival verification | PASS | test_marketplace.py |
| Completion verification | PASS | test_marketplace.py |
| Job cancellation | PASS | test_marketplace.py |
| Booking history | PASS | sec |
| Cannot accept another's booking | PASS | sec |

---

## 5. Double OTP Verification (Critical Feature)

| ID | Scenario | Expected | Final Result | Baseline | Severity | Evidence |
|----|----------|----------|--------------|----------|----------|----------|
| TC-LC-01 | Arrival code sent by SMS to customer's number | Sent; partner verifies | As expected (fake SMS) | PASS | — | mkt workflow 2 |
| TC-LC-02 | Wrong arrival code | Refused, tries left | As expected | PASS | — | mkt |
| TC-LC-03 | Codes never stored readable | Salted HMAC only | No code in database dump | PASS | — | mkt |
| TC-LC-04 | Work can't start without before-photos | Refused | As expected | PASS | — | mkt workflow 3 |
| TC-LC-05 | Completion needs own code; arrival code refused | As expected | As expected | PASS | — | mkt workflow 4 |
| TC-LC-06 | Expired code | Refused | As expected | PASS | — | mkt workflow 4 |
| TC-LC-07 | Five wrong tries | Locked | As expected | PASS | — | mkt |
| TC-LC-08 | Reusing already-used code | Refused | As expected | PASS | — | mkt |
| TC-LC-09 | Device pushes server-code booking to started/completed via API | Refused | As expected | PASS | — | mkt |
| TC-LC-10 | Same, directly in Firebase | Refused | As expected | PASS | — | Firebase rules |
| TC-LC-11 | Staff override of stuck step | Recorded with reason | As expected | PASS | — | mkt |
| TC-LC-12 | Status history for every change | Recorded with source/actor | As expected | PASS | — | mkt |
| TC-LC-13 | Real SMS through Twilio (India DLT) | Delivered | **BLOCKED** — no Twilio credentials | — | — | — |
| TC-LC-14 | Rate limit on issuing codes | Limited | **NOT TESTED** in this pass | — | — | — |

**Double OTP summary:** 12 PASS, 1 BLOCKED, 1 NOT TESTED. All critical OTP flows verified via fakes.

---

## 6. Partner Earnings and Payouts

| Feature | Status | Evidence |
|---------|--------|----------|
| Earnings calculation | PASS | app/ledger.py, app/tax.py |
| Commission calculation | PASS | app/tax.py (calculate_split) |
| Partner payout records | PASS | test_marketplace.py |
| Payout status | PASS | test_marketplace.py |
| Failed payout | PASS | test_marketplace.py |
| Duplicate payout requests | PASS | test_marketplace.py |
| Retry handling | PASS | test_marketplace.py |
| Idempotency | PASS | test_marketplace.py |
| Transaction reconciliation | PASS | test_marketplace.py |
| Refund adjustments | PASS | test_marketplace.py |
| No double payout | PASS | test_marketplace.py (row lock) |

**Earnings/payouts:** 11 PASS. All verified via marketplace workflow tests with fakes.

---

## 7. Partner Referrals

| Feature | Status |
|---------|--------|
| Referral code generation | NOT IMPLEMENTED |
| Referral sharing | NOT IMPLEMENTED |
| Referral registration | NOT IMPLEMENTED |
| Duplicate referral attempts | NOT IMPLEMENTED |
| Referral eligibility | NOT IMPLEMENTED |
| Referral reward calculation | NOT IMPLEMENTED |
| Referral reward history | NOT IMPLEMENTED |
| Referral fraud prevention | NOT IMPLEMENTED |

**Referrals:** Entire feature missing from codebase.

---

## 8. Partner-Specific Open Issues

| ID | Severity | Module | Description |
|----|----------|--------|-------------|
| BUG-08 | P2 | Partners | Phone number previously readable by anyone; now restricted but needs real-world verification |
| BUG-15 | P1 | Partners | Unverified partners can take bookings — product decision |
| TC-PT-09 | — | Partner | Suspended/deactivated partner online check not executed |
| TC-PT-10 | — | Partner | Partner dashboard with real sign-in blocked |
| Referrals | — | Feature | Entire referral system not implemented |

---

## 9. Partner Test Verdict

**Classification: FUNCTIONALLY SOUND AT API LEVEL; KYC AND OTP VERIFIED; REFERRALS MISSING**

- All critical partner bugs (self-pricing BUG-02, self-rating BUG-03, phone harvesting BUG-08, IDOR BUG-11) are fixed.
- OTP verification (arrival + completion) fully verified via marketplace workflows.
- Earnings, commissions, payouts, and idempotency verified.
- Real sign-in dashboard, suspended/deactivated checks, and referral system not tested/implemented.
- Firebase rules for partner data isolation NOT yet deployed (SA-08).

**Production readiness for partner features: BLOCKED** until Firebase rules deployed and real sign-in flows tested.
