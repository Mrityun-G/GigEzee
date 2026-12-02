# GigEzee test plan

QA pass of 2 December 2026, branch `qa/full-test-pass`, created from `marketplace-admin-portal` at `971bfe6`.

## 1. System under test

| Part | Technology | Notes |
|---|---|---|
| Customer and partner app | React 18 + Vite, Capacitor for Android | One code base; the partner portal is chosen at build time |
| Admin portal | Same source (`src/admin`), built separately (`vite.admin.config.js`) | Own Vercel project and domain |
| Backend | FastAPI + SQLAlchemy on Render | 200 routes across 29 routers |
| Database and files | Supabase Postgres 17 and Supabase Storage | The backend owns the tables; the browser never reads them |
| Sign-in | Firebase Authentication (Google, email and password); Supabase OAuth for Google on the web | ID tokens verified by the backend |
| Live booking relay | Firebase Realtime Database | `orders`, `bookingRequests`, `chats`, `calls`, `orderVerifications`, `partnerOwners` (new) |
| Payments | Razorpay Orders, webhook, Route, RazorpayX | Test keys in `backend/.env` |
| Messages | Twilio SMS, SMTP | Not configured locally |

**Roles**
- **Customer** (MEMBER) and **partner** (PARTNER).
- **Staff:** Super Admin, Admin, Finance, Operations, Support, Viewer. Staff come from `GIGEZEE_ADMIN_EMAILS` or `admin_staff`, never from the user's role.

## 2. Safety rules followed

- Every write test ran on throwaway databases: in-memory SQLite, or a local Postgres made by `pgserver`.
- The live database was opened only inside `READ ONLY` transactions, for metadata and counts. Live Supabase and Firebase were probed only with the public key that ships in the app, using HEAD and GET.
- Razorpay: test keys only, one read-only request.
- No production record was created, changed or deleted. No push, deploy or Firebase rules deployment was done.
- Secrets were never printed. Environment files were inspected for names and "set or empty" only.

## 3. Approach

1. **Inspect:** the repository, the docs, a route inventory with the authorization each route resolves, and the Firebase rules.
2. **Baseline:** `npm test`, 11 steps, 593 checks, all passing.
3. **Probe:** read-only checks of live RLS, grants, policies, storage, data integrity and Firebase.
4. **Attack:** a new suite that tries each suspected weakness, plus sweeps over every route as each kind of caller. Run against the unchanged code first (25 of 45 checks failed).
5. **Fix:** one area at a time, each with its regression check. Re-run the affected suites, then everything.
6. **Postgres:** the marketplace suite and the migrations on a real local Postgres; a backend start-up on an empty database.
7. **Firebase:** rules tests on the emulator with five separate sign-ins.
8. **Browser:** Playwright against the seeded demo API (admin portal) and the customer app's public screens.
9. **Report:** this folder.

## 4. Scope

| In scope, executed | In scope, blocked (reason) |
|---|---|
| Backend: every router, authorization, validation, money, codes, evidence, refunds, payouts, disputes | Real Google and password sign-in, reset, logout (would need accounts in the production Firebase project) |
| Firebase rules | Signed-in customer and partner screens in a browser (same reason) |
| Supabase schema and RLS (live, read-only) | Supabase Storage uploads and signed links (no isolated project) |
| Admin portal in a browser | Razorpay checkout, webhook delivery, refunds and payouts end to end (needs a public staging backend) |
| Public customer screens at five screen sizes | Twilio SMS and SMTP (not configured) |
| | Load and performance testing (no isolated environment) |

## 5. Exit criteria (brief, Part 20)

They are tracked in `FINAL_QA_REPORT.md` §4. The application is **not** declared production-ready while any critical test is failed or blocked.
