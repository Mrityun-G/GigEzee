# Incident response plan

What to do when something goes wrong: a leaked key, a hijacked staff account, payment fraud, exposed data. It is written for the GigEzee owner and whoever runs the platform with them. Keep a copy somewhere that doesn't depend on GigEzee's own systems.

## 1. First hour, any incident

1. **Write down** the time, what was noticed, and by whom. Keep a running log; everything below gets copied into it.
2. **Contain before investigating.** Rotate the key, revoke the session or close the rule first. Most steps below take minutes and can be undone.
3. **Preserve evidence.** Don't delete logs, rows or files. Export:
   - the admin portal's **Security Events** and **Audit Logs**;
   - Render's logs, which every request id (`X-Request-Id`) appears in.
4. **Decide the severity:**

| Level | Examples | Response |
|---|---|---|
| **Sev 1** | Secret key leaked publicly; customer data exposed; money moving that shouldn't | Contain at once, any hour. Assess legal reporting (§5) |
| **Sev 2** | One staff or partner account taken over; suspicious refunds; a rules mistake found before misuse | Contain the same day |
| **Sev 3** | A vulnerability report with no sign of misuse; probing in Security Events | Fix in the normal release cycle |

## 2. Where to look

| Source | What it tells you |
|---|---|
| Admin portal → **Security Events** | Forged payments and webhooks, wrong staff codes and lockouts, sign-ins from new addresses, rate limits hit, bursts of refused requests from one address |
| Admin portal → **Audit Logs** | Every staff action: who, what, when, from which address |
| Render → `koodam-api` → Logs | Every request; `SECURITY_EVENT` lines; crash traces by request id |
| Razorpay dashboard | Payments, refunds, webhook deliveries and failures |
| Firebase console | Auth sign-ins; Realtime Database usage spikes; rules history |
| Supabase dashboard | API and database logs; who connected |

## 3. Playbooks

### 3.1 A secret has leaked

Rotate it at the source, then update where the app reads it (Render → `koodam-api` → Environment), then redeploy.

| Secret | Rotate at | Watch out for |
|---|---|---|
| `RAZORPAY_KEY_SECRET` | Razorpay → Account & Settings → API Keys → regenerate | The key id changes too: update `RAZORPAY_KEY_ID` on Render and `VITE_RAZORPAY_KEY_ID` on Vercel, then redeploy both |
| `RAZORPAY_WEBHOOK_SECRET` | Razorpay → Webhooks → edit the webhook | Change both sides together. Webhooks refused in between are retried by Razorpay |
| `FIREBASE_SERVICE_ACCOUNT` | Google Cloud console → IAM → Service accounts → Keys: add a new key, update Render, **then delete the old key** | Deleting the old key is what actually locks the attacker out |
| `DATABASE_URL` (database password) | Supabase → Project Settings → Database → reset the password | The backend is down until Render has the new URL |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase → API keys | If the JWT secret is rotated, the public anon key changes too: update `VITE_SUPABASE_ANON_KEY` on Vercel and rebuild the web app and APKs; Google sign-ins are signed out |
| `GIGEZEE_SECRET_KEY` | Generate a new one: `python -c "import secrets; print(secrets.token_urlsafe(48))"` | **Every staff member's 2FA stops working.** Reset each one (Admin Users → reset two-step verification), and they set it up again. Codes and file links issued in the last few minutes stop working |
| `GIGEZEE_BACKUP_KEY` | Generate a new one | Old backups still need the old key: keep it offline, don't destroy it |
| `GNANI_API_KEY`, `TWILIO_AUTH_TOKEN` | The provider's dashboard | Nothing else |
| Firebase web config, Supabase anon key, Razorpay key id | Public by design | If abused, restrict the Firebase key in Google Cloud console (allowed sites and Android app) |

After rotating, search the git history and any chat or email where the key was pasted. Remove it, but assume it was copied.

### 3.2 A staff account is compromised

