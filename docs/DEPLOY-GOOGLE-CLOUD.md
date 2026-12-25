# Deploying GigEzee on Google Cloud

This moves the API from Render to **Cloud Run** and the two websites from
Vercel to **Firebase Hosting**, in the Google Cloud project
`gigezee-518310`. Supabase (database, avatar and evidence storage) and the
Firebase project the apps sign in with stay as they are.

| Part | Today | On Google Cloud |
|---|---|---|
| FastAPI backend | Render | Cloud Run service `gigezee-api` |
| Container image | built by Render | Cloud Build, stored in Artifact Registry `gigezee` |
| Backend secrets | Render environment | Secret Manager (`gigezee-*`) |
| Daily database backup | Render Cron Job + disk | Cloud Run job `gigezee-backup` + Cloud Scheduler + Cloud Storage bucket |
| Customer and partner app | Vercel | Firebase Hosting, site `gigezee-518310` |
| Admin portal | Vercel (`admin-portal/`) | Firebase Hosting, site `gigezee-518310-admin` |
| Logs | Render logs | Cloud Logging (automatic) |

Everything runs from `deploy/gcp/deploy.sh` in **Cloud Shell** (the `>_`
button at the top right of the Google Cloud console). Each step can be run
again safely.

---

## 1. Pick the region

The API makes several database queries for each request, so it should sit
next to the database. The Supabase pooler address in `DATABASE_URL`
names the database's region:

| `DATABASE_URL` host contains | Database is in | Use |
|---|---|---|
| `ap-south-1` | Mumbai | `REGION=asia-south1` |
| `ap-southeast-2` | **Sydney** | `REGION=australia-southeast1` (the default) |
| `ap-southeast-1` | Singapore | `REGION=asia-southeast1` |

As of December 2026 the live database is on `aws-0-ap-southeast-2`, which is
Sydney (`Cloud_Platform_Comparison.pdf` labels it Mumbai by mistake), so
the script defaults to `australia-southeast1`. If the Supabase project
moves to Mumbai later, redeploy with `REGION=asia-south1`. To move the
database itself to Google Cloud, follow `docs/MOVE-TO-CLOUD-SQL.md`; the
script then picks the database's region by itself. The API gets a
new address then, so the websites and APKs need rebuilding (a custom
domain avoids that).

To use another region, set it once per Cloud Shell session:

```bash
export REGION=asia-south1
```

## 2. Get the code and the settings into Cloud Shell

```bash
git clone https://github.com/Mrityun-G/GigEzee.git && cd GigEzee
```

Then create two files, which are never committed:

- `backend/.env`: the backend settings, the same names and values as on
  Render (see `backend/.env.example`). Set `ALLOWED_ORIGINS` to the new
  site addresses (step 6) as well as any you still use. Cloud Shell's
  editor (**Open Editor**) is the easiest way to paste them.
  `FIREBASE_SERVICE_ACCOUNT` can be the key's JSON or a path to the key
  file next to `.env`. Neither file is uploaded to Cloud Build or put in
  the image: `backend/.gcloudignore` and `backend/.dockerignore` leave out
  `.env*` and every `.json` file in `backend/`.
- `.env.production`: the `VITE_` values for the websites (see
  `.env.example`). `VITE_BACKEND_URL` is the API address that step 4
  prints, so fill it in after step 4.

## 3. One-time setup, then secrets

```bash
bash deploy/gcp/deploy.sh setup     # turns on the APIs, image repo, service accounts, build permissions
bash deploy/gcp/deploy.sh secrets   # backend/.env -> Secret Manager
```

`secrets` stores database URLs, keys and passwords in Secret Manager and
gives only the API's service account access to them. Everything else
becomes a plain environment variable. `GIGEZEE_BACKUP_KEY` goes only to
the backup job, never to the API. Run `secrets` again whenever
`backend/.env` changes, then `backend` to pick the change up.

## 4. Deploy the API

```bash
bash deploy/gcp/deploy.sh backend
```

This builds `backend/Dockerfile` with Cloud Build and deploys it with:

