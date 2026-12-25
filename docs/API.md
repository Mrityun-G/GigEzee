# GigEzee API: marketplace endpoints

All endpoints take `Authorization: Bearer <Firebase ID token>`.
Admin endpoints (`/admin/...`) also need `X-Admin-Session: <token>` from
`POST /admin/session`. Errors are `{"detail": "message"}`, or
`{"detail": {"code": "...", "message": "..."}}` where the app needs to
tell cases apart. Times are UTC ISO strings ending in `Z`. Money is rupees.

The full, live schema is at `GET /docs` on the backend (FastAPI).

## Asking partners nearby

A customer's booking goes to every partner online within `job_radius_km`
(admin Platform Settings, 5 by default) who offers the job and is free then.
The first to accept is linked to it, and only then is there a booking.
`{order}` below is the `orderId` the first call returns.

| Method | Path | Who | What |
|---|---|---|---|
| POST | `/job-requests` | customer | Body `{"service_id", "latitude", "longitude", "area", "scheduled_at" (epoch ms), "scheduled_label", "duration_minutes"?, "booked_for"?, "expected_total"}`. Returns `{"order", "partners_notified"}`. With nobody free nearby, `partners_notified` is 0, `order.arranging` is true and staff find a partner. 409 when the price changed or another request is still waiting. |
| POST | `/job-requests/{order}/accept` | partner | 409 when another partner was first, or it was cancelled or timed out. |
| POST | `/job-requests/{order}/decline` | partner | When every partner has declined, staff take over (`arranging`). |
| POST | `/job-requests/{order}/cancel` | customer | Only until a partner accepts. |
| POST | `/job-requests/{order}/expire` | customer | Hands it to staff once its time is up (`ARRANGING`); `OPEN` when it isn't yet. The server also does this by itself. |
| GET | `/admin/job-requests` | staff | Everyone waiting for staff to find a partner. |
| GET | `/admin/job-requests/{order}` | staff | One of them, with the partners who offer the job and are free then, at any distance. |
| POST | `/admin/job-requests/{order}/assign` | `bookings` | Body `{"partner_id"}`. Makes an accepted booking and tells both. 409 when it already has a partner, was cancelled, or the partner isn't free any more. |
| POST | `/admin/job-requests/{order}/close` | `bookings` | Body `{"note"?}`. Nobody can go; the customer is told. |

## 1. Job verification (customer and partner apps)

`{order}` is the Firebase order id. These work for bookings in server
code mode (`verification_mode = SERVER`); others get 409.

| Method | Path | Who | What |
|---|---|---|---|
| GET | `/jobs/{order}/verification` | customer, partner | The job's state: stage times, live code expiry, evidence counts, requirements, notes. |
| POST | `/jobs/{order}/arrival/request` | partner | "I have arrived". Sends the customer an arrival code by SMS when SMS is on, and an in-app notice. |
| POST | `/jobs/{order}/arrival/code` | customer | Issues a fresh arrival code and returns it once: `{"code", "expires_at"}`. Sent with `Cache-Control: no-store`. |
| POST | `/jobs/{order}/arrival/verify` | partner | Body `{"code"}`. Verifies arrival; writes it to the live order. |
| POST | `/jobs/{order}/notes` | both | Customer: `problem_description` before work starts. Partner: `inspection_notes` until work starts, `completion_notes` until completion is requested. |
| POST | `/jobs/{order}/evidence` | both | Multipart: `file`, `stage` (BEFORE, DURING, AFTER, COMPLAINT), `category`, optional `notes`, `latitude`, `longitude`, `accuracy`, `captured_at`. JPEG, PNG, WebP up to 8 MB; MP4, WebM, MOV up to 40 MB. The file type is checked from its bytes. |
| POST | `/jobs/{order}/evidence/upload-link` | both | Body `{"stage", "content_type", "size"}`, for a video too big for one request. `{"direct": false}`: send it as usual. Otherwise send the file with the `method`, `url` and `headers` given, then call `POST /jobs/{order}/evidence` with `upload_id` in place of `file`. Staff: `/admin/evidence/bookings/{id}/upload-link`. |
| GET | `/jobs/{order}/evidence` | both | The job's files with 5-minute signed links. |
| POST | `/jobs/{order}/start` | partner | Needs verified arrival, the required before-service photos and inspection notes. |
| POST | `/jobs/{order}/completion/request` | partner | Needs the required after-service photos, completion notes and no unanswered extra-parts cost. Sends a separate completion code. |
| POST | `/jobs/{order}/completion/code` | customer | Issues a fresh completion code, returned once. |
| POST | `/jobs/{order}/completion/verify` | partner | Body `{"code"}`. Completes the booking; payment opens. |
| POST | `/jobs/{order}/partner-complaint` | partner | Body `{"category", "description"}`. One per job. |
| GET | `/jobs/{order}/partner-complaint` | partner | The partner's report on this job and its outcome. |
| GET | `/complaint-categories` | anyone | The complaint categories. |
| GET | `/evidence/{id}/file?expires&sig` | signed link | Serves a database-stored file (local development, or when the bucket couldn't be reached; other files use the bucket's signed URLs). |

