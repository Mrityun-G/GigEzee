# Automatic deploys from GitHub

When a change is merged to `main`, `.github/workflows/deploy.yml` runs the
tests and then updates:

1. the API on Cloud Run, only if something in `backend/` changed;
2. the customer app and the admin portal on Firebase Hosting.

A change to only `docs/` or `.md` files deploys nothing. If a test fails,
nothing is deployed. If the new API can't start, the old one keeps running; if
it starts but `/health/ready` fails, the previous code is put back. The
websites are only updated after the API succeeds. GitHub emails whoever merged
the change when a deploy fails.

## Turn it on

Do this once, **after** `switch-db`, `frontend` and `move-files` have finished.
In Cloud Shell:

```bash
cd ~/GigEzee && git checkout main && git pull && bash deploy/gcp/deploy.sh auto-deploy
```

It refuses to run while the app is still on Supabase. Until it has run, the
workflow finishes without deploying anything.

Wait 5 minutes, open
[Actions → Deploy](https://github.com/Mrityun-G/GigEzee/actions/workflows/deploy.yml)
and click **Run workflow** for the first deploy.

## What still needs Cloud Shell

GitHub deploys code, not settings.

- **`backend/.env` changed:** `git pull`, then run `secrets` and `backend`.
- **`.env.production` changed:** `git pull`, then run `frontend`. It also
  updates the copy that automatic deploys use.
- **Google Maps key:** made by the `maps` step ([GOOGLE-MAPS.md](GOOGLE-MAPS.md)).
- The nightly backup job keeps the code it was made with. Run `backup` after
  changing `backend/scripts/backup_database.py`.

The Android apps are built separately. The old Vercel sites only redirect to
the Google ones (`redirects` in the two `vercel.json` files).

## How GitHub is allowed in

No Google password or key is stored in GitHub. For each run, GitHub vouches for
the repository and branch, and Google gives back a short-lived token (Workload
Identity Federation). Only this repository's `main` branch is accepted, never a
pull request or a fork.

The token acts as `gigezee-deploy`, which can push API images, update the
`gigezee-api` service, publish the websites and read the website settings. It
can't open the database or read the backend's secrets directly. But code merged
to `main` runs as the API, which can, so **only merge changes you trust**.

## Turn it off

```bash
gcloud iam workload-identity-pools providers delete gigezee \
  --workload-identity-pool github --location global --project gigezee-518310
```

To turn it on again within 30 days, run the same command with `undelete` in
place of `delete`. **Turn it off before running `switch-back`.**

## If a deploy fails

- **"Permission denied" in the first few minutes:** Google is still applying
  the permissions. Wait 5 minutes and run it again.
- **"No gigezee-api in asia-south1":** the API was moved to another region.
  Change `REGION` in the workflow, then run `auto-deploy` again.
