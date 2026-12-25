# GigEzee Admin Portal: setup, roles and deployment

## 1. What it is

The admin portal is a separate web app for GigEzee staff. It has its own
build (`npm run build:admin`), its own Vercel project and its own domain,
for example `https://admin-gigezee.vercel.app`. It talks to the same
backend and the same Supabase database as the customer and partner apps.

The code is in `src/admin`. The customer app still contains `/admin` until
you set `VITE_ADMIN_PORTAL_URL`; from then on `/admin` on the customer
domain forwards to the portal.

## 2. How sign-in and access work

1. Staff sign in with Firebase (Google or email and password), the same
   accounts system the apps use.
2. The portal calls `POST /admin/session`. The backend checks the
   **verified** email on the Firebase token against the staff list and
   starts a server-side session. Only a SHA-256 of the session token is
   stored.
3. Every admin request needs the Firebase token **and** the session token
   (`X-Admin-Session`). The backend checks the role's permission on every
   endpoint; the screen hiding a button is only a convenience.
4. A session ends when the person signs out, after the idle limit (Platform
   Settings, default 30 minutes), after 12 hours in all, when a Super
   Admin ends it, or when the person is removed from staff.
5. Every change, and every time someone opens personal data (ID documents,
   evidence files, bank numbers, chats, raw tables, exports), is written to
   the audit log in the same transaction.

Somebody who is not on the staff list gets "No staff access", and every
admin endpoint returns 403 to them whatever URL they try.

## 3. Roles

| Role | Can |
|---|---|
| Super Admin | Everything, including staff, role permissions, sessions and the evidence retention purge. |
| Admin | Everything except managing staff. |
| Finance Admin | Payments, refunds (approve and send), partner payouts, ledger adjustments, reports. |
| Operations Admin | Partners and their verification, ID documents, bookings, evidence review, code overrides, services, customer suspensions, emergencies, reports. |
| Support Admin | Complaints and disputes, evidence review, raising refunds, emergencies, booking chats, notifications. |
| Viewer | Read-only. |

A Super Admin can adjust what Admin, Finance, Operations, Support and
Viewer can do under **Admin Users & Permissions → Roles & permissions**.
Two limits always hold: only Super Admins manage staff, and every role
keeps read access.

## 4. Making the first Super Admin

1. On Render, set `GIGEZEE_ADMIN_EMAILS` to your email (comma-separate
   several). Everyone listed is a Super Admin. Redeploy.
2. Open the portal and sign in with that email. Google accounts are
   verified already; an email-and-password account must click the
   verification link Firebase sends.
3. Add everyone else under **Admin Users & Permissions → Add staff**, with
   a role. They sign in with that email.

## 5. Deploying the portal on Vercel

> The portal now runs on Google Cloud ([DEPLOY-GOOGLE-CLOUD.md](DEPLOY-GOOGLE-CLOUD.md)),
> and `admin-portal/vercel.json` redirects every Vercel address there. To host
> it on Vercel again, remove `redirects` from that file first.

1. In Vercel, **Add New → Project**, import this repository again.
2. **Root Directory:** `admin-portal`. Leave the build settings alone;
   `admin-portal/vercel.json` installs and builds from the repository root
   and serves `admin-portal/dist`, whose page is `index.html`, so the
   portal opens at the root of its own domain.
3. **Environment variables** (Production and Preview):

   | Name | Value |
   |---|---|
   | `VITE_BACKEND_URL` | Your API, e.g. `https://gigezee-api-157592341372.asia-south1.run.app` (Cloud Run) |
   | `VITE_FIREBASE_API_KEY` … `VITE_FIREBASE_APP_ID` | The same seven Firebase values as the customer app |

   Don't set `VITE_ADMIN_PORTAL_URL` here. It belongs only in the customer
   app's project (step 7); on the portal a value that doesn't match its
   own address would send staff away to that address.

4. Deploy. Optionally add a custom domain such as `admin.gigezee.in`.
5. **Firebase console → Authentication → Settings → Authorized domains:**
   add the portal's domain, or Google sign-in is refused.