Code errors carry a `code`: `WRONG_CODE` (with tries left), `EXPIRED`,
`LOCKED`, `NO_ACTIVE_CODE`, `RATE_LIMITED` (429), `NOT_ALLOWED` (409).

## 2. Payments

| Method | Path | Who | What |
|---|---|---|---|
| POST | `/payments/create-order` | customer | Unchanged contract. Now also records a payment attempt, and for server-code bookings requires a verified completion code. |
| POST | `/payments/verify` | customer | Unchanged contract. Signature, amount and currency are checked with Razorpay; the payment, its ledger journal and notifications are recorded once. |
| POST | `/payments/failed` | customer | Body `{"firebase_order_id", "razorpay_order_id", "razorpay_payment_id"}`. Recorded as failed only if Razorpay confirms it failed. |
| POST | `/payments/cash` | partner | Unchanged. Now also records the payment and its ledger journal. |
| POST | `/payments/webhook` | Razorpay | Verifies `X-Razorpay-Signature` (HMAC-SHA256 of the raw body with `RAZORPAY_WEBHOOK_SECRET`). Each `X-Razorpay-Event-Id` is processed once. Handles `payment.captured`, `payment.failed`, `refund.processed`, `refund.failed`, `payout.*`, `transfer.*`. |

## 3. Partner payouts

| Method | Path | Who | What |
|---|---|---|---|
| POST | `/payouts/partners/{id}/withdrawals` | partner | Unchanged. With `payout_approval_required` on, the withdrawal waits for finance. Jobs under investigation and refund recoveries are taken out of the balance. |
| POST | `/payouts/admin/withdrawals/{id}/approve` | finance | Sends a waiting withdrawal through Route or RazorpayX. 409 when neither is possible. |
| POST | `/payouts/admin/withdrawals/{id}/paid` | finance | Unchanged; now posts the payout to the ledger and tells the partner. |
| POST | `/payouts/admin/withdrawals/{id}/reject` | finance | Unchanged. |

## 4. Admin portal

### Sessions, staff and permissions

| Method | Path | Permission | What |
|---|---|---|---|
| POST | `/admin/session` | staff (by verified email) | Starts a session; returns the profile, `session_token`, `session_expires_at`, `session_idle_minutes`. |
| GET | `/admin/session` | any staff | The signed-in profile. |
| POST | `/admin/session/end` | signed in | Signs out: the session token stops working at once. |
| GET | `/admin/sessions` | staff | Live sessions, or history with `live_only=false`. |
| POST | `/admin/sessions/{id}/revoke` | staff | Body `{"reason"}`. |
| GET | `/admin/permissions` | any staff | Role matrix, defaults and customisations. |
| PUT | `/admin/permissions/{role}` | staff | Body `{"permissions": [...]}` or `{"permissions": null}` to reset. |

### Dashboard, reports, settings

| Method | Path | Permission | What |
|---|---|---|---|
| GET | `/admin/dashboard?days=30` | any staff | People, bookings, money, complaints, daily/weekly/monthly revenue, categories, partner performance, recent payments and activity. |
| GET | `/admin/cloud-spending` | finance | Free trial credit used and left, Google Cloud cost by day, month and service. `status` is `ready`, `waiting` (no costs from Google yet) or `not_set_up`. |
| GET | `/admin/reports` and `/admin/reports/{kind}?format=csv|xlsx&from&to` | export | New kinds: `transactions`, `refunds`, `ledger`, `revenue_daily`, `revenue_monthly`, `revenue_annual`, `service_earnings`, `partner_performance`, `customer_growth`, `booking_rates`, `verification`, `evidence`, `disputes`. |
| GET / PUT | `/admin/platform-settings` | any staff / settings | Code lifetime, tries, codes per hour, require server codes, evidence minimums and retention, refund window, payout approval, idle sign-out (Super Admin), SMS and email switches. PUT body `{"values": {key: number}}`; one bad value saves nothing. |
| GET | `/admin/integrity` | any staff | Cross-checks bookings, payments, ledger, refunds and payouts. |
| GET | `/admin/notification-deliveries` | any staff | SMS and email attempts, masked. |

### Bookings and verification