- **1 instance, always on, CPU always allocated.** The escalation sweeper
  is a background thread, and rate limits and the security-event queue
  live in memory. More instances would repeat sweeps and multiply the
  rate limits, so keep `--max-instances 1` until those move to Cloud
  Scheduler and Redis (`Cloud_Platform_Comparison.pdf`, "Multi-Instance
  Correctness").
- `GIGEZEE_ENV=production`, so the API refuses to start with essential
  settings missing and hides `/docs`.

It prints the API address (`https://gigezee-api-….run.app`) and checks
`/health/ready`. If it fails, read the logs:

```bash
gcloud run services logs read gigezee-api --region $REGION --project gigezee-518310
```

### Upload size

Cloud Run rejects any request over **32 MiB**, and evidence videos may be
40 MB. Once files are on Cloud Storage
([MOVE-FILES-TO-CLOUD-STORAGE.md](MOVE-FILES-TO-CLOUD-STORAGE.md)), the
apps send videos over 25 MB straight to the bucket. Until then, videos
between 32 and 40 MB fail with 413. Everything else is 8 MB or less.

## 5. Daily database backup

```bash
bash deploy/gcp/deploy.sh backup
gcloud run jobs execute gigezee-backup --region $REGION --project gigezee-518310 --wait
```

The step refuses to run until `GIGEZEE_BACKUP_KEY` is set in
`backend/.env`, so backups are always encrypted. Make a key with
`cd backend && python scripts/backup_crypto.py --new-key` and keep a copy
offline: without it no backup can be restored. Run `secrets` again after
adding it.

The job runs `scripts/backup_database.py --format sql` at 03:00 India
time, writing to the bucket `gigezee-518310-gigezee-backups` (mounted at
`/data`) and keeping 14. The image includes `pg_dump` 17. `pg_dump` needs
the **session** pooler (port 5432) or the direct connection; the
transaction pooler (port 6543) doesn't work for it. Restore one backup
into a scratch database once to prove it works.

## 6. Deploy the websites

Put the API address from step 4 into `VITE_BACKEND_URL` in
`.env.production`, then:

```bash
npx -y firebase-tools@14 login --no-localhost   # once per Cloud Shell
bash deploy/gcp/deploy.sh frontend
```

This builds both sites and deploys them:

- Customer and partner app: `https://gigezee-518310.web.app` (and
  `/partner`, `/admin`)
- Admin portal: `https://gigezee-518310-admin.web.app`

`firebase.json` carries the same rewrites and security headers as the
two `vercel.json` files. Then:

1. Add both addresses to `ALLOWED_ORIGINS` in `backend/.env`, and run
   `secrets` and `backend` again.
2. In the Firebase console of the project the apps **sign in with**:
   **Authentication → Settings → Authorized domains**, add both
   `web.app` addresses.
3. Optional: set `VITE_ADMIN_PORTAL_URL=https://gigezee-518310-admin.web.app`
   in `.env.production` and run `frontend` again, so `/admin` on the
   customer site forwards to the portal.
4. Custom domains go in **Firebase console → Hosting → Add custom domain**.

If the apps sign in with a different Firebase project from
`gigezee-518310`, that's fine: hosting and sign-in don't have to share a
project. Keep deploying the database and storage rules to the sign-in
project as `GO-LIVE.md` describes.

## 7. Switch over

Do these only once the new API and sites work:

1. **Razorpay** dashboard → Settings → Webhooks: change the URL to
   `https://<API address>/payments/webhook`.
2. **Twilio IVR**:
   - In `backend/.env`, set `GIGEZEE_IVR_PUBLIC_URL=https://<API address>`
     (no trailing slash; Twilio signatures are checked against this
     address), then run `bash deploy/gcp/deploy.sh secrets` and
     `bash deploy/gcp/deploy.sh backend`.
   - Twilio console → Phone Numbers → Manage → Active numbers → the IVR
     number → Voice Configuration → "A call comes in": Webhook,
     `https://<API address>/ivr/twilio`, HTTP POST → Save.
3. **Android apps**: the APKs read `VITE_BACKEND_URL` from
   `.env.production` at build time. Set it to `https://<API address>`
   and run `npm run apk` on a machine with the Android SDK
   (`BACKEND=https://... npm run apk` overrides it for one build). For
   crash reports, first add `google-services.json`
   ([ANDROID-CRASH-REPORTS.md](ANDROID-CRASH-REPORTS.md)). The
   Cloud Run host is already allowed in
   `android/app/src/main/res/xml/network_security_config.xml`. Old
   installs keep calling Render until they update, so leave Render
   running until they have.
4. Then turn off the Render service. Keep both Vercel projects: they redirect
   the old addresses to the new sites (`redirects` in the two `vercel.json`
   files), and deleting them breaks old links.

## 8. Alerts

```bash
bash deploy/gcp/deploy.sh alerts
```

Google then emails the account that ran it (the one signed in to Cloud
Shell) when:

- **The API is down.** Google opens `/health/ready` every minute from Asia,
  Europe and the USA. If at least two of the three get no good answer for
  about 3 minutes, it sends an email, and another when the API is back. This
  covers the database too. When a deploy changes the API's address, `backend`
  and `switch-db` move the check to the new one.
- **Costs grow.** The budget is Rs 8,000 a month for this project. Emails go
  out at 50%, 90% and 100% of it, and when Google expects the month to end
  above it. Free trial credit is ignored, so these are the real costs even
  while the credit pays them. **A budget only warns; it doesn't stop
  anything**, and costs can take a day to show up in it.

To change who gets them, or the budget, run it again with the new values:

```bash
ALERT_EMAIL=one@example.com,two@example.com bash deploy/gcp/deploy.sh alerts
BUDGET_AMOUNT=10000INR bash deploy/gcp/deploy.sh alerts
```

The account needs to be an administrator of the billing account to set the
budget. The number of checks is well inside Google's free amount.

## 9. Automatic deploys

Merges to `main` can deploy by themselves from GitHub. See
[AUTO-DEPLOY.md](AUTO-DEPLOY.md).

## 10. Spending in the admin portal

**Google Cloud Spending** (under More tools) shows the free trial credit used
and left, the cost each day and month, and what it is spent on. Super Admins,
Admins and Finance Admins can open it. Set it up once, after the change that
added it is live:

1. In Cloud Shell:

   ```bash
   cd ~/GigEzee && git checkout main && git pull && bash deploy/gcp/deploy.sh spending
   ```

2. Open [Billing export](https://console.cloud.google.com/billing/export) and
   pick your billing account if it asks. On the **BigQuery export** tab, under
   **Standard usage cost**, click **Edit settings**, choose the project
   `gigezee-518310` and the dataset `gigezee_billing`, and click **Save**.
   Google has no command for this step.

**Do this before 31 January 2027.** Google fills in costs only from the start of
the month before you switch the export on. Later than that, the credit used
before then would be missing, and the page says so.

The first figures arrive after a few hours, older ones within 5 days. After that
they run up to a day behind Google's own page. Google has no way to ask for the
credit left, so the page subtracts the credit used from the trial's Rs 27,732.
That amount and the end date are at the top of `backend/app/cloud_spending.py`.

BigQuery's free monthly amount is far more than this uses. The API can read only
this dataset, which holds costs and no customer data.

## Troubleshooting

- **`hosting:sites:create` fails with 404 "Requested entity was not
  found"**: Firebase isn't turned on for the project. The `frontend` step
  now tries to add it and, if it can't, says how: in the Firebase console,
  **Create a project**, pick the existing `gigezee-518310` project, accept
  the terms, then run `frontend` again.
- **Cloud Build "does not have storage.objects.get access" naming
  `…-compute@developer.gserviceaccount.com`: that's a script from before
  builds had their own account. Pull the latest code, run `setup` again,
  then `backend`. Builds now run as `gigezee-build`, which `setup` gives
  only what a build needs: read the uploaded source in the
  `gigezee-518310-gigezee-build` bucket (deleted after 7 days), push to the
  `gigezee` image repository and write logs. If you granted the Compute
  Engine default service account roles by hand to get past the error, you
  can remove them again under **IAM**.
- **"won't start in production with missing essential settings"**: the
  log lists the missing names. Add them to `backend/.env`, then run
  `secrets` and `backend`.
- **Browser says CORS error**: the site's address is missing from
  `ALLOWED_ORIGINS`.
- **Rate limits hit by everyone at once**: the limits key on the address
  in `X-Forwarded-For` picked by `GIGEZEE_TRUSTED_PROXY_HOPS` (default 1).
  After the first deploy, check in the logs that different callers show
  different addresses, and adjust the setting if they don't.
