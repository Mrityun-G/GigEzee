# Payment Security Test Report — GigEzee

**Source:** `reports/PAYMENT_TEST_REPORT.md`, `reports/security-2026-12-06/PAYMENT_SECURITY_REPORT.md`, `reports/TEST_CASES.md` (Section 8), `reports/BUG_REPORT.md`  
**Mode:** READ-ONLY — source inspection + automated test results with fakes  
**Real money:** NEVER transferred (per safety rules)

---

## 1. Payment Flow Architecture

```
Customer pays after job complete (NOT at booking — product decision)
    │
    ├── POST /payments/create-order ────→ Razorpay order for SERVER's bill
    │                                         (device cannot set amount — BUG-02 fixed)
    │
    ├── POST /payments/verify ───────────→ Razorpay HMAC-SHA256 signature check
    │                                         (constant-time comparison)
    │                                         Re-reads payment from Razorpay; amount + order must match
    │
    ├── POST /payments/webhook ──────────→ HMAC on raw body before parsing
    │                                         Event IDs recorded once; replays ignored
    │                                         503 when no secret configured
    │
    └── POST /payments/failed ───────────→ Recorded; Razorpay raw error not shown to customer
```

**Ledger:** `financial_ledger` — append-only (Postgres trigger refuses UPDATE/DELETE); every journal balances; payment posted once (unique `entry_ref`).

---

## 2. Money Split Calculation (Verified)

`calculate_split` with commission 10%, trust fee ₹20:

| Input | Service Price | Commission | Partner | GigEzee Share |
|-------|--------------|------------|---------|---------------|
| ₹1,000 service, ₹1,020 bill | ₹1,000 | ₹100 | ₹900 | ₹120 |
| + ₹250 approved part (₹1,270 bill) | ₹1,000 | ₹100 | ₹1,150 | ₹120 |

- GST: charged only when GSTIN set; goes on top of everything; split equally into CGST/SGST in whole paise (halves rounded up).
- Backend (`app/tax.py`) and frontend (`src/lib/tax.js`) use same arithmetic — verified in `test_gst_and_id_check.py`.
- New finance tables use `NUMERIC(14,2)`; Razorpay amounts are integer paise (`to_paise`).
- Original booking tables still use floating-point (BUG-22), rounded to paise where used.

---

## 3. Payment Test Results (Test Mode Only)

| ID | Scenario | Result | Evidence |
|----|----------|--------|----------|
| PAY-1 | Order amount equals server bill; order for less refused | PASS | sec, mkt |
| PAY-2 | Device can't set the bill (₹1 booking, lowered bill, self-priced/self-approved parts) | PASS (was FAIL at baseline) | sec, 12 checks (BUG-02) |
| PAY-3 | Forged checkout signature refused | PASS | mkt |
| PAY-4 | Payment re-read from Razorpay; amount/currency compared; authorised payment captured | PASS (fake Razorpay) | mkt |
| PAY-5 | Recorded once; balanced double-entry journal | PASS | mkt |
| PAY-6 | Webhook: bad signature refused and logged; replayed event id ignored | PASS | mkt |
| PAY-7 | Second payment for paid bill flagged as duplicate | PASS | mkt |
| PAY-8 | Failed payment recorded with Razorpay's reason | PASS | mkt |
| PAY-9 | Refund: support raises, finance approves, Razorpay called, partner recovery, booking marked Refunded | PASS | mkt |
| PAY-10 | Payout: approval required, bank masked for non-finance, UTR, nothing owed after | PASS | mkt |
| PAY-11 | Withdrawal can't be paid twice (row lock, jobs linked to withdrawal) | PASS | mkt |
| PAY-12 | Integrity: every paid booking in ledger; trial balance holds; money held reconciles | PASS (test data) | mkt, live |
| PAY-13 | Razorpay test keys valid | PASS | `GET /v1/orders?count=1` returned 200 |
| PAY-14 | Real test-mode checkout, webhook delivery, refund, RazorpayX payout | **BLOCKED** | Needs isolated backend + public webhook address + test card |
| PAY-15 | Refund approved by second person | NOT IMPLEMENTED | BUG-26 |
| PAY-16 | Discounts/coupons | NOT IMPLEMENTED | Column exists, no logic |
| PAY-17 | Cash on phone bookings | NOT TESTED | — |

**Payment summary:** 13 PASS, 1 BLOCKED (live), 3 NOT IMPLEMENTED/NOT TESTED.

---

## 4. Payment Security Controls Verified

| Control | Implementation | Verified |
|---------|---------------|----------|
| Amount from server, not device | `booking_sync.py` server bill | BUG-02 fixed; 12 regression checks |
| Razorpay HMAC-SHA256 signature | `razorpay_client.py` constant-time comparison | mkt workflow |
| Webhook HMAC on raw body | `routers/payment.py` | mkt workflow |
| Webhook replay protection | Event IDs recorded once; replays ignored | mkt workflow (Scenario I) |
| Append-only ledger | Postgres trigger refuses UPDATE/DELETE | Direct SQL test |
| Unique entry_ref | Payment posted once | mkt workflow |
| Refund can't exceed payment | `routers/admin_finance.py` | mkt workflow |
| Fully refunded booking stays refunded | State machine | mkt workflow |
| `RAZORPAY_WEBHOOK_SECRET` set on Render | Verified 6 Dec: 400 to non-JSON body | Production check |

---

## 5. Payment-Specific Findings

| ID | Severity | Module | Description | Status |
|----|----------|--------|-------------|--------|
| BUG-02 | P0 | Booking sync / payments | Customer's phone decided the bill (₹1 bookings, lowered bills, self-priced parts) | FIXED |
| BUG-26 | P2 | Refunds | Person who raises a refund can approve it | OPEN (known; second approver setting available) |
| BUG-17 | P2 | Ledger | Live ledger empty (43 paid bookings unposted) | OPEN (manual backfill step) |
| PAY-14 | — | Real payments | Real test-mode checkout/webhook/refund/payout not executed | BLOCKED |

---

## 6. Before Taking Real Money (Manual Steps)

1. Razorpay dashboard: switch to **live** mode, create live keys.
2. Render: set `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET`.
3. Vercel: set `VITE_RAZORPAY_KEY_ID` (public key id only).
4. Razorpay → Webhooks (live mode): add `https://koodam-api.onrender.com/payments/webhook` with new secret; subscribe to `payment.captured`, `payment.failed`, `refund.processed`, `refund.failed`, transfer and payout events.
5. Render: set `RAZORPAY_WEBHOOK_SECRET`.
6. Render: set `GIGEZEE_ENV=production`.
7. Admin Portal: switch on second-person refund approval (SEC-11).
8. Make one small real payment and refund it; verify booking, ledger, and admin portal agree.

---

## 7. Payment Security Verdict

**Classification: SOUND AT CODE LEVEL; LIVE PAYMENTS NEVER EXERCISED**

- All payment security controls verified via automated tests with fakes (13 PASS).
- BUG-02 (self-pricing) fixed — device cannot set the bill.
- Append-only ledger, HMAC verification, replay protection all confirmed.
- **CRITICAL:** Real Razorpay live keys, webhook, and end-to-end payment never tested (PAY-14 BLOCKED).
- **OPEN:** Self-approved refunds (BUG-26) — second approver setting available but not enabled.
- **OPEN:** Live ledger not backfilled for 43 paid bookings (BUG-17).

**Production readiness for payments: BLOCKED** until live Razorpay keys configured, webhook tested, and one real payment+refund executed end-to-end.