| Method | Path | Permission | What |
|---|---|---|---|
| GET | `/admin/bookings?lifecycle=DISPUTED` | any staff | Existing list, now filterable by lifecycle and showing it. |
| GET | `/admin/bookings/{id}/timeline` | any staff | Every status change, code event, evidence, payment, refund, payout and complaint step. |
| GET | `/admin/bookings/{id}/verification` | any staff | Code records (never the codes) and every attempt. |
| POST | `/admin/bookings/{id}/verification/{ARRIVAL|COMPLETION}/override` | verification_override | Body `{"reason"}` (10+ characters). Recorded as an override. |
| POST | `/admin/bookings/{id}/status` | bookings | Body `{"status": CANCELLED|DISPUTED|CLEAR_DISPUTE|COMPLETED, "reason"}`. Completing by hand also needs verification_override. |
| POST | `/admin/bookings/{id}/investigation` | bookings, trust or evidence | Body `{"open": true|false, "note"}`. Open investigations hold the payout. |
| GET | `/admin/verification/attempts` | any staff | OTP verification log with filters. |
| GET | `/admin/lifecycle` | any staff | Counts per lifecycle status. |

### Evidence

| Method | Path | Permission | What |
|---|---|---|---|
| GET | `/admin/evidence/bookings` | any staff | Search by booking or order id, name, phone, category, date, evidence status. |
| GET | `/admin/evidence/bookings/{id}` | any staff | The whole case (12 parts). File links only for the evidence permission. Audited. |
| GET | `/admin/evidence/{id}/url` | evidence | A 5-minute signed link. Audited. |
| POST | `/admin/evidence/{id}/review` | evidence | Body `{"action": APPROVE|REJECT|REQUEST_MORE|FLAG, "note"}`. A note is required except to approve. |
| POST | `/admin/evidence/bookings/{id}/review` | evidence | Body `{"action": APPROVE_ALL|REQUEST_MORE|FLAG, "note"}`. |
| POST | `/admin/evidence/bookings/{id}/upload` | evidence | Multipart `file`, `notes`. |
| POST | `/admin/evidence/purge` | staff | Body `{"dry_run"}`. Removes files past retention, skipping open cases. |

### Money

| Method | Path | Permission | What |
|---|---|---|---|
| GET | `/admin/transactions` | any staff | Every payment attempt with filters; summary and duplicate count. |
| GET | `/admin/ledger`, `/admin/ledger/summary` | any staff | Journal lines; account balances, partner balances, unbalanced journals. |
| POST | `/admin/ledger/adjustments` | ledger | Body `{"debit_account", "credit_account", "amount", "reason", "partner_id"?, "booking_id"?}`. |
| POST | `/admin/ledger/backfill` | ledger | Body `{"dry_run"}`. Posts pre-ledger payments and payouts once. |
| GET | `/admin/refunds` | any staff | Refunds with filters and summary. |
| POST | `/admin/refunds` | refunds or trust | Body `{"booking_id", "amount", "reason", "recover_from_partner"}`. |
| POST | `/admin/refunds/{id}/approve` | refunds | Online: sent through Razorpay with our reference as receipt. Cash: needs `manual_reference`. |
| POST | `/admin/refunds/{id}/reject` | refunds | Body `{"note"}`. |
| POST | `/admin/refunds/{id}/refresh` | refunds | Asks Razorpay about a refund still processing. |
| GET | `/admin/withdrawals`, `/admin/withdrawals/{id}/jobs` | any staff | Payout queue (full bank numbers for finance only, audited) and the jobs each covers. |
| GET | `/admin/webhooks` | finance | Received webhooks, including rejected ones. |

### People and disputes

| Method | Path | Permission | What |
|---|---|---|---|
| POST | `/admin/users/{id}/suspend`, `/restore` | customers | Body `{"reason"}`. Staff accounts can't be suspended. |
| GET | `/admin/partner-verification?stage=` | any staff | REGISTERED, DOCUMENTS_SUBMITTED, UNDER_REVIEW, VERIFIED, REJECTED. |
| POST | `/admin/partners/{id}/review/start` | partners | Marks documents as under review by you. Decide with the existing `/admin/partners/{id}/id-verification`. |
| GET | `/admin/disputes` | any staff | Customer and partner complaints together. |
| GET | `/admin/disputes/{CUSTOMER|PARTNER}/{id}` | any staff | One complaint with booking, evidence counts and history. |
| POST | `/admin/disputes/{kind}/{id}` | trust | Assign (`"me"` or an email), priority, category, note, resolution notes; partner complaints also take `status`. Customer complaints are decided with the existing `/admin/complaints/{id}/decide`. |
| GET | `/admin/reviews` | any staff | Reviews with rating filters, distribution and lowest-rated partners. |