6. **Render → Environment:** add the portal's address to
   `ALLOWED_ORIGINS` (comma-separated with the customer app's), or the
   browser blocks its requests. Redeploy the API.
7. In the **customer app's** Vercel project, set `VITE_ADMIN_PORTAL_URL`
   to the portal address and redeploy. `/admin` there now forwards to the
   portal.

The portal is served with `noindex`, `X-Frame-Options: DENY`,
`no-store` caching for its page, HSTS and a restrictive permissions
policy (`admin-portal/vercel.json`).

## 6. Running it locally

The portal runs on its own address, separate from the customer app:

```
npm run dev:admin                       # http://localhost:5174/
```

With made-up data and no Firebase or Supabase, in two terminals:

```
cd backend
.venv\Scripts\python tests\dev_admin_demo.py          # demo API on :8011
```

```
# project folder, PowerShell
$env:VITE_ADMIN_DEMO="1"; $env:VITE_BACKEND_URL="http://127.0.0.1:8011"; npm run dev:admin
# open http://localhost:5174/
```

It is a desktop web layout: a fixed sidebar and wide tables from 1024
pixels up. On a phone the sidebar folds into a menu button.

## 7. The sidebar

1. Dashboard · 2. Customers · 3. Partners · 4. Partner Verification ·
5. Service Categories · 6. Bookings · Partner Requests · 7. Payments · 8. Partner Payouts ·
9. Financial Ledger · 10. OTP Verification Logs · 11. Service Evidence ·
12. Complaints & Disputes · 13. Refund Management · 14. Reviews & Ratings ·
15. Notifications · 16. Reports & Analytics · 17. Admin Users &
Permissions · 18. Audit Logs · 19. Platform Settings

**More tools** keeps the earlier dashboard's pages: Analytics Overview,
Finance Overview, Google Cloud Spending
([setup](DEPLOY-GOOGLE-CLOUD.md#10-spending-in-the-admin-portal)), Trust &
Safety, Emergencies, Support Center, Locations, AI Management, Marketing & Rewards, Data Integrity, Database Explorer and
System Monitoring.

## 8. Partner Requests

When no partner nearby is free, or none accepts in time, the request comes
here instead of ending. A red number in the sidebar says how many customers
are waiting, and a message appears wherever you are in the portal. **Turn on
desktop alerts** also shows them while you are in another tab. Super Admins
get an email or SMS too, when those are set up (`SMTP_*`, `TWILIO_*`).

1. **Find a partner** lists everyone who offers the job and is free then, at
   any distance: online ones first, then the nearest.
2. Call the partner to check they can go, then press **Link**. It becomes an
   accepted booking at once, and the customer and partner are both told.
3. If nobody can go, **Close without a partner** tells the customer.

A request closes by itself two hours after the time the customer asked for.
Linking and closing need the "Change bookings" permission (Super Admin,
Admin, Operations Admin) and are in the **Audit Logs**.

## 9. Adding a partner

Partners normally sign up in the partner app. For someone signed up in
person, **Partners → Add partner** (Super Admin, Admin and Operations
Admin) does it for them:

1. Enter their name, mobile number, their own email, years of
   experience and how far they travel. Tick the services they offer,
   with their own price if it differs from the catalog. Police-only
   services (Child Care) can't be ticked: they are added once the police
   certificate is approved.
2. Optionally attach Aadhaar, PAN, Voter ID and the police certificate.
   They go to **Partner Verification** like any upload, for approval
   there; all three ID documents are needed for the verified tick.
3. The server makes their Firebase email-and-password login, and the
   portal sends them a "choose your password" email. They then log in to
   the partner app with that email. If the email doesn't arrive, they use
   "Forgot password" on the partner login.

This needs `FIREBASE_SERVICE_ACCOUNT` on the backend; without it the form
says so and nothing is saved. Adding a partner, and every document staff
upload for one, is in the **Audit Logs** (`partner.create`,
`document.upload`). An email that already has an account, or belongs to
a staff member, is refused.
