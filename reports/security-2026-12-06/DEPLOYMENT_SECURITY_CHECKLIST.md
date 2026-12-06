# Deployment security checklist

The order matters. Each step says where it's done and how to check it. ☐ = still to do as of 6 December 2026; ☑ = done and checked.

## A. Ship this branch

1. ☐ **Review and merge** the pull request for `security/audit-2026-12-06`.
   - Render (backend) and Vercel (web app) deploy `main` automatically.
   - **Check:** the live web app's JavaScript no longer contains `PARTNER BOOKING DATA`.
   - **Check:** Render's log shows "Marketplace schema is up to date" (that start also pins the ledger function's `search_path`).
2. ☐ **Rebuild the admin portal** if its Vercel project doesn't redeploy by itself (`npm run build:admin`; see `docs/ADMIN-PORTAL.md`).

## B. Firebase (after A, in this order)

3. ☐ **Partner-owner backfill:** links every partner to their Firebase sign-in, which the rules rely on. From `backend/`:
   ```
   .venv\Scripts\python scripts\backfill_partner_owners.py            (dry run: read the summary)
   .venv\Scripts\python scripts\backfill_partner_owners.py --apply
   ```
4. ☐ **Deploy the database rules:**
   ```
   npx firebase-tools@13 login
   npx firebase-tools@13 deploy --only database --project koodam-5c95e
   ```
   **Check, on a test booking:**
   - the customer sees the partner's live position;
   - chat works both ways;
   - the customer can still enter the arrival and completion codes.
5. ☐ **Deploy the Storage rules:**
   ```
   npx firebase-tools@13 deploy --only storage --project koodam-5c95e
   ```
   **Check:** a chat video sends and plays on the other phone.
6. ☐ **Email enumeration protection:** Firebase console → Authentication → Settings → User account management. It should be on (SA-13).

Don't do 4 before 1: the rules in `main` today have no live-GPS rule (SA-01).

## C. Render (backend)

7. ☑ `RAZORPAY_WEBHOOK_SECRET` set (checked 6 Dec: the webhook answers 400 to a non-JSON body, not 503).
8. ☑ `GIGEZEE_SECRET_KEY` set (in Render's list on 6 Dec). Its length, 32+ characters, is enforced once step 10 is done. **Never change it once staff have set up 2FA:** it encrypts their authenticator secrets.
9. ☑ `ALLOWED_ORIGINS` includes `https://koodam-app.vercel.app` and `https://gigezee-admin-portal.vercel.app` (6 Dec: a CORS preflight from each returns 200 with its own origin).
10. ☐ **`GIGEZEE_ENV=production`**, last, once 7–9 are in place. The server then refuses to start without its required settings and hides `/docs`.
    - **Check:** the deploy log has no `CONFIG` errors;
    - **Check:** `https://koodam-api.onrender.com/docs` returns 404.

## D. Supabase

11. ☐ Run `backend/migrations/002_storage_policies.sql` in the SQL editor. This replaces the policy that lets anyone upload any file to `profile-photos` (SEC-18).
12. ☐ Decide on the unknown table `print_job_files` (SEC-22). Don't drop it without checking what made it.

## E. Admin portal settings (Platform Settings)

13. ☐ **Two-step verification** (`admin_mfa_required`): `1` for Super Admins first, then `2` for all staff (SEC-05). Staff it applies to set up an authenticator app at their next sign-in.
14. ☐ **A second person approves refunds** (`refund_second_approver`) on (SEC-11).
15. ☐ **Only ID-verified partners can be booked** (`require_verified_partner`) on, after existing partners are verified (SEC-12).

## F. Once every phone runs the current app

16. ☐ **Rebuild and republish the APKs** from `main` (`npm run apk`), or stop shipping them from the repository (SA-09).
17. ☐ **`require_server_otp` = 1** in Platform Settings (SA-07).
18. ☐ **`rulesConfig/legacyClients` = `false`** in the Firebase console (Realtime Database → Data). Old app builds then lose access to bookings.

## G. Before real money

19. ☐ Razorpay live keys and a live webhook, then one real payment and refund (`PAYMENT_SECURITY_REPORT.md` §4).

## H. Keep doing

- Daily backups (`backend/scripts/backup_database.py`, encrypted with `GIGEZEE_BACKUP_KEY`), plus one test restore into an empty database (`scripts/restore_database.py`).
- `npm audit` and `pip-audit -r backend/requirements.txt` monthly.
- Read the admin portal's **Security Events** page weekly.
