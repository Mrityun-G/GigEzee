# Moving the database from Supabase to Google Cloud SQL

GigEzee's database is PostgreSQL. Cloud SQL runs PostgreSQL too, so the data
moves as it is and the app's code doesn't change. Everything runs from
`deploy/gcp/deploy.sh` in Cloud Shell.

## What moves

| On Supabase today | In this move |
|---|---|
| Database (all tables, job photos and ID documents included) | **Moves to Cloud SQL** |
| Profile photos and evidence files (Supabase Storage) | Stay for now; next: [MOVE-FILES-TO-CLOUD-STORAGE.md](MOVE-FILES-TO-CLOUD-STORAGE.md) |
| "Continue with Google" sign-in (was Supabase OAuth) | **Already moved**: the website signs in with Firebase directly |

**Keep the Supabase project running** until the photos and files have moved as well.

## What it costs

`db-f1-micro` with 10 GB of storage in Mumbai is roughly $11 a month before
tax, and `db-g1-small` roughly $33 (December 2026 estimates; check the
[pricing page](https://cloud.google.com/sql/pricing)). Billing starts when
the database is created. Google's uptime guarantee doesn't cover either size.

The free trial credit pays for this. **When the trial ends, Google stops the
database and the API** unless the billing account has been upgraded to a paid
one, and deletes them if it isn't upgraded within 30 days. Upgrading early
keeps the remaining credit until its original end date. Do it before real
customers depend on the app.

## Before you start

In Cloud Shell:

```bash
cd ~/GigEzee
git pull
```

`backend/.env` and `.env.production` must still be there from the first
deployment. The database goes in Mumbai at the smallest size unless you set
these first, in the same Cloud Shell session, for every step below:

```bash
export DB_REGION=asia-south1    # can't be changed after step 1
export DB_TIER=db-f1-micro      # can be changed later
```

If you set `REGION` in this session earlier, run `unset REGION`.

## 1. Create the database

```bash
bash deploy/gcp/deploy.sh database
```

Takes about 10 minutes. The app isn't affected. The database accepts no
connections from the internet; the API reaches it through Google's own proxy.
Its password is generated and kept in Secret Manager.

## 2. Make a practice copy

```bash
bash deploy/gcp/deploy.sh copy-db
```

Copies everything, compares every table with the original, and checks that
the backend starts on the copy. Supabase is only read, so this can be run
at any time and as often as you like.

## 3. Move for real

Pick a quiet time. Bookings and sign-ups fail from the start of the copy
until the new API is up, about 10 minutes.

```bash
bash deploy/gcp/deploy.sh switch-db
```

It makes Supabase refuse changes, copies and compares everything again, then
deploys the API and the daily backup next to the new database. If the copy
fails, Supabase takes changes again and the app carries on as before.

From here on **the old Render server can't save anything**, on purpose: it
would be writing to the old database. Phones with an old app build that calls
Render need the new build (step 5).

If Cloud Shell disconnects part-way, run `switch-db` again. If it says the
app already points at Cloud SQL, run `secrets`, `backend` and `backup`.

## 4. Check it

Open `https://<new API address>/health/ready`, then sign in and make a test
booking after step 5's first item.

## 5. Update everything that calls the API

The API moved to Mumbai, so its address changed (`switch-db` prints it).

1. **Websites:** `bash deploy/gcp/deploy.sh frontend`. `switch-db` has already
   put the new address in `.env.production`.
2. **Vercel sites**, if still in use: set `VITE_BACKEND_URL` there and redeploy.
3. **Razorpay** webhook: `https://<new API address>/payments/webhook`
4. **Twilio** voice webhook: `https://<new API address>/ivr/twilio`. Also set
   `GIGEZEE_IVR_PUBLIC_URL` in `backend/.env`, then run `secrets` and `backend`.
5. **Android apps:** rebuild with `npm run apk` and share the new files.

## 6. Clean up

Once the websites work on the new address, and were deployed with the fix that
opens older job photos from the new server (`src/lib/photoLinks.js`):

```bash
bash deploy/gcp/deploy.sh retire-old
```

This removes the API and backup job left in Sydney. The backups stay. Then
suspend the Render service.

## Going back

```bash
bash deploy/gcp/deploy.sh switch-back
```

This puts the app back on Supabase. **Anything saved after `switch-db` is not
copied back**, so it's only for the first minutes, before new bookings come in.
Moving again after that needs the copy in Cloud SQL cleared by hand first.

## Changing the size later

```bash
gcloud sql instances patch gigezee-db --tier db-g1-small --project gigezee-518310
```

The database restarts, so the app is down for a few minutes.
