# GigEzee go-live checklist

The code changes are done. These are the steps that can only be done in
a dashboard or against the live database, so they are not in the repo.
Work down the list; nothing below depends on anything above it except
where it says so.

---

## 1. Close the Supabase REST API  *(do this first)*

Supabase publishes a REST endpoint for every table in `public` and
serves it to anyone with the anon key — which ships inside the app
bundle and the APK. Until this runs, names, emails, phone numbers,
addresses, bookings and KYC rows can be read with a key that is public
by design.

```bash
cd backend
python migrations/002_row_level_security.py --dry-run   # see what it will do
python migrations/002_row_level_security.py
```

It only turns row level security on and revokes the browser roles'
grants — it changes no data and is safe to re-run. The backend connects
as the tables' owner, and an owner bypasses RLS, so the API carries on
working.

Then confirm, in the Supabase dashboard under **Advisors → Security**,
that nothing is still flagged as publicly readable.

## 2. Lock the avatar bucket

Uploads now go through `POST /users/me/avatar`, so the browser needs
read access only.

Supabase dashboard → **SQL Editor** → paste and run
`backend/migrations/002_storage_policies.sql`.

The last statement prints the surviving policies: there should be
exactly one, the readable one.

## 3. Deploy the Firebase rules

The Realtime Database holds live GPS and the safety PIN for every job in
progress, and Storage holds the Aadhaar, PAN and Voter ID scans. If
either is still in test mode, both are open to the whole internet.

```bash
npm install -g firebase-tools   # once
firebase login
firebase deploy --only database,storage
```

Check the result in the Firebase console: **Realtime Database → Rules**
should no longer warn that the database is public.

> Since the December 2026 QA pass the rules let only the customer and
> the partner on a booking see its request, order, chat and call. They
> depend on `partnerOwners/`, which the backend writes, so deploy them
> **after** the backend and the backfill script, in the order given in
> `reports/FINAL_QA_REPORT.md` §6. Orders from older app versions keep
> the old any-signed-in-user rule until `rulesConfig/legacyClients` is
> set to `false` in the console.

## 4. Set the backend environment variables

On Render, **Environment** → add anything missing from
`backend/.env.example`. Two that matter:

- `GIGEZEE_ADMIN_EMAILS` — without it every `/admin/*` endpoint returns
  403 to everyone, including you.
- `ALLOWED_ORIGINS` — the deployed frontend URL, or the browser blocks
  every call.

`config.py` still reads the pre-rename `KOODAM_*` names as a fallback,
so a stale environment keeps working, but rename them to `GIGEZEE_*`
when convenient.

## 5. Set the frontend environment variables

On Vercel, **Settings → Environment Variables** — see `.env.example`.
Optional but recommended:

- `VITE_GA_MEASUREMENT_ID` — turns analytics on. Unset means none load.
- `VITE_APP_VERSION` — set to the commit sha so a crash report names the
  build it came from.
- `VITE_SENTRY_DSN` — only if you want crashes forwarded to Sentry as
  well as to `/client-errors`.

Remember `.env.production` for the APK: it is what the Android build
talks to, and Vercel does not read it.

## 6. Schedule database backups

Supabase's own snapshots are the provider's copy on the provider's
schedule. Add one you control — Render **Cron Job**, daily:

```
cd backend && python scripts/backup_database.py --out /data/backups
```

Attach a disk at `/data` so the files survive a deploy. Check it works
first with `python scripts/backup_database.py --check`, which only reads.

Use `--format sql` if the image has `pg_dump`; that archive is the one
you can actually restore from. **Restore the backup once into a scratch
database.** An untested backup is not a backup.

## 7. Turn on Firebase email templates

Sign-up now sends a verification email and password reset sends a real
one. In the Firebase console → **Authentication → Templates**, set the
sender name and the action URL to your domain, otherwise the emails
arrive branded as a Firebase project and land in spam.

## 8. Before the Play Store build

- `capacitor.config.json` now says `in.gigezee.app` — the old value was
  `com.example.app`, which the Play Console rejects. Changing it means
  this is a new app listing, so do it before the first upload, not after.
- The store listing needs a link to a public privacy policy page. The
  in-app one is at Settings → Terms & Privacy Policy; it needs a web URL
  too.
- Data safety form: GigEzee collects name, email, phone, address and
  location; partners also submit identity documents. Account deletion is
  in Settings → Delete Account, which the form asks about.

## 9. The admin dashboard

The staff dashboard is at **`/admin`** on the web app (e.g.
`https://your-site.vercel.app/admin`). It has 18 sections: overview,
database explorer, users and partners, services, bookings, money, trust
and safety, AI, locations, notifications, marketing, support, emergencies,
reports, system monitoring, staff and permissions, and settings.

