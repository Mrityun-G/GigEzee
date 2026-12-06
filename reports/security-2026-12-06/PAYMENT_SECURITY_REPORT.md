# Payment security report (6 December 2026)

GigEzee takes payments through Razorpay Checkout and keeps its own append-only ledger. The live backend uses Razorpay **test** keys; no real money moves yet.

## 1. How a payment is protected

| Step | Route | Control |
|---|---|---|
| Open checkout | `POST /payments/create-order` | The amount comes from the server's bill, never from the device (QA BUG-02, SEC-02). One Razorpay order per bill, reused on every Pay tap (SEC-07) |
| Confirm payment | `POST /payments/verify` | Razorpay's HMAC-SHA256 signature, compared in constant time; then the payment is re-read from Razorpay and its amount and order must match |
| Cash | `POST /payments/cash` | The bill comes from the server's record, not the partner's phone (SEC-02) |
| Failure | `POST /payments/failed` | Recorded; Razorpay's raw error text isn't shown to the customer |
| Webhook | `POST /payments/webhook` | HMAC checked on the raw body before parsing; each event id recorded once, so replays are ignored; 503 when no secret is configured |
| Books | `financial_ledger` | Append-only (a Postgres trigger refuses `UPDATE` and `DELETE`); every journal must balance; a payment is posted once (unique `entry_ref`) |
| Refunds | admin routes | Need the Finance permission; can't exceed what was paid; second-person approval is available (SEC-11, switch on: manual) |

## 2. Verified today

| Check | How | Result |
|---|---|---|
| Forged checkout signature refused | `test_marketplace.py` | Pass |
| Webhook with a bad signature refused | `test_marketplace.py` | Pass |
| Replayed webhook ignored | `test_marketplace.py` | Pass |
| The same payment by checkout and webhook is recorded once | `test_marketplace.py` | Pass |
| A refund can't exceed the payment; a fully refunded booking stays refunded | `test_marketplace.py` | Pass |
| Ledger journals balance; payouts and refunds are in the ledger; no over-refunds | `test_marketplace.py` (integrity checks) | Pass |
| Support staff can't read webhooks | `test_marketplace.py` | Pass |
| The ledger refuses `UPDATE` and `DELETE` | Direct SQL on a throwaway Postgres, after this audit's change to the trigger function | Both refused |
| The whole marketplace suite on real Postgres | `GIGEZEE_TEST_DATABASE_URL` set to a local throwaway database | 192/192 |
| `RAZORPAY_WEBHOOK_SECRET` is set on Render | A non-JSON body to `/payments/webhook`: 400 "Body isn't JSON" means a secret is set (503 would mean none). No side effects | Set (checked earlier on 6 Dec) |

Razorpay was not called for real: the suites use a stand-in, and the payment checks run against it.

## 3. Found today

No new payment vulnerability. SA-06 (the ledger trigger's `search_path`) is hygiene on the function that guards the ledger, and is fixed.

## 4. Before taking real money (manual)

1. In the Razorpay dashboard, switch to **live** mode and create live keys. On Render, set `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET`. On Vercel, set `VITE_RAZORPAY_KEY_ID` (the key id is public; the secret never leaves Render).
2. In Razorpay → Webhooks (live mode), add `https://koodam-api.onrender.com/payments/webhook` with a new secret. Put the same secret in Render's `RAZORPAY_WEBHOOK_SECRET`. Subscribe to `payment.captured`, `payment.failed`, `refund.processed`, `refund.failed` and the transfer and payout events the backend handles.
3. Set `GIGEZEE_ENV=production` on Render. The server then refuses to start without the payment secrets.
4. Switch on second-person refund approval in Platform Settings (SEC-11).
5. Make one small real payment and refund it. Check that the booking, the ledger and the admin portal's Payments and Refunds pages agree. This has never been done against real Razorpay (`reports/PAYMENT_TEST_REPORT.md`).