1. Admin portal → **Admin Users & Permissions**: remove or suspend the person. If their email is in `GIGEZEE_ADMIN_EMAILS` on Render, remove it there too.
2. Revoke their sessions (sessions list → revoke; API: `POST /admin/sessions/{id}/revoke`).
3. Reset their two-step verification (`POST /admin/staff/{email}/mfa/reset`), so the attacker's authenticator stops working.
4. Have them reset their Google or email password.
5. Read **Audit Logs** for everything that account did: refunds, payouts, setting changes, data exports. Reverse what can be reversed; refunds and payouts go through Razorpay.
6. If two-step verification wasn't required, set `admin_mfa_required` to `2`.

### 3.3 A customer or partner account is taken over

1. Firebase console → Authentication → find the user → **Disable account**.
2. Suspend the account in the admin portal (customer or partner page; API `POST /admin/users/{user_id}/suspend`), so they can't book or be booked.
3. Check their bookings, payouts and bank-account changes in the admin portal.

### 3.4 Payment fraud or money discrepancies

1. In Platform Settings, turn on `payout_approval_required` and `refund_second_approver`, so nothing more leaves without a second person.
2. Run the ledger integrity check (admin API `GET /admin/integrity`; also on the admin portal's finance pages): paid bookings missing from the ledger, over-refunds, duplicate payments.
3. Compare with Razorpay's dashboard for the same period.
4. Security Events: look for `payment.signature_invalid`, `payment.order_mismatch`, `payment.cash_bill_mismatch` and `webhook.signature_invalid`.
5. The ledger can't be edited or deleted; corrections are new ADJUSTMENT journals.

### 3.5 Booking data exposed through Firebase

1. **If people are actively reading other people's bookings:** deploy a lock-everything rules file. This stops the live booking features until fixed.
   ```
   {"rules": {".read": false, ".write": false}}
   ```
   `npx firebase-tools@13 deploy --only database --project koodam-5c95e`
2. **If the old-app rule is the hole:** set `rulesConfig/legacyClients` to `false` instead (old app builds lose access).
3. Fix the rule, add a test to `firebase/rules.test.cjs` that would have caught it, run `npm run test:rules`, and deploy.
4. Usage graphs in the Firebase console show how much was read and when.

### 3.6 Database damaged or wiped

1. Stop the damage: rotate the database password (§3.1).
2. Restore into a **new, empty** database, never over the damaged one:
   ```
   python scripts/restore_database.py --target <new url> --create-schema
   python scripts/restore_database.py --target <new url> --file <backup> --confirm-host <its host>
   ```
   It refuses a non-empty target and checks every table's row count against the backup.
3. Point Render's `DATABASE_URL` at the restored database.
4. Supabase's own daily backups are a second source (Supabase → Database → Backups).

### 3.7 The API is being flooded

Rate limits and the request guard shed load. Security Events shows `access.denied_burst` (many refused requests from one address) and `request.too_large`. Render's free plan has no autoscaling: if the service is overwhelmed, consider a paid plan, or put the API behind Cloudflare with rate rules (Render's edge is already Cloudflare-backed).

## 4. Talking to people

- **Customers and partners whose data was exposed:** say what happened, what data, what you've done, and what they should do. Keep it plain and fast.
- **Staff:** tell them what to watch for, such as phishing that follows a leak.
- Don't speculate publicly before the facts are known. Don't name individuals.

## 5. Legal reporting (India)

Confirm current obligations with a lawyer; this is a pointer, not advice.
- **CERT-In** (Directions of 28 April 2022) requires reporting specified cyber incidents, including data breaches and unauthorized access, **within 6 hours** of noticing them.
- The **Digital Personal Data Protection Act, 2023** requires telling the Data Protection Board and each affected person about a personal-data breach.

## 6. Afterwards

Within a week, write a short review:
- the timeline;
- the cause;
- what contained it;
- what will stop it happening again: a code fix with a test, a setting, or a monitoring rule.

Add the test to the matching suite, so the fix can't quietly regress.