- **Who gets in.** Everyone in `GIGEZEE_ADMIN_EMAILS` is an *owner*. Owners
  add everyone else under **Admin & Permissions** with a role (Admin,
  Finance, Support or Viewer); the role decides what they can change, and
  the server checks it on every request.
- **Verified email only.** Staff access needs the sign-in email to be
  verified. Google accounts always are; email-and-password staff click the
  link Firebase sends. Staff already using the in-app staff screen must
  sign in again once after this update, which records that their email is
  verified.
- **Google sign-in on the dashboard** opens Google in a pop-up, which
  Firebase only allows on listed domains: Firebase console →
  **Authentication → Settings → Authorized domains** → add the Vercel
  domain. Email and password works without it.
- **Firebase service account.** Booking chats, the live order view and
  "Refresh sign-in methods from Firebase" read Firebase, so Render needs
  `FIREBASE_SERVICE_ACCOUNT` and `FIREBASE_DATABASE_URL` (the same ones
  phone booking uses). Without them those three say so; nothing else is
  affected.
- **New tables** (`admin_staff`, `admin_audit_log`, `user_sign_ins`) are
  created on the next deploy with row level security already on. Re-run
  step 1 afterwards anyway: its list now covers every table.
- **Audit trail.** Every change staff make, and every time they open an ID
  document, a booking chat, a raw table or a report download, is recorded
  with who, when and from where.
- **Try it locally without touching real data:**
  `cd backend` → `.venv\Scripts\python tests\dev_admin_demo.py`, then in
  the project folder run the dev server with `VITE_ADMIN_DEMO=1` and
  `VITE_BACKEND_URL=http://127.0.0.1:8011`, and open
  `http://localhost:5173/admin.html`. It uses made-up data on a throwaway
  SQLite file.

## 10. The marketplace upgrade

Job verification codes on the server, evidence, payments ledger, refunds,
disputes and the separate admin portal. Details are in
`docs/MARKETPLACE-ARCHITECTURE.md`, `docs/ADMIN-PORTAL.md` and `docs/API.md`.
Do these in order.

1. **Back up the database** (step 6) before deploying the new backend.
2. **Backend environment on Render:** add `GIGEZEE_SECRET_KEY`,
   `RAZORPAY_WEBHOOK_SECRET`, and make sure `FIREBASE_SERVICE_ACCOUNT` and
   `FIREBASE_DATABASE_URL` are set: the server writes verified steps to the
   live orders, and new bookings only use server codes when it can. Add
   the Twilio and SMTP values if codes and updates should go by SMS and
   email. See `backend/.env.example`.
3. **Deploy the backend.** On start it applies
   `backend/migrations/003_marketplace.sql`: new tables, columns,
   constraints, the ledger's append-only trigger and row level security.
   It is idempotent. If the storage section can't run with the backend's
   database role, the log says so: paste section 8 of that file into the
   Supabase SQL editor once.
4. **Deploy the Firebase rules** (`firebase deploy --only database`). The
   previous rules file could not be deployed at all: it had a `"//"` key
   at the top level, which Firebase refuses. Test them first with
   `npm run test:rules` (needs Java).
5. **Razorpay webhook:** Dashboard → Settings → Webhooks → add
   `https://<api>/payments/webhook` with the secret from step 2 and the
   events listed in `backend/.env.example`.
6. **Ledger history:** in the portal, Financial Ledger → Backfill history.
   It shows what it will post first and never posts anything twice.
7. **Admin portal:** create its Vercel project (docs/ADMIN-PORTAL.md §5),
   add its domain to Firebase authorised domains and to `ALLOWED_ORIGINS`.
8. **Ship the apps.** Bookings made by the updated apps use server codes
   and evidence; older APKs keep working the old way. Once every phone runs
   the update, switch on Platform Settings → Require server codes for
   every booking.
9. **Check:** Data Integrity (More tools) should show every check OK.

---

## Still open

Honest list of what is not done:

- **Firebase order-level rules** — see the gap in step 3.
- **The rate limiter is per-process.** Fine on one Render instance; add
  Redis before scaling to more than one worker, or each worker allows
  the full quota on its own. The note is in `backend/app/rate_limit.py`.
- **Phone bookings keep the fixed arrival code** read out on the call, and
  are completed by the partner's cash confirmation, because the caller has
  no app to show a new code. SMS completion codes for them are a next step.
- **`GET /services/` and `GET /services/{id}` are public** on purpose —
  the service catalogue loads before sign-in and holds no personal data.
- **The bundle is 1.4 MB** (365 KB gzipped) in one chunk. Not a
  blocker, but a slow first load on a weak connection. Code-splitting
  the map and Razorpay would help most.
