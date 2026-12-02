# GigEzee payment test report

QA pass of 2 December 2026.

**Ground rules**
- Razorpay **test mode only**. The configured keys are `rzp_test_` keys; checked by prefix without printing them.
- No real charge, refund or payout was made.
- Nothing was written to Razorpay during this pass.

## 1. How money flows

1. Payment is taken **after** the job is verified complete. Taking it at booking is a product decision (see the delivery doc).
2. `POST /payments/create-order` opens a Razorpay order for the **server's** bill.
3. `POST /payments/verify` and the webhook record a captured payment once and post a balanced journal to `financial_ledger`.
4. The partner's share joins their balance. They withdraw through Razorpay Route or RazorpayX, or staff pay it by hand with a UTR.
5. Refunds are raised by support, approved by finance, and recovered from the partner.

## 2. Calculations

`calculate_split` was run with the brief's example (commission 10%, trust fee ₹20):

| Input | Service price | Commission | Partner | GigEzee share |
|---|---|---|---|---|
| ₹1,000 service, ₹1,020 bill | ₹1,000 | **₹100** | **₹900** | ₹120 (commission + trust fee) |
| The same, plus a ₹250 approved part (₹1,270 bill) | ₹1,000 | ₹100 | ₹1,150 (the part goes to the partner) | ₹120 |

- **GST:** charged only while a GSTIN is set. It goes on top of everything (service, trust fee, approved parts) and is split equally into CGST and SGST, in whole paise with halves rounded up. The backend (`app/tax.py`) and the app (`src/lib/tax.js`) use the same arithmetic. That is tested in `test_gst_and_id_check.py` and in the new sync check "an approved part is taxed at the booking's rate".
- **Exact money:** the new finance tables use NUMERIC(14,2); Razorpay amounts are integer paise (`to_paise`). The original booking tables still store floating-point rupees (BUG-22), rounded to paise wherever they are used.

## 3. Results

| ID | Scenario | Result | Evidence |
|---|---|---|---|
| PAY-1 | Order amount equals the server bill; an order for less is refused | PASS | sec, mkt |
| PAY-2 | **The device can't set the bill** (₹1 booking, lowered bill, self-priced or self-approved parts) | FAIL at baseline, **PASS after fix** (BUG-02) | sec, 12 checks |
| PAY-3 | Forged checkout signature refused | PASS | mkt |
| PAY-4 | Payment re-read from Razorpay; amount and currency compared; authorised payment captured | PASS (fake Razorpay) | mkt |
| PAY-5 | Recorded once; balanced double-entry journal | PASS | mkt |
| PAY-6 | Webhook: bad signature refused and logged; replayed event id ignored (Scenario I) | PASS | mkt |
| PAY-7 | Second payment for a paid bill flagged as a duplicate | PASS | mkt |
| PAY-8 | Failed payment recorded with Razorpay's reason (checked with Razorpay first) | PASS | mkt |
| PAY-9 | Refund: support raises, finance approves, Razorpay called with our reference, partner recovery, booking marked Refunded | PASS | mkt |
| PAY-10 | Payout: approval required, bank numbers masked for non-finance staff, paid with UTR, nothing owed afterwards | PASS | mkt |
| PAY-11 | Withdrawal can't be paid twice (row lock, jobs linked to the withdrawal) | PASS by code review and suite; not load-tested | mkt |
| PAY-12 | Integrity: every paid booking in the ledger, trial balance holds, money held reconciles | PASS on test data; **live ledger empty** (BUG-17) | mkt, live |
| PAY-13 | Razorpay test keys valid | PASS: read-only `GET /v1/orders?count=1` returned 200 | this pass |
| PAY-14 | Real test-mode checkout, webhook delivery, refund, RazorpayX payout | **BLOCKED**: needs an isolated backend reachable by Razorpay (a public webhook address) and a browser checkout with a test card | |
| PAY-15 | Refund approved by a second person | NOT IMPLEMENTED (BUG-26) | |
| PAY-16 | Discounts | NOT IMPLEMENTED: the column exists, no logic | |
| PAY-17 | Cash on phone bookings | NOT TESTED in this pass | |

## 4. To finish before launch

1. Deploy this branch's backend to a staging service with the test keys, then add the webhook in the Razorpay dashboard (test mode). The events are listed in `routers/payment.py`.
2. Pay one booking with a test card and check:
   - Payments shows one CAPTURED row;
   - the ledger journal balances;
   - the partner balance rises by the split.
3. Pay with a failing test card: one FAILED row with its reason.
4. Re-send the webhook from the dashboard: "duplicate".
5. Raise and approve a full refund, then a partial one; check Refunds and the ledger.
6. With RazorpayX test credentials, approve one withdrawal and confirm `payout.processed` updates it.
7. On live, after deploying: Data Integrity → rebuild the ledger for the 43 paid bookings (BUG-17).
