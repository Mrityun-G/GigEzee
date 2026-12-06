# GigEzee security audit (6 December 2026)

Branch `security/audit-2026-12-06`, from `main` at `ba99b02`. This is the third security pass, after the QA pass (`reports/`, 2 Dec) and the hardening pass (`reports/hardening/SECURITY_AUDIT.md`, 3 Dec). It looked for what those missed, fixed what could be fixed safely, and documented the rest.

## Reports in this folder

| Report | What it covers |
|---|---|
| `VULNERABILITY_REPORT.md` | Every finding: file, function, explanation, impact, safe reproduction, fix and verification |
| `SECURITY_IMPLEMENTATION_REPORT.md` | Every change, why, and how to undo it |
| `SECURITY_TEST_REPORT.md` | Every test run, with numbers, including a before/after control |
| `DATABASE_RLS_REPORT.md` | Supabase RLS, Firebase Realtime Database and Storage rules; each rule change documented |
| `API_SECURITY_REPORT.md` | All 210 routes, the 17 public ones reviewed, headers, OWASP API Top 10 |
| `PAYMENT_SECURITY_REPORT.md` | Razorpay flow, the ledger, and what's needed before real money |
| `FILE_UPLOAD_SECURITY_REPORT.md` | Uploads through the API and straight to Firebase Storage |
| `DEPLOYMENT_SECURITY_CHECKLIST.md` | The manual steps, in order, with checks |
| `INCIDENT_RESPONSE_PLAN.md` | What to do when something goes wrong |
| `PRODUCTION_READINESS_REPORT.md` | Go / not-yet, by stage |

## Scope and method

**In scope:**
- the customer and partner web app (also wrapped as the Android app);
- the admin portal;
- the FastAPI backend;
- Supabase (Postgres and Storage);
- Firebase (Auth, Realtime Database, Storage);
- Razorpay;
- build and hosting settings;
- dependencies;
- git history.

**How:**
- **Read-only audit first.** Code review; an inventory of every route by parsing the source; dependency scans (`npm audit`, `pip-audit`); a secret-pattern search across all of git history and inside the committed APKs; read-only `GET`s of public live pages and endpoints.
- **Then fixes,** in priority order, each with a test that fails on `main` and passes here.
- **Then the full suites:** regression, Firebase rules on the emulators, marketplace on a throwaway Postgres, builds, and browser end-to-end.

**Not done** (execution rules 9, 10 and 20):
- no write to any production system;
- no production account;
- no load test against production;
- no deploy.

## Counts

| | |
|---|---|
| Files covered by automated scans (secret patterns, logging, storage use) | 336 tracked text files; secret patterns across all **220 commits** |
| Files read by hand (in full or the relevant functions) | about 45, plus the 29 router modules parsed for the inventory |
| APIs inspected | **210 routes** inventoried; the **17 public** ones reviewed one by one |
| Tables and stores inspected | **40** Postgres tables, **8** Realtime Database trees, **3** Firebase Storage folders, **2** Supabase Storage buckets |
| Vulnerabilities found | **13**: 0 Critical, 2 High, 3 Medium, 4 Low, 4 Info |
| Fixed and verified | **6**: 1 High, 2 Medium, 2 Low, 1 Info (plus 1 functional bug, FB-01) |
| Open | **7**: 1 High (manual switch), 1 Medium (deploy), 2 Low (1 decision, 1 accepted), 3 Info |

## Findings

