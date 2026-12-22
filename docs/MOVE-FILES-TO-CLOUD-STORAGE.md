# Moving photos and evidence from Supabase to Google Cloud Storage

Profile photos and the before/during/after photos and videos of each job
move to two buckets in Mumbai. Do this **after** `switch-db`
([MOVE-TO-CLOUD-SQL.md](MOVE-TO-CLOUD-SQL.md)); the step refuses to run
before it, because the old Render server can't open files kept on Google.

| Files | Bucket | Who can open them |
|---|---|---|
| Profile photos | `gigezee-518310-gigezee-photos` | Anyone with the link, as today. Nobody can list them. |
| Job evidence | `gigezee-518310-gigezee-evidence` | Private. Only through 5-minute links the API gives after checking who is asking. |

## Run it

In Cloud Shell:

```bash
cd ~/GigEzee
git pull
bash deploy/gcp/deploy.sh move-files
```

There is no downtime. The step:

1. makes the buckets and gives the API access, without any key file;
2. stores, opens and deletes a test file in each. If that fails it stops
   there and the app is not affected;
3. deploys the API so new photos and evidence go to Google;
4. copies the files already stored, one at a time. Evidence is checked
   against the fingerprint (SHA-256) recorded when it was uploaded.

Supabase keeps all its copies. If anything stops part-way, run the step
again: files already moved are skipped.

Then update the websites, and rebuild the Android apps (`npm run apk`), so
that videos between 32 and 40 MB work. Everything else works without this.

```bash
bash deploy/gcp/deploy.sh frontend
```

## Check it

- Change a profile photo in the app, and add a photo to a test job.
- In the admin portal, the integrations list shows **File storage: Google
  Cloud Storage**, and an older booking's evidence still opens.

## If some files are "NOT MOVED"

- **Supabase answered 400 or 404**: the file is missing there too, so there
  is nothing to copy. The record stays.
- **its SHA-256 differs**: the file on Supabase isn't the one uploaded.
  Look at it before deciding anything; it may matter in a dispute.
- **it isn't a JPEG, PNG or WebP photo**: something other than a photo was
  put in the old public bucket. It is left out on purpose.

## Before closing Supabase

1. The live websites and Android apps must be builds in which "Continue with
   Google" goes through Firebase (December 2026 or later).
2. Run `move-files` once more. A phone that was open during the move can
   save an old photo link again, and this picks it up. It should end with
   "Every file the app uses is on Google Cloud Storage", apart from files
   you have looked at above.
3. Bookings and chats made earlier hold a copy of the old photo link in
   Firebase. When Supabase is gone, those show no photo. Nothing else in
   them is affected.
4. `switch-back` stops being possible.

## Good to know

- **Deleted files**: evidence removed by the retention purge is deleted
  from Google at once and can't be recovered. Supabase's copy of a moved file stays until Supabase is
  closed.
- **If Google can't be reached** during an upload, evidence is kept in the
  database instead, as before.