| ID | Severity | Finding | Status |
|---|---|---|---|
| SA-01 | High | Live GPS has no Realtime Database rule: deploying the repository's rules would stop live tracking | Fixed |
| SA-07 | High | Old-app orders keep their arrival and completion codes where the partner can read them | Manual switch |
| SA-02 | Medium | Chat messages could be edited, deleted or posted as the other person | Fixed |
| SA-03 | Medium | Job photos and chat videos in Firebase Storage could be overwritten; folders listable; SVG accepted | Fixed |
| SA-08 | Medium | The repository's Firebase rules aren't deployed | Manual deploy |
| SA-04 | Low | Production builds print bookings (names, phones, addresses) to the browser console | Fixed |
| SA-05 | Low | `@grpc/grpc-js` advisories (5 High in `npm audit`) | Fixed |
| SA-09 | Low | Old APKs in a public repository | Owner's decision |
| SA-10 | Low | `tar`, `glob` and `minimatch` advisories in the Capacitor CLI | Accepted |
| SA-06 | Info | Ledger trigger function without a fixed `search_path` | Fixed |
| SA-11 | Info | Web app CSP doesn't restrict scripts | Recommendation |
| SA-12 | Info | A TURN credential would ship in the app if one were configured | Recommendation |
| SA-13 | Info | Firebase email-enumeration protection not verified | Manual check |

**Checked and found sound** (beyond the earlier passes' list in `reports/hardening/SECURITY_AUDIT.md`):
- upload type checks on every API upload route;
- no `SECURITY DEFINER` functions;
- RLS applied to every table on every start;
- password-reset screens don't reveal which emails have accounts;
- the 17 public routes;
- live API and admin portal headers;
- no secrets in git history or the APKs;
- `/config` exposes only public settings;
- CORS allows exactly the two live sites.

## Test results

| | Executed | Passed | Failed |
|---|---|---|---|
| Regression (`npm test`: build plus 12 suites) | 754 | 754 | 0 |
| Firebase rules (database 76, Storage 18) | 94 | 94 | 0 |
| Marketplace on real Postgres | 192 | 192 | 0 |
| Ledger trigger SQL, production-build log check | 4 | 4 | 0 |
| **Total** | **1,044** | **1,044** | **0** |
| Browser end-to-end | 12 | 11 | 1 |

- **End-to-end:** the one failure is the dev server compiling the first screen too slowly on this machine. It fails the same way, twice over, with `main`'s configuration (`SECURITY_TEST_REPORT.md` §5).
- **Control:** the new rules tests fail 19 times against `main`'s rules, showing they detect the flaws fixed here.

## Remaining risks

1. **Old app builds** (SA-07, SA-09): partners on them can confirm their own jobs. This closes with `require_server_otp` = 1 and `legacyClients` = `false`, once those builds are gone.
2. **Rules not live** (SA-08): until deployed, production runs whatever Firebase rules were last deployed.
3. **Real payments untested**: never run against live Razorpay.
4. **Staff 2FA optional**: until `admin_mfa_required` is set.
5. **`profile-photos` open to uploads** (SEC-18): until `002_storage_policies.sql` is run.
6. **Build-tool advisories** (SA-10) and a **script-permissive CSP** (SA-11): low, accepted for now.

## Manual configuration required

All of it is in `DEPLOYMENT_SECURITY_CHECKLIST.md`, in order:

| Where | Step |
|---|---|
| GitHub | Merge this branch |
| Terminal | Partner-owner backfill |
| Terminal | Deploy the database and Storage rules |
| Firebase console | Email enumeration protection |
| Render | `GIGEZEE_ENV=production` |
| Supabase | Run `002_storage_policies.sql` |
| Platform Settings | 2FA, second refund approver, verified partners |
| Razorpay | Live keys and webhook |
| Later | Rebuild or untrack the APKs; `require_server_otp` = 1; `legacyClients` = `false` |

## Deployment steps

1. Merge the pull request. Render and Vercel deploy `main`. **Check:** the live bundle has no `PARTNER BOOKING DATA`, and Render logs "Marketplace schema is up to date".
2. Run the backfill (dry run, then `--apply`).
3. `npx firebase-tools@13 deploy --only database --project koodam-5c95e`, then `--only storage`. **Check on a test booking:** live GPS, chat both ways, codes and a chat video.
4. Set `GIGEZEE_ENV=production` on Render. **Check:** no `CONFIG` errors, and `/docs` returns 404.
5. Continue with checklist D–G.

**Rollback:** each rules file can be redeployed from git (or from the Firebase console's history). The code changes are small and listed with their undo in `SECURITY_IMPLEMENTATION_REPORT.md`.
